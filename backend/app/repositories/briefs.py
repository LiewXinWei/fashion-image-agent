"""Briefs, their reference images and generated images."""
import json
import os
from pathlib import Path
from uuid import uuid4

from ..config import settings
from ..db import connect, now


def _write_atomic(folder, filename, data):
    destination = folder / filename
    temporary = folder / f".{filename}.tmp"
    try:
        temporary.write_bytes(data)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def _row(row):
    item = dict(row)
    item["creative_direction"] = json.loads(item["creative_direction"])
    return item


# ---------- briefs ----------

def create(user_id, original, details):
    brief_id, ts = str(uuid4()), now()
    with connect() as db:
        db.execute("INSERT INTO briefs VALUES (?,?,?,?,?,?,?,?,?,?)",
                   (brief_id, user_id, ts, ts, original, json.dumps(details, ensure_ascii=False),
                    "", "", 0, "created"))
    return brief_id


def update(brief_id, **fields):
    allowed = {"refined_prompt", "refinement_model", "duration_ms", "status"}
    fields = {k: v for k, v in fields.items() if k in allowed}
    if not fields:
        return
    sets = ", ".join(f"{k}=?" for k in fields)
    with connect() as db:
        db.execute(f"UPDATE briefs SET {sets}, updated_at=? WHERE id=?", [*fields.values(), now(), brief_id])


def get(brief_id, user_id=None):
    """user_id=None skips the ownership check (admin)."""
    with connect() as db:
        row = db.execute("""SELECT b.*, u.email AS owner_email FROM briefs b JOIN users u ON u.id=b.user_id
                            WHERE b.id=?""", (brief_id,)).fetchone()
        if not row or (user_id and row["user_id"] != user_id):
            return None
        item = _row(row)
        _attach(db, [item])
    return item


def search(user_id=None, query="", limit=30, offset=0):
    where, args = [], []
    if user_id:
        where.append("b.user_id=?")
        args.append(user_id)
    if query:
        like = f"%{query}%"
        where.append("(b.original_prompt LIKE ? OR b.refined_prompt LIKE ? OR u.email LIKE ?)")
        args += [like, like, like]
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    with connect() as db:
        total = db.execute(f"SELECT COUNT(*) FROM briefs b JOIN users u ON u.id=b.user_id {clause}", args).fetchone()[0]
        rows = db.execute(f"""SELECT b.*, u.email AS owner_email FROM briefs b JOIN users u ON u.id=b.user_id
                              {clause} ORDER BY b.created_at DESC, b.rowid DESC LIMIT ? OFFSET ?""",
                          args + [limit, offset]).fetchall()
        items = [_row(r) for r in rows]
        _attach(db, items)
    return items, total


def _attach(db, briefs):
    if not briefs:
        return
    ids = [b["id"] for b in briefs]
    marks = ",".join("?" * len(ids))
    refs, gens, runs, edit_refs = {}, {}, {}, {}
    for r in db.execute(f"""SELECT id, brief_id, position, width, height, original_name, note, mime, field, run_id
                            FROM reference_images WHERE brief_id IN ({marks}) ORDER BY position""", ids):
        item = dict(r)
        run_id = item.pop("run_id")
        if run_id:
            edit_refs.setdefault(run_id, []).append(item)
        else:
            refs.setdefault(r["brief_id"], []).append(item)
    for g in db.execute(f"""SELECT id, brief_id, created_at, model, aspect_ratio, prompt_used, status, duration_ms,
                                   error, reference_count, run_id, review, parent_id, edit_instruction
                            FROM generations WHERE brief_id IN ({marks})
                            ORDER BY created_at DESC, rowid DESC""", ids):
        item = dict(g)
        item["review"] = json.loads(item["review"]) if item["review"] else None
        item["edit_references"] = edit_refs.get(item["run_id"], []) if item["parent_id"] else []
        gens.setdefault(g["brief_id"], []).append(item)
    for r in db.execute(f"""SELECT id, brief_id, status FROM agent_runs WHERE brief_id IN ({marks})
                            ORDER BY created_at DESC, rowid DESC""", ids):
        runs.setdefault(r["brief_id"], []).append(dict(r))
    for b in briefs:
        b["references"] = refs.get(b["id"], [])
        b["generations"] = gens.get(b["id"], [])
        b["runs"] = runs.get(b["id"], [])


# ---------- reference images ----------

