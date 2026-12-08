import json

from fastapi.testclient import TestClient

from app.main import app
from conftest import make_user, png_bytes


def create(client, h, prompt="A model in a cafe", details=None, options=None, images=(), fields=(), notes=()):
    files = [("images", (f"img{i}.png", data, "image/png")) for i, data in enumerate(images)]
    return client.post("/api/v1/briefs", headers=h, files=files or None, data={
        "prompt": prompt, "details": json.dumps(details or {}), "options": json.dumps(options or {}),
        "fields": json.dumps(list(fields)), "notes": json.dumps(list(notes))})


def test_auth_flow_and_swagger():
    c = TestClient(app)
    assert c.get("/docs").status_code == 200
    assert "/api/v1/runs/{run_id}" in c.get("/openapi.json").json()["paths"]
    assert c.get("/api/v1/auth/me").status_code == 401
    assert c.post("/api/v1/auth/register", json={"email": "bad", "password": "x" * 12}).status_code == 400
    assert c.post("/api/v1/auth/register", json={"email": "a@b.co", "password": "short"}).status_code == 400
    r = c.post("/api/v1/auth/register", json={"email": "Swag@Example.com", "password": "a-long-password-1"})
    assert r.status_code == 200 and r.json()["user"]["email"] == "swag@example.com"
    # Swagger's Authorize button uses the form endpoint
    r = c.post("/api/v1/auth/token", data={"username": "swag@example.com", "password": "a-long-password-1"})
    assert r.status_code == 200
    h = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert c.get("/api/v1/auth/me", headers=h).json()["email"] == "swag@example.com"
    assert c.post("/api/v1/auth/logout", headers=h).status_code == 200
    assert c.get("/api/v1/auth/me", headers=h).status_code == 401


