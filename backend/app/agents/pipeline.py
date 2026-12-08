"""Runs the agents in order, handing the shared context from one to the next.

Generate:  Brief agent -> Prompt agent -> [pause for user check] -> Image agent -> Review agent
                                                                       ^               |
                                                                       +--- retry -----+  (if review fails)
Edit:      Edit agent -> Review agent   (retry hands a clearer instruction back to the edit agent)

Every step is saved to the database as it starts and finishes, so the UI can poll
GET /api/v1/runs/{id} and show live progress.
"""
import logging
import time
from concurrent.futures import ThreadPoolExecutor

from ..config import settings
from ..repositories import runs
from .base import AgentError
from .brief_agent import BriefAgent
from .edit_agent import EditAgent
from .image_agent import ImageAgent
from .prompt_agent import PromptAgent
from .review_agent import ReviewAgent

log = logging.getLogger("studio.agents")

_review = ReviewAgent()
LINEUPS = {
    "generate": [BriefAgent(), PromptAgent(), ImageAgent(), _review],
    "edit": [EditAgent(), _review],
}
# Which agent gets the work back when the review fails, and which context key gets the improved text.
RETRY = {"generate": ("image", "prompt"), "edit": ("edit", "edit_instruction")}

_executor = ThreadPoolExecutor(max_workers=settings.agent_workers, thread_name_prefix="agent")
SYNC = False  # tests set this so runs finish before the request returns


def submit(run_id):
    if SYNC:
        execute(run_id)
    else:
        _executor.submit(execute, run_id)


def describe(kind="generate"):
    """The agent line-up, for the API and the UI."""
    return [{"name": a.name, "title": a.title, "role": a.role} for a in LINEUPS[kind]]


def execute(run_id):
    try:
        _execute(run_id)
    except Exception as error:  # noqa: BLE001 - never let a thread die silently
        log.exception("Run %s crashed", run_id)
        runs.set_status(run_id, "failed", error=f"Unexpected error: {error}")


def _execute(run_id):
    run = runs.get(run_id)
    if not run or run["status"] not in ("queued",):
        return
    ctx = run["context"]
    ctx.update(run_id=run_id, brief_id=run["brief_id"], user_id=run["user_id"], options=run["options"])
    opts = ctx["options"]
    kind = ctx["kind"] = opts.get("kind", "generate")
    agents = LINEUPS[kind]
    i = ctx.get("next", 0)

    while i < len(agents):
        agent = agents[i]

        if agent.name == "review" and not opts.get("review", True):
            step = runs.start_step(run_id, agent.name, agent.title)
            runs.finish_step(step, "skipped", 0, "Review turned off for this run")
            i += 1
            continue

        step = runs.start_step(run_id, agent.name, agent.title)
        started = time.perf_counter()
        try:
            result = agent.run(ctx)
        except AgentError as error:
            ms = round((time.perf_counter() - started) * 1000)
            runs.finish_step(step, "failed", ms, error=str(error))
            if error.soft:  # keep what earlier agents produced; the run itself still finished
                ctx["next"] = len(agents)
                runs.set_status(run_id, "done", error=str(error), context=_public(ctx))
            else:
                runs.set_status(run_id, "failed", error=str(error), context=_public(ctx))
            return
        ms = round((time.perf_counter() - started) * 1000)
        runs.finish_step(step, "done", ms, result.summary, result.output)
        i += 1
        ctx["next"] = i

        # Let the user read / edit the prompt before the paid image call.
        if agent.name == "prompt" and opts.get("pause_after_prompt", True):
            runs.set_status(run_id, "waiting", context=_public(ctx))
            return

        # Review said no: hand the improved text back to the image/edit agent, at most `retries` times.
        if agent.name == "review":
            review = ctx.get("review") or {}
            if not review.get("passed") and ctx.get("retries_used", 0) < opts.get("retries", 0):
                ctx["retries_used"] = ctx.get("retries_used", 0) + 1
                target, key = RETRY[kind]
                if review.get("suggested_prompt", "").strip():
                    ctx[key] = review["suggested_prompt"].strip()
                i = [a.name for a in agents].index(target)
                ctx["next"] = i

        runs.set_status(run_id, "running", context=_public(ctx))

    runs.set_status(run_id, "done", context=_public(ctx))


def _public(ctx):
    """Context saved between steps (ids and options are stored on the run row already)."""
    return {k: v for k, v in ctx.items() if k not in ("run_id", "brief_id", "user_id", "options")}