def add_reference(user_id, brief_id, position, image):
    ref_id = str(uuid4())
    filename = f"{ref_id}.{image['ext']}"
    _write_atomic(settings.reference_dir, filename, image["bytes"])
    with connect() as db:
        db.execute("""INSERT INTO reference_images
            (id,brief_id,user_id,position,created_at,filename,mime,width,height,original_name,note,field,run_id)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (ref_id, brief_id, user_id, position, now(), filename, image["mime"], image["width"],
             image["height"], image.get("original_name"), image.get("note", ""), image.get("field", ""),
             image.get("run_id")))
    return ref_id


def reference_files(brief_id, run_id=None):
    """Brief references (run_id=None) or the images attached to one edit run."""
    with connect() as db:
        if run_id:
            rows = db.execute("""SELECT filename, mime, note, field FROM reference_images
                                 WHERE brief_id=? AND run_id=? ORDER BY position""", (brief_id, run_id)).fetchall()
        else:
            rows = db.execute("""SELECT filename, mime, note, field FROM reference_images
                                 WHERE brief_id=? AND run_id IS NULL ORDER BY position""", (brief_id,)).fetchall()
    out = []
    for r in rows:
        path = settings.reference_dir / Path(r["filename"]).name
        if path.is_file():
            out.append({"bytes": path.read_bytes(), "mime": r["mime"], "note": r["note"], "field": r["field"]})
    return out


# ---------- generations ----------

def add_generation(user_id, brief_id, run_id, model, ratio, prompt, status, duration_ms,
                   image_bytes=None, error=None, reference_count=0, parent_id=None, edit_instruction=None):
    generation_id = str(uuid4())
    filename = None
    if status == "success" and image_bytes:
        filename = f"{generation_id}.png"
        _write_atomic(settings.output_dir, filename, image_bytes)
    with connect() as db:
        db.execute("""INSERT INTO generations
            (id,brief_id,user_id,created_at,model,aspect_ratio,prompt_used,status,duration_ms,image_filename,error,
             reference_count,run_id,parent_id,edit_instruction)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (generation_id, brief_id, user_id, now(), model, ratio, prompt, status, duration_ms, filename,
             (error or "")[:400], reference_count, run_id, parent_id, edit_instruction))
    return generation_id


def set_review(generation_id, review):
    with connect() as db:
        db.execute("UPDATE generations SET review=? WHERE id=?", (json.dumps(review, ensure_ascii=False), generation_id))


def generation_meta(generation_id):
    with connect() as db:
        row = db.execute("""SELECT id, brief_id, user_id, aspect_ratio, prompt_used, status, parent_id, edit_instruction
                            FROM generations WHERE id=?""", (generation_id,)).fetchone()
    return dict(row) if row else None


def generation_image(generation_id):
    with connect() as db:
        row = db.execute("SELECT image_filename FROM generations WHERE id=? AND status='success'",
                         (generation_id,)).fetchone()
    if not row or not row["image_filename"]:
        return None
    path = settings.output_dir / Path(row["image_filename"]).name
    return path.read_bytes() if path.is_file() else None


# ---------- image files for the API ----------

def image_file(kind, image_id):
    """Returns (path, mime, owner_id) or (None, None, None)."""
    with connect() as db:
        if kind == "ref":
            row = db.execute("SELECT user_id, filename, mime FROM reference_images WHERE id=?", (image_id,)).fetchone()
        else:
            row = db.execute("""SELECT user_id, image_filename AS filename, 'image/png' AS mime FROM generations
                                WHERE id=? AND status='success'""", (image_id,)).fetchone()
    if not row or not row["filename"]:
        return None, None, None
    folder = settings.reference_dir if kind == "ref" else settings.output_dir
    path = folder / Path(row["filename"]).name
    return (path, row["mime"], row["user_id"]) if path.is_file() else (None, None, None)


def stats():
    with connect() as db:
        q = lambda sql: db.execute(sql).fetchone()[0]  # noqa: E731
        return {
            "users": q("SELECT COUNT(*) FROM users"),
            "briefs": q("SELECT COUNT(*) FROM briefs"),
            "agent_runs": q("SELECT COUNT(*) FROM agent_runs"),
            "generations": q("SELECT COUNT(*) FROM generations"),
            "generations_failed": q("SELECT COUNT(*) FROM generations WHERE status='failed'"),
            "edits": q("SELECT COUNT(*) FROM generations WHERE parent_id IS NOT NULL"),
            "reference_images": q("SELECT COUNT(*) FROM reference_images"),
        }
