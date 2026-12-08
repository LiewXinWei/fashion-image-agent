"""Edit agent: changes an existing generated image (background, expression, outfit...) with Gemini."""
import time

from ..clients import gemini
from ..config import settings
from ..repositories import briefs
from .base import Agent, AgentError, AgentResult

TEMPLATE = """Edit the image below. Make ONLY this change: {instruction}
Keep everything else exactly the same: the same person and face identity, pose, body, clothing,
framing, camera angle and image style, unless the change itself requires otherwise.
The result must look like a natural photo, not a collage."""


def edit_references(ctx):
    """Extra pictures the user attached to this edit, labelled for Gemini."""
    files = briefs.reference_files(ctx["brief_id"], ctx["run_id"])
    return [(f"Reference image {i + 1} for the edit" + (f" ({f['note']}):" if f["note"] else ":"), f["bytes"], f["mime"])
            for i, f in enumerate(files)]


class EditAgent(Agent):
    name = "edit"
    title = "Edit agent"
    role = "Changes the chosen image the way you asked and keeps the rest the same."

    def run(self, ctx):
        source_id = ctx["source_generation_id"]
        source_png = briefs.generation_image(source_id)
        if source_png is None:
            raise AgentError("The image to edit no longer exists.")
        instruction = ctx["edit_instruction"]
        refs = edit_references(ctx)
        ratio = ctx["aspect_ratio"]
        start = time.perf_counter()
        try:
            png = gemini.edit_image(TEMPLATE.format(instruction=instruction), source_png, ratio, refs)
        except Exception as error:  # noqa: BLE001
            duration = round((time.perf_counter() - start) * 1000)
            briefs.add_generation(ctx["user_id"], ctx["brief_id"], ctx["run_id"], settings.gemini_image_model, ratio,
                                  instruction, "failed", duration, error=str(error), reference_count=len(refs),
                                  parent_id=source_id, edit_instruction=instruction)
            raise AgentError(f"Edit failed: {error}") from error
        duration = round((time.perf_counter() - start) * 1000)
        generation_id = briefs.add_generation(ctx["user_id"], ctx["brief_id"], ctx["run_id"],
                                              settings.gemini_image_model, ratio, instruction, "success", duration,
                                              image_bytes=png, reference_count=len(refs), parent_id=source_id,
                                              edit_instruction=instruction)
        ctx["generation_id"] = generation_id
        ctx.setdefault("generation_ids", []).append(generation_id)
        extra = f" using {len(refs)} extra image{'s' * (len(refs) != 1)}" if refs else ""
        return AgentResult(f"Edit applied{extra} in {duration / 1000:.1f}s",
                           {"generation_id": generation_id, "prompt_used": instruction})
