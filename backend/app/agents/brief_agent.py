"""Agent 1: reads the user's brief and turns it into a clean spec for the next agents."""
from ..repositories import briefs
from ..services.uploads import FIELD_LABELS
from .base import Agent, AgentError, AgentResult

DIRECTION_LABELS = {
    "location": "Setting", "model_notes": "Model", "mood": "Mood", "pose": "Pose",
    "lighting": "Lighting", "clothing_requirements": "Clothing", "avoid": "Avoid",
}


def reference_label(field, note=""):
    """How an image is described to Gemini, e.g. 'location / setting'."""
    label = FIELD_LABELS.get(field, "general reference")
    if field == "avoid":
        return "things to AVOID - do not reproduce this" + (f": {note}" if note else "")
    if field:
        return label + (f": {note}" if note else "")
    return note or label


class BriefAgent(Agent):
    name = "brief"
    title = "Brief agent"
    role = "Checks the brief and organises the text and reference images into a spec."

    def run(self, ctx):
        brief = briefs.get(ctx["brief_id"])
        if not brief:
            raise AgentError("Brief not found.")
        details = brief["creative_direction"]
        direction = {k: details[k] for k in DIRECTION_LABELS if details.get(k)}
        references = [
            {"number": i + 1, "id": r["id"], "field": r["field"], "label": reference_label(r["field"], r["note"])}
            for i, r in enumerate(brief["references"])
        ]
        image_fields = sorted({r["field"] for r in references if r["field"]})
        spec = {
            "subject": brief["original_prompt"],
            "direction": direction,
            "image_fields": image_fields,
            "references": references,
            "aspect_ratio": details.get("aspect_ratio") or "1:1",
        }
        ctx["spec"] = spec
        ctx["aspect_ratio"] = ctx.get("aspect_ratio") or spec["aspect_ratio"]

        parts = [f"{len(direction)} text detail{'s' * (len(direction) != 1)}"]
        if references:
            fields = ", ".join(FIELD_LABELS[f] for f in image_fields) or "general"
            parts.append(f"{len(references)} reference image{'s' * (len(references) != 1)} ({fields})")
        parts.append(f"aspect {ctx['aspect_ratio']}")
        return AgentResult(", ".join(parts), {"spec": spec})
