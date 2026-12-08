"""Agent 3: generates the image with Gemini, sending the prompt plus labelled reference images."""
import time

from ..clients import gemini
from ..config import settings
from ..repositories import briefs
from .base import Agent, AgentError, AgentResult


def labelled_references(ctx):
    files = briefs.reference_files(ctx["brief_id"]) if ctx["options"].get("use_references", True) else []
    refs = ctx["spec"]["references"]
    return [(f"Reference image {i + 1} ({refs[i]['label'] if i < len(refs) else 'reference'}):", f["bytes"], f["mime"])
            for i, f in enumerate(files)]


class ImageAgent(Agent):
    name = "image"
    title = "Image agent"
    role = "Generates the image with Gemini from the prompt and the reference images."

    def run(self, ctx):
        prompt, ratio = ctx["prompt"], ctx["aspect_ratio"]
        images = labelled_references(ctx)
        start = time.perf_counter()
        try:
            png = gemini.generate_image(prompt, ratio, images)
        except Exception as error:  # noqa: BLE001 - every SDK failure is recorded
            duration = round((time.perf_counter() - start) * 1000)
            briefs.add_generation(ctx["user_id"], ctx["brief_id"], ctx["run_id"], settings.gemini_image_model, ratio,
                                  prompt, "failed", duration, error=str(error), reference_count=len(images))
            raise AgentError(f"Image generation failed: {error}") from error
        duration = round((time.perf_counter() - start) * 1000)
        generation_id = briefs.add_generation(ctx["user_id"], ctx["brief_id"], ctx["run_id"],
                                              settings.gemini_image_model, ratio, prompt, "success", duration,
                                              image_bytes=png, reference_count=len(images))
        briefs.update(ctx["brief_id"], status="image_generated")
        ctx["generation_id"] = generation_id
        ctx.setdefault("generation_ids", []).append(generation_id)
        return AgentResult(f"Image generated with {len(images)} reference image{'s' * (len(images) != 1)} "
                           f"in {duration / 1000:.1f}s", {"generation_id": generation_id, "prompt_used": prompt})
