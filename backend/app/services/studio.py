"""Business logic for briefs and agent runs. Routes call these; these call repositories and the pipeline."""
from ..agents import pipeline
from ..config import settings
from ..repositories import briefs, runs
from ..security import signed_image_path
from .uploads import FIELD_LABELS, clean_text, process_reference

ASPECTS = {"1:1", "4:5", "3:4", "9:16", "16:9"}
DETAIL_LIMITS = {"location": 120, "mood": 120, "model_notes": 150, "pose": 120,
                 "lighting": 120, "clothing_requirements": 500, "avoid": 250}


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


# ---------- presenting (adds signed image URLs) ----------

def present_brief(b):
    for r in b["references"]:
        r["url"] = signed_image_path("ref", r["id"])
    for g in b["generations"]:
        g["url"] = signed_image_path("gen", g["id"]) if g["status"] == "success" else None
        for r in g.get("edit_references", []):
            r["url"] = signed_image_path("ref", r["id"])
    return b


def present_run(run):
    for s in run["steps"]:
        gid = s["output"].get("generation_id")
        if gid:
            s["output"]["url"] = signed_image_path("gen", gid)
    ctx = run.pop("context")
    run["prompt"] = ctx.get("prompt")
    run["aspect_ratio"] = ctx.get("aspect_ratio")
    run["generation_ids"] = ctx.get("generation_ids", [])
    run["review"] = ctx.get("review")
    run["retries_used"] = ctx.get("retries_used", 0)
    run["kind"] = run["options"].get("kind", "generate")
    run["edit_instruction"] = ctx.get("edit_instruction")
    run["source_generation_id"] = ctx.get("source_generation_id")
    run["source_url"] = signed_image_path("gen", ctx["source_generation_id"]) if ctx.get("source_generation_id") else None
    return run


# ---------- input cleaning ----------

def clean_details(raw):
    details = {k: clean_text(raw.get(k))[:n] for k, n in DETAIL_LIMITS.items()}
    aspect = clean_text(raw.get("aspect_ratio"))
    details["aspect_ratio"] = aspect if aspect in ASPECTS else None
    return details


def clean_options(raw):
    raw = raw or {}
    retries = raw.get("retries", 0)
    aspect = raw.get("aspect_ratio")
    if aspect and aspect not in ASPECTS:
        raise ValueError("Unsupported aspect ratio.")
    prompt = clean_text(raw.get("prompt"))[:4000]
    return {
        "refine": bool(raw.get("refine", True)),
        "review": bool(raw.get("review", True)),
        "retries": max(0, min(2, int(retries) if str(retries).isdigit() else 0)),
        "pause_after_prompt": bool(raw.get("pause_after_prompt", True)),
        "use_references": bool(raw.get("use_references", True)),
        "aspect_ratio": aspect or None,
        "prompt": prompt or None,
    }


def prepare_uploads(files, fields, notes):
    """files: list of (bytes, filename). Returns processed images, sorted general-first then by field."""
    if len(files) > settings.max_references:
        raise ValueError(f"Up to {settings.max_references} reference images per brief.")
    per_field, out = {}, []
    for i, (data, filename) in enumerate(files):
        field = fields[i] if i < len(fields) and isinstance(fields[i], str) else ""
        if field not in FIELD_LABELS:
            raise ValueError("Unknown image field.")
        per_field[field] = per_field.get(field, 0) + 1
        if field and per_field[field] > settings.max_per_field:
            raise ValueError(f"Up to {settings.max_per_field} images for {FIELD_LABELS[field]}.")
        item = process_reference(data, filename)
        item["field"] = field
        item["note"] = clean_text(notes[i] if i < len(notes) else "")[:200]
        out.append(item)
    order = list(FIELD_LABELS)
    out.sort(key=lambda p: order.index(p["field"]))
    return out


# ---------- briefs and runs ----------