def test_cors_for_github_pages():
    c = TestClient(app)
    r = c.options("/api/v1/briefs", headers={"Origin": "https://example.github.io",
                                             "Access-Control-Request-Method": "POST",
                                             "Access-Control-Request-Headers": "authorization"})
    assert r.headers.get("access-control-allow-origin") == "https://example.github.io"
    r = c.options("/api/v1/briefs", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"})
    assert r.headers.get("access-control-allow-origin") is None


def test_pipeline_pauses_then_continues(fakes):
    c, h, _ = make_user()
    r = create(c, h, details={"mood": "calm", "aspect_ratio": "4:5"},
               images=[png_bytes("blue"), png_bytes("red")], fields=["pose", "location"])
    assert r.status_code == 201, r.text
    brief, run = r.json()["brief"], r.json()["run"]
    # general-first then field order: location before pose
    assert [x["field"] for x in brief["references"]] == ["location", "pose"]
    assert run["status"] == "waiting"
    assert [s["agent"] for s in run["steps"]] == ["brief", "prompt"]
    assert all(s["status"] == "done" for s in run["steps"])
    assert "2 reference images" in run["steps"][0]["summary"]
    assert fakes.qwen_calls[0]["given_as_images"] == ["location", "pose"]
    assert run["prompt"].startswith("Editorial photo")
    assert fakes.gen_calls == []  # nothing paid yet

    r = c.post(f"/api/v1/runs/{run['id']}/continue", headers=h, json={"prompt": "My edited prompt text here"})
    assert r.status_code == 200, r.text
    run = r.json()
    assert run["status"] == "done"
    assert [s["agent"] for s in run["steps"]] == ["brief", "prompt", "image", "review"]
    assert fakes.gen_calls[0]["prompt"] == "My edited prompt text here" and fakes.gen_calls[0]["ratio"] == "4:5"
    assert fakes.gen_calls[0]["labels"] == ["Reference image 1 (location / setting):", "Reference image 2 (pose / action):"]
    assert run["review"]["score"] == 8 and run["review"]["passed"]
    img_url = run["steps"][2]["output"]["url"]
    assert c.get(img_url).content[:4] == b"\x89PNG"  # signed URL works with no token
    # second continue is refused
    assert c.post(f"/api/v1/runs/{run['id']}/continue", headers=h, json={}).status_code == 409

    b = c.get(f"/api/v1/briefs/{brief['id']}", headers=h).json()
    assert b["status"] == "image_generated" and b["refined_prompt"] == "My edited prompt text here"
    assert b["generations"][0]["review"]["score"] == 8 and b["runs"][0]["status"] == "done"


def test_full_run_with_retry(fakes):
    c, h, _ = make_user()
    fakes.reviews = [{"score": 4, "passed": False, "issues": ["no cafe"], "suggested_prompt": "Better prompt in a cafe"},
                     {"score": 9, "passed": True, "issues": [], "suggested_prompt": ""}]
    r = create(c, h, options={"pause_after_prompt": False, "retries": 1})
    run = r.json()["run"]
    assert run["status"] == "done", run
    assert [s["agent"] for s in run["steps"]] == ["brief", "prompt", "image", "review", "image", "review"]
    assert fakes.gen_calls[1]["prompt"] == "Better prompt in a cafe"
    assert run["retries_used"] == 1 and len(run["generation_ids"]) == 2


def test_review_passed_false_needs_score(fakes):
    c, h, _ = make_user()
    fakes.reviews = [{"score": 5, "passed": True, "issues": [], "suggested_prompt": ""}]
    run = create(c, h, options={"pause_after_prompt": False}).json()["run"]
    assert run["review"]["passed"] is False  # score below 7 can't pass


def test_review_off_and_qwen_down(fakes):
    c, h, _ = make_user()
    fakes.qwen_error = RuntimeError("Ollama request failed: down")
    run = create(c, h, details={"lighting": "soft"}, options={"pause_after_prompt": False, "review": False}).json()["run"]
    assert run["status"] == "done"
    assert run["steps"][1]["output"]["warning"] and "Lighting: soft" in run["prompt"]
    assert run["steps"][3]["status"] == "skipped" and fakes.review_calls == []


def test_image_failure_and_review_failure(fakes):
    c, h, _ = make_user()
    fakes.gen_error = RuntimeError("quota exceeded")
    run = create(c, h, options={"pause_after_prompt": False}).json()["run"]
    assert run["status"] == "failed" and "quota exceeded" in run["error"]
    assert run["steps"][-1]["agent"] == "image" and run["steps"][-1]["status"] == "failed"
    b = c.get(f"/api/v1/briefs/{run['brief_id']}", headers=h).json()
    assert b["generations"][0]["status"] == "failed"

    fakes.gen_error = None
    fakes.review_error = RuntimeError("review model missing")
    run = create(c, h, options={"pause_after_prompt": False}).json()["run"]
    assert run["status"] == "done" and "review model missing" in run["error"]  # image kept
    assert run["steps"][-1]["status"] == "failed" and len(run["generation_ids"]) == 1


def test_rerun_with_own_prompt(fakes):
    c, h, _ = make_user()
    brief = create(c, h).json()["brief"]
    r = c.post(f"/api/v1/briefs/{brief['id']}/runs", headers=h,
               json={"prompt": "Use exactly this prompt please", "pause_after_prompt": False, "review": False})
    assert r.status_code == 201
    assert r.json()["steps"][1]["summary"] == "Using the prompt you gave" and len(fakes.qwen_calls) == 1
    assert fakes.gen_calls[0]["prompt"] == "Use exactly this prompt please"


def test_upload_validation():
    c, h, _ = make_user()
    assert create(c, h, prompt="  ").status_code == 400
    assert c.post("/api/v1/briefs", headers=h, data={"prompt": "x"},
                  files=[("images", ("x.png", b"notanimage", "image/png"))]).status_code == 400
    assert create(c, h, images=[png_bytes()], fields=["hack"]).status_code == 400
    assert create(c, h, images=[png_bytes()] * 4, fields=["pose"] * 4).status_code == 400
    assert create(c, h, images=[png_bytes()] * 11).status_code == 400
    assert create(c, h, options={"retries": 9}).status_code == 400
    r = create(c, h, details={"evil": "x", "aspect_ratio": "7:1"})
    assert "evil" not in r.json()["brief"]["creative_direction"]
    assert r.json()["brief"]["creative_direction"]["aspect_ratio"] is None


def test_isolation_and_admin(fakes):
    c, h, alice = make_user()
    r = create(c, h, prompt="Alice secret cafe", images=[png_bytes()], fields=["location"],
               options={"pause_after_prompt": False})
    brief, run = r.json()["brief"], r.json()["run"]
    ref_id = brief["references"][0]["id"]

    c2, h2, _ = make_user()
    assert c2.get(f"/api/v1/briefs/{brief['id']}", headers=h2).status_code == 404
    assert c2.get(f"/api/v1/runs/{run['id']}", headers=h2).status_code == 404
    assert c2.post(f"/api/v1/briefs/{brief['id']}/runs", headers=h2, json={}).status_code == 404
    assert c2.get(f"/api/v1/images/ref/{ref_id}", headers=h2).status_code == 404       # no signature
    assert c2.get(f"/api/v1/images/ref/{ref_id}?exp=9999999999&sig=bad").status_code == 404
    assert c2.get("/api/v1/admin/overview", headers=h2).status_code == 403
    assert c2.get("/api/v1/briefs", headers=h2).json()["total"] == 0

    ca, ha, _ = make_user("admin")
    o = ca.get("/api/v1/admin/overview", headers=ha).json()
    assert o["stats"]["briefs"] >= 1 and any(u["email"] == alice["email"] for u in o["users"])
    page = ca.get(f"/api/v1/admin/briefs?user_id={alice['id']}&q=secret", headers=ha).json()
    assert page["total"] == 1 and page["items"][0]["owner_email"] == alice["email"]
    assert ca.get(f"/api/v1/runs/{run['id']}", headers=ha).status_code == 200
    assert ca.get(f"/api/v1/images/ref/{ref_id}", headers=ha).status_code == 200    # admin via token


def test_password_change_signs_out_others():
    c, h, user = make_user()
    r = c.post("/api/v1/auth/password", headers=h,
               json={"current_password": "a-long-password-1", "new_password": "another-long-pass"})
    assert r.status_code == 200
    assert c.get("/api/v1/auth/me", headers=h).status_code == 401     # old token gone
    h_new = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert c.get("/api/v1/auth/me", headers=h_new).status_code == 200


def test_login_throttle():
    c, _, user = make_user()
    codes = [c.post("/api/v1/auth/login", json={"email": user["email"], "password": "wrong-password"}).status_code
             for _ in range(10)]
    assert codes[-1] == 429


def test_v1_database_upgrade(tmp_path):
    import shutil, sqlite3
    src = "/home/claude/src/HVV/hvv_data/hvv.sqlite3"
    import os
    if not os.path.exists(src):
        return
    from app import db as dbmod
    from app.config import settings
    old = settings.data_dir
    try:
        settings.data_dir = tmp_path
        shutil.copy(src, tmp_path / "studio.sqlite3")
        dbmod.init_db()
        cols = {r[1] for r in sqlite3.connect(tmp_path / "studio.sqlite3").execute("PRAGMA table_info(generations)")}
        assert {"run_id", "review", "reference_count"} <= cols
    finally:
        settings.data_dir = old
