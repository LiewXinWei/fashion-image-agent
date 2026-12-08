import json

from conftest import make_user, png_bytes
from test_api import create


def finished_image(c, h):
    run = create(c, h, options={"pause_after_prompt": False, "review": False}).json()["run"]
    return run["brief_id"], run["generation_ids"][0]


def edit(c, h, gen_id, instruction="Change the background to a beach at sunset", options=None, images=(), notes=()):
    files = [("images", (f"e{i}.png", d, "image/png")) for i, d in enumerate(images)]
    return c.post(f"/api/v1/generations/{gen_id}/edits", headers=h, files=files or None,
                  data={"instruction": instruction, "options": json.dumps(options or {}), "notes": json.dumps(list(notes))})


def test_edit_run_with_reference_and_review(fakes):
    c, h, _ = make_user()
    brief_id, gen_id = finished_image(c, h)
    r = edit(c, h, gen_id, images=[png_bytes("yellow")], notes=["use as the new background"])
    assert r.status_code == 201, r.text
    run = r.json()
    assert run["kind"] == "edit" and run["status"] == "done"
    assert [s["agent"] for s in run["steps"]] == ["edit", "review"]
    call = fakes.edit_calls[0]
    assert "Change the background to a beach at sunset" in call["instruction"] and "Keep everything else" in call["instruction"]
    assert call["source_is_png"] and call["labels"] == ["Reference image 1 for the edit (use as the new background):"]
    # review compared against the original
    assert fakes.review_calls[0]["refs"][0] == "Original image before the edit:"
    assert "requested edit was" in fakes.review_calls[0]["instructions"]
    assert run["source_url"] and run["edit_instruction"].startswith("Change the background")

    b = c.get(f"/api/v1/briefs/{brief_id}", headers=h).json()
    edited = [g for g in b["generations"] if g["parent_id"] == gen_id][0]
    assert edited["edit_instruction"].startswith("Change the background") and edited["review"]["passed"]
    assert len(edited["edit_references"]) == 1 and c.get(edited["edit_references"][0]["url"]).status_code == 200
    assert len(b["references"]) == 0          # edit images don't become brief references

    # edit the edit (chain)
    r2 = edit(c, h, edited["id"], "Make her smile softly", options={"review": False})
    assert r2.status_code == 201 and r2.json()["steps"][1]["status"] == "skipped"
    assert c.get(f"/api/v1/briefs/{brief_id}", headers=h).json()["generations"][0]["parent_id"] == edited["id"]


def test_edit_retry_uses_clearer_instruction(fakes):
    c, h, _ = make_user()
    _, gen_id = finished_image(c, h)
    fakes.reviews = [{"score": 4, "passed": False, "issues": ["face changed"], "suggested_prompt": "Change only the background; keep her face identical"},
                     {"score": 9, "passed": True, "issues": [], "suggested_prompt": ""}]
    run = edit(c, h, gen_id, options={"retries": 1}).json()
    assert [s["agent"] for s in run["steps"]] == ["edit", "review", "edit", "review"]
    assert "keep her face identical" in fakes.edit_calls[1]["instruction"]


def test_edit_rules(fakes):
    c, h, _ = make_user()
    brief_id, gen_id = finished_image(c, h)
    assert edit(c, h, gen_id, "x").status_code == 400
    assert edit(c, h, gen_id, images=[png_bytes()] * 4).status_code == 400
    assert edit(c, h, "nope").status_code == 404
    c2, h2, _ = make_user()
    assert edit(c2, h2, gen_id).status_code == 404       # can't edit someone else's image
    fakes.edit_error = RuntimeError("safety block")
    run = edit(c, h, gen_id).json()
    assert run["status"] == "failed" and "safety block" in run["error"]
    failed = c.get(f"/api/v1/briefs/{brief_id}", headers=h).json()["generations"][0]
    assert failed["status"] == "failed" and failed["parent_id"] == gen_id
    assert edit(c, h, failed["id"]).status_code == 400    # failed image can't be edited


def test_prompt_provider_gemini(fakes, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(type(settings), "prompt_provider", "gemini")
    c, h, _ = make_user()
    run = create(c, h).json()["run"]
    assert run["prompt"].startswith("Gemini-written") and fakes.qwen_calls == [] and len(fakes.text_calls) == 1
    cfg = c.get("/api/v1/config").json()
    assert cfg["prompt_provider"] == "gemini" and "Gemini" in cfg["agents"][1]["role"]
    assert [a["name"] for a in cfg["edit_agents"]] == ["edit", "review"]