def create_brief(user, prompt, details, images, options):
    """Save the brief + images, then start the agent pipeline. Returns (brief, run)."""
    original = clean_text(prompt)
    if not original:
        raise ValueError("Please describe the image you want.")
    if len(original) > 4000:
        raise ValueError("Prompt is too long (4000 characters max).")
    brief_id = briefs.create(user["id"], original, details)
    for position, image in enumerate(images):
        briefs.add_reference(user["id"], brief_id, position, image)
    run = start_run(user, brief_id, options)
    return present_brief(briefs.get(brief_id, user["id"])), run


def start_run(user, brief_id, options):
    if not briefs.get(brief_id, user["id"]):
        raise NotFound("Brief not found.")
    context = {"aspect_ratio": options.get("aspect_ratio")} if options.get("aspect_ratio") else {}
    run_id = runs.create(brief_id, user["id"], options, context)
    pipeline.submit(run_id)
    return get_run(user, run_id)


def continue_run(user, run_id, prompt=None, aspect_ratio=None, use_references=None):
    """Resume a run that paused after the prompt agent, optionally with an edited prompt."""
    run = runs.get(run_id, user["id"])
    if not run:
        raise NotFound("Run not found.")
    if run["status"] != "waiting":
        raise Conflict("This run isn't waiting for you.")
    ctx = run["context"]
    if prompt is not None:
        prompt = prompt.strip()
        if not prompt or len(prompt) > 4000:
            raise ValueError("Prompt must be 1-4000 characters.")
        ctx["prompt"] = prompt
        briefs.update(run["brief_id"], refined_prompt=prompt, status="prompt_edited")
    if aspect_ratio:
        if aspect_ratio not in ASPECTS:
            raise ValueError("Unsupported aspect ratio.")
        ctx["aspect_ratio"] = aspect_ratio
    options = run["options"]
    if use_references is not None:
        options["use_references"] = bool(use_references)
    if not runs.claim_waiting(run_id, options, ctx):
        raise Conflict("This run was already continued.")
    pipeline.submit(run_id)
    return get_run(user, run_id)


MAX_EDIT_IMAGES = 3


def start_edit(user, generation_id, instruction, files, notes, options):
    """Start an edit run on one of the user's generated images: Edit agent -> Review agent."""
    gen = briefs.generation_meta(generation_id)
    if not gen or gen["user_id"] != user["id"]:
        raise NotFound("Image not found.")
    if gen["status"] != "success":
        raise ValueError("Only finished images can be edited.")
    instruction = clean_text(instruction)
    if not 3 <= len(instruction) <= 1000:
        raise ValueError("Describe the edit (3 to 1000 characters).")
    if len(files) > MAX_EDIT_IMAGES:
        raise ValueError(f"Up to {MAX_EDIT_IMAGES} extra images per edit.")
    images = []
    for i, (data, filename) in enumerate(files):
        item = process_reference(data, filename)
        item["note"] = clean_text(notes[i] if i < len(notes) else "")[:200]
        images.append(item)

    retries = options.get("retries", 0)
    opts = {"kind": "edit", "review": bool(options.get("review", True)), "pause_after_prompt": False,
            "retries": max(0, min(2, int(retries) if str(retries).isdigit() else 0))}
    context = {"source_generation_id": generation_id, "edit_instruction": instruction,
               "aspect_ratio": gen["aspect_ratio"]}
    run_id = runs.create(gen["brief_id"], user["id"], opts, context)
    for position, image in enumerate(images):
        image["run_id"] = run_id
        briefs.add_reference(user["id"], gen["brief_id"], position, image)
    pipeline.submit(run_id)
    return get_run(user, run_id)


def get_run(user, run_id):
    run = runs.get(run_id, None if user["role"] == "admin" else user["id"])
    if not run:
        raise NotFound("Run not found.")
    return present_run(run)


def get_brief(user, brief_id):
    b = briefs.get(brief_id, None if user["role"] == "admin" else user["id"])
    if not b:
        raise NotFound("Brief not found.")
    return present_brief(b)


def list_briefs(user_id, query, limit, offset):
    items, total = briefs.search(user_id, query.strip()[:100], min(max(limit, 1), 100), max(offset, 0))
    return [present_brief(b) for b in items], total
