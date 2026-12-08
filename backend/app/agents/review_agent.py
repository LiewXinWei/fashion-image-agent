"""Agent 4: checks the generated image against the brief with a Gemini vision model."""
from typing import List

from pydantic import BaseModel

from ..clients import gemini
from ..repositories import briefs
from .base import Agent, AgentError, AgentResult
from .edit_agent import edit_references
from .image_agent import labelled_references

PASS_SCORE = 7


class Review(BaseModel):
    score: int                 # 1-10, how well the image matches the brief
    passed: bool
    issues: List[str]          # what is wrong or missing
    suggested_prompt: str      # improved prompt to fix the issues ("" if none needed)


def instructions(ctx):
    spec = ctx["spec"]
    lines = [
        "You are a strict art director checking a generated image against a client brief.",
        f"Brief: {spec['subject']}",
    ]
    for key, value in spec["direction"].items():
        lines.append(f"{key.replace('_', ' ')}: {value}")
    lines.append(f"Required aspect ratio: {spec['aspect_ratio']}")
    if spec["references"]:
        lines.append("Reference images follow the generated image; each is labelled with what it should provide.")
    lines += [
        f"Prompt that was used: {ctx['prompt']}",
        "Score 1-10 for how well the image matches everything above. "
        f"Set passed=true only if score >= {PASS_SCORE} and nothing important is missing.",
        "List concrete issues. If it did not pass, write suggested_prompt: the full prompt rewritten to fix "
        "the issues (keep everything that was right). Otherwise suggested_prompt is an empty string.",
    ]
    return "\n".join(lines)


def edit_instructions(ctx):
    return "\n".join([
        "You are a strict photo editor checking an edited image.",
        f"The requested edit was: {ctx['edit_instruction']}",
        "The first image is the EDITED result. The image labelled 'Original image before the edit' is the source.",
        "Check two things: (1) the requested change was clearly made, (2) everything else stayed the same "
        "(same person and face, pose, clothing, framing, style) and the result looks natural.",
        f"Score 1-10. Set passed=true only if score >= {PASS_SCORE}.",
        "List concrete issues. If it did not pass, write suggested_prompt: a clearer edit instruction that would "
        "fix the issues. Otherwise suggested_prompt is an empty string.",
    ])


class ReviewAgent(Agent):
    name = "review"
    title = "Review agent"
    role = "Looks at the result and checks it against what you asked for."

    def run(self, ctx):
        png = briefs.generation_image(ctx["generation_id"])
        if png is None:
            raise AgentError("Generated image file is missing.", soft=True)
        if ctx.get("kind") == "edit":
            original = briefs.generation_image(ctx["source_generation_id"])
            refs = ([("Original image before the edit:", original, "image/png")] if original else []) + edit_references(ctx)
            text = edit_instructions(ctx)
        else:
            refs, text = labelled_references(ctx), instructions(ctx)
        try:
            data = gemini.review_json(text, png, refs, Review)
            review = Review(**data).model_dump()
        except Exception as error:  # noqa: BLE001
            raise AgentError(f"Review failed: {error}", soft=True) from error
        review["score"] = max(1, min(10, review["score"]))
        review["passed"] = bool(review["passed"] and review["score"] >= PASS_SCORE)
        briefs.set_review(ctx["generation_id"], review)
        ctx["review"] = review
        verdict = "passed" if review["passed"] else "needs work"
        return AgentResult(f"Score {review['score']}/10, {verdict}", review)
