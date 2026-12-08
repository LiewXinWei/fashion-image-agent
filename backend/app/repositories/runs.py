"""Agent pipeline runs and their steps."""
import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from ..db import connect, now

STALE_MINUTES = 15  # a run with no progress for this long is treated as dead (e.g. server restarted)


def create(brief_id, user_id, options, context):
    run_id, ts = str(uuid4()), now()
    with connect() as db:
        db.execute("INSERT INTO agent_runs VALUES (?,?,?,?,?,?,?,?,?)",
                   (run_id, brief_id, user_id, ts, ts, "queued", json.dumps(options), json.dumps(context), None))
    return run_id


def set_status(run_id, status, error=None, context=None):
    with connect() as db:
        if context is not None:
            db.execute("UPDATE agent_runs SET status=?, error=?, context=?, updated_at=? WHERE id=?",
                       (status, error, json.dumps(context, ensure_ascii=False), now(), run_id))
        else:
            db.execute("UPDATE agent_runs SET status=?, error=?, updated_at=? WHERE id=?",
                       (status, error, now(), run_id))


def claim_waiting(run_id, options, context):
    """Atomically move a waiting run back to queued with updated options/context.
    Only one caller can win, so double 'continue' clicks can't start two threads."""
    with connect() as db:
        cur = db.execute("""UPDATE agent_runs SET status='queued', options=?, context=?, updated_at=?
                            WHERE id=? AND status='waiting'""",
                         (json.dumps(options), json.dumps(context, ensure_ascii=False), now(), run_id))
    return cur.rowcount == 1


def start_step(run_id, agent, title):
    with connect() as db:
        position = db.execute("SELECT COUNT(*) FROM agent_steps WHERE run_id=?", (run_id,)).fetchone()[0]
        cur = db.execute("""INSERT INTO agent_steps (run_id, position, agent, title, status, started_at)
                            VALUES (?,?,?,?, 'running', ?)""", (run_id, position, agent, title, now()))
        db.execute("UPDATE agent_runs SET status='running', updated_at=? WHERE id=?", (now(), run_id))
    return cur.lastrowid


def finish_step(step_id, status, duration_ms, summary="", output=None, error=None):
    with connect() as db:
        db.execute("""UPDATE agent_steps SET status=?, finished_at=?, duration_ms=?, summary=?, output=?, error=?
                      WHERE id=?""",
                   (status, now(), duration_ms, summary[:500], json.dumps(output or {}, ensure_ascii=False),
                    (error or "")[:500] or None, step_id))
        db.execute("UPDATE agent_runs SET updated_at=? WHERE id=(SELECT run_id FROM agent_steps WHERE id=?)",
                   (now(), step_id))


def _fail_if_stale(db, run):
    if run["status"] not in ("queued", "running"):
        return run
    updated = datetime.fromisoformat(run["updated_at"])
    if datetime.now(timezone.utc) - updated < timedelta(minutes=STALE_MINUTES):
        return run
    msg = "Run stopped responding (server may have restarted)."
    db.execute("UPDATE agent_steps SET status='failed', error=?, finished_at=? WHERE run_id=? AND status='running'",
               (msg, now(), run["id"]))
    db.execute("UPDATE agent_runs SET status='failed', error=?, updated_at=? WHERE id=?", (msg, now(), run["id"]))
    return {**run, "status": "failed", "error": msg}


def get(run_id, user_id=None):
    with connect() as db:
        row = db.execute("SELECT * FROM agent_runs WHERE id=?", (run_id,)).fetchone()
        if not row or (user_id and row["user_id"] != user_id):
            return None
        run = _fail_if_stale(db, dict(row))
        run["options"] = json.loads(run["options"])
        run["context"] = json.loads(run["context"])
        run["steps"] = []
        for s in db.execute("SELECT * FROM agent_steps WHERE run_id=? ORDER BY position", (run_id,)):
            step = dict(s)
            step["output"] = json.loads(step["output"])
            run["steps"].append(step)
    return run
