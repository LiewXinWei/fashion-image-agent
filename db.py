"""Local SQLite storage for Agent Studio: users, sessions, briefs, reference images, generations."""
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parent
DATA = Path(os.getenv("STUDIO_DATA_DIR", ROOT / "data"))
DB_PATH = DATA / "studio.sqlite3"
IMAGE_DIR = DATA / "images"        # generated outputs
REF_DIR = DATA / "references"      # user-uploaded reference images
ITERATIONS = 600_000
SESSION_DAYS = int(os.getenv("STUDIO_SESSION_DAYS", "7"))


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def connect():
    for folder in (DATA, IMAGE_DIR, REF_DIR):
        folder.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH, timeout=15)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA journal_mode=WAL")
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _columns(db, table):
    return {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}


def init_db():
    with connect() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user' CHECK(role IN ('user','admin')),
            created_at TEXT NOT NULL
        );
        CREATE UNIQUE INDEX IF NOT EXISTS only_one_admin
            ON users(role) WHERE role='admin';

        CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY,
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id);

        CREATE TABLE IF NOT EXISTS briefs (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL REFERENCES users(id),
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            original_prompt TEXT NOT NULL,
            creative_direction TEXT NOT NULL,
            refined_prompt TEXT NOT NULL,
            refinement_model TEXT NOT NULL,
            duration_ms INTEGER NOT NULL,
            status TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS briefs_user ON briefs(user_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS briefs_created ON briefs(created_at DESC);

        CREATE TABLE IF NOT EXISTS reference_images (
            id TEXT PRIMARY KEY,
            brief_id TEXT NOT NULL REFERENCES briefs(id),
            user_id TEXT NOT NULL REFERENCES users(id),
            position INTEGER NOT NULL,
            created_at TEXT NOT NULL,
            filename TEXT NOT NULL,
            mime TEXT NOT NULL,
            width INTEGER NOT NULL,
            height INTEGER NOT NULL,
            original_name TEXT,
            note TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS refs_brief ON reference_images(brief_id, position);

        CREATE TABLE IF NOT EXISTS generations (
            id TEXT PRIMARY KEY,
            brief_id TEXT NOT NULL REFERENCES briefs(id),
            user_id TEXT NOT NULL REFERENCES users(id),
            created_at TEXT NOT NULL,
            model TEXT NOT NULL,
            aspect_ratio TEXT NOT NULL,
            prompt_used TEXT NOT NULL,
            status TEXT NOT NULL CHECK(status IN ('success','failed')),
            duration_ms INTEGER NOT NULL,
            image_filename TEXT,
            error TEXT
        );
        CREATE INDEX IF NOT EXISTS generations_user ON generations(user_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS generations_brief ON generations(brief_id, created_at DESC);
        """)
        # Upgrade databases created by the Streamlit version.
        if "last_login_at" not in _columns(db, "users"):
            db.execute("ALTER TABLE users ADD COLUMN last_login_at TEXT")
        if "field" not in _columns(db, "reference_images"):
            db.execute("ALTER TABLE reference_images ADD COLUMN field TEXT NOT NULL DEFAULT ''")
        if "reference_count" not in _columns(db, "generations"):
            db.execute("ALTER TABLE generations ADD COLUMN reference_count INTEGER NOT NULL DEFAULT 0")
        db.execute("DELETE FROM sessions WHERE expires_at < ?", (now(),))


# ---------- Users & passwords ----------

def normalize_email(email):
    email = str(email or "").strip().lower()
    if len(email) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise ValueError("Enter a valid email address.")
    return email


def hash_password(password):
    if not 12 <= len(password or "") <= 1024:
        raise ValueError("Password must contain 12 to 1024 characters.")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}"


_DUMMY_HASH = None


def verify_password(password, encoded):
    try:
        scheme, iterations, salt, expected = encoded.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        actual = hashlib.pbkdf2_hmac("sha256", str(password).encode(), bytes.fromhex(salt), int(iterations))
        return hmac.compare_digest(actual, bytes.fromhex(expected))
    except (ValueError, TypeError, AttributeError):
        return False


def create_user(email, password, role="user"):
    if role not in ("user", "admin"):
        raise ValueError("Invalid role.")
    email = normalize_email(email)
    password_hash = hash_password(password)
    user_id = str(uuid4())
    try:
        with connect() as db:
            db.execute(
                "INSERT INTO users (id,email,password_hash,role,created_at) VALUES (?,?,?,?,?)",
                (user_id, email, password_hash, role, now()),
            )
    except sqlite3.IntegrityError as error:
        if role == "admin":
            raise ValueError("Email already registered, or an admin already exists.") from error
        raise ValueError("That email is already registered.") from error
    return {"id": user_id, "email": email, "role": role}


def authenticate(email, password):
    global _DUMMY_HASH
    try:
        email = normalize_email(email)
    except ValueError:
        return None
    with connect() as db:
        row = db.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    if not row:
        # Spend the same time as a real check so emails can't be probed by timing.
        _DUMMY_HASH = _DUMMY_HASH or hash_password("x" * 16)
        verify_password(password, _DUMMY_HASH)
        return None
    if not verify_password(password, row["password_hash"]):
        return None
    return {"id": row["id"], "email": row["email"], "role": row["role"]}


def change_password(user_id, current, new):
    with connect() as db:
        row = db.execute("SELECT password_hash FROM users WHERE id=?", (user_id,)).fetchone()
    if not row or not verify_password(current, row["password_hash"]):
        raise ValueError("Current password is incorrect.")
    new_hash = hash_password(new)
    with connect() as db:
        db.execute("UPDATE users SET password_hash=? WHERE id=?", (new_hash, user_id))
        db.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))


# ---------- Sessions ----------

def _token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(user_id):
    token = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)
    with connect() as db:
        db.execute(
            "INSERT INTO sessions VALUES (?,?,?,?)",
            (_token_hash(token), user_id, now(), expires.isoformat(timespec="seconds")),
        )
        db.execute("UPDATE users SET last_login_at=? WHERE id=?", (now(), user_id))
    return token, SESSION_DAYS * 86400


def user_for_session(token):
    if not token:
        return None
    with connect() as db:
        row = db.execute("""
            SELECT u.id, u.email, u.role FROM sessions s JOIN users u ON u.id=s.user_id
            WHERE s.token_hash=? AND s.expires_at > ?
        """, (_token_hash(token), now())).fetchone()
    return dict(row) if row else None


def delete_session(token):
    if token:
        with connect() as db:
            db.execute("DELETE FROM sessions WHERE token_hash=?", (_token_hash(token),))


# ---------- Briefs ----------

def _brief_row(row):
    item = dict(row)
    item["creative_direction"] = json.loads(item["creative_direction"])
    return item


def save_brief(user_id, original, details, refined, model, duration_ms, status="prompt_refined"):
    brief_id, timestamp = str(uuid4()), now()
    with connect() as db:
        db.execute(
            "INSERT INTO briefs VALUES (?,?,?,?,?,?,?,?,?,?)",
            (brief_id, user_id, timestamp, timestamp, original,
             json.dumps(details, ensure_ascii=False), refined, model, duration_ms, status),
        )
    return brief_id


def edit_brief(user_id, brief_id, refined):
    with connect() as db:
        cursor = db.execute("""
            UPDATE briefs SET refined_prompt=?, updated_at=?,
                status=CASE WHEN status='image_generated' THEN status ELSE 'prompt_edited' END
            WHERE id=? AND user_id=?
        """, (refined, now(), brief_id, user_id))
    return cursor.rowcount == 1


def mark_generated(user_id, brief_id):
    with connect() as db:
        db.execute("UPDATE briefs SET status='image_generated', updated_at=? WHERE id=? AND user_id=?",
                   (now(), brief_id, user_id))


def get_brief(user_id, brief_id, as_admin=False):
    """Return a brief with its references and generations. Admins may read any brief."""
    with connect() as db:
        if as_admin:
            row = db.execute("""
                SELECT b.*, u.email AS owner_email FROM briefs b JOIN users u ON u.id=b.user_id
                WHERE b.id=?""", (brief_id,)).fetchone()
        else:
            row = db.execute("SELECT * FROM briefs WHERE id=? AND user_id=?", (brief_id, user_id)).fetchone()
        if not row:
            return None
        item = _brief_row(row)
        _attach_children(db, [item])
    return item


def _attach_children(db, briefs):
    if not briefs:
        return
    ids = [b["id"] for b in briefs]
    marks = ",".join("?" * len(ids))
    refs, gens = {}, {}
    for r in db.execute(f"""
        SELECT id, brief_id, position, width, height, original_name, note, mime, field
        FROM reference_images WHERE brief_id IN ({marks}) ORDER BY position""", ids):
        refs.setdefault(r["brief_id"], []).append(dict(r))
    for g in db.execute(f"""
        SELECT id, brief_id, created_at, model, aspect_ratio, prompt_used, status,
               duration_ms, error, reference_count, image_filename IS NOT NULL AS has_image
        FROM generations WHERE brief_id IN ({marks}) ORDER BY created_at DESC, rowid DESC""", ids):
        gens.setdefault(g["brief_id"], []).append(dict(g))
    for b in briefs:
        b["references"] = refs.get(b["id"], [])
        b["generations"] = gens.get(b["id"], [])


def list_briefs(user_id=None, query="", limit=50, offset=0):
    """user_id=None lists everyone's briefs (admin use only)."""
    where, args = [], []
    if user_id:
        where.append("b.user_id=?")
        args.append(user_id)
    if query:
        where.append("(b.original_prompt LIKE ? OR b.refined_prompt LIKE ? OR u.email LIKE ?)")
        like = f"%{query}%"
        args += [like, like, like]
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    with connect() as db:
        total = db.execute(f"SELECT COUNT(*) FROM briefs b JOIN users u ON u.id=b.user_id {clause}", args).fetchone()[0]
        rows = db.execute(f"""
            SELECT b.*, u.email AS owner_email FROM briefs b JOIN users u ON u.id=b.user_id
            {clause} ORDER BY b.created_at DESC, b.rowid DESC LIMIT ? OFFSET ?""", args + [limit, offset]).fetchall()
        items = [_brief_row(r) for r in rows]
        _attach_children(db, items)
    return items, total


# ---------- Images ----------

def _write_atomic(folder, filename, data):
    destination = folder / filename
    temporary = folder / f".{filename}.tmp"
    try:
        temporary.write_bytes(data)
        os.replace(temporary, destination)
    finally:
        temporary.unlink(missing_ok=True)


def save_reference(user_id, brief_id, position, image):
    """image: dict with bytes, mime, ext, width, height, original_name, note, field."""
    ref_id = str(uuid4())
    filename = f"{ref_id}.{image['ext']}"
    _write_atomic(REF_DIR, filename, image["bytes"])
    with connect() as db:
        db.execute("""INSERT INTO reference_images
            (id,brief_id,user_id,position,created_at,filename,mime,width,height,original_name,note,field)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (ref_id, brief_id, user_id, position, now(), filename, image["mime"],
             image["width"], image["height"], image.get("original_name"), image.get("note", ""),
             image.get("field", "")))
    return ref_id


def reference_files(brief_id):
    """Ordered dicts {bytes, mime, note, field} for the Gemini call."""
    with connect() as db:
        rows = db.execute("SELECT filename, mime, note, field FROM reference_images WHERE brief_id=? ORDER BY position",
                          (brief_id,)).fetchall()
    out = []
    for r in rows:
        path = REF_DIR / Path(r["filename"]).name
        if path.is_file():
            out.append({"bytes": path.read_bytes(), "mime": r["mime"], "note": r["note"], "field": r["field"]})
    return out


def save_generation(user_id, brief_id, model, ratio, prompt, status, duration_ms,
                    image_bytes=None, error=None, reference_count=0):
    generation_id = str(uuid4())
    filename = None
    if status == "success" and image_bytes:
        filename = f"{generation_id}.png"
        _write_atomic(IMAGE_DIR, filename, image_bytes)
    with connect() as db:
        db.execute("""INSERT INTO generations
            (id,brief_id,user_id,created_at,model,aspect_ratio,prompt_used,status,duration_ms,image_filename,error,reference_count)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (generation_id, brief_id, user_id, now(), model, ratio, prompt, status,
             duration_ms, filename, (error or "")[:400], reference_count))
    return generation_id


def image_path(kind, image_id, user):
    """Resolve an image file the user may view (owner, or admin for anything)."""
    table, folder, column = {
        "ref": ("reference_images", REF_DIR, "filename"),
        "gen": ("generations", IMAGE_DIR, "image_filename"),
    }[kind]
    with connect() as db:
        extra = "" if kind == "ref" else " AND status='success'"
        mime_col = "mime" if kind == "ref" else "'image/png' AS mime"
        row = db.execute(f"SELECT user_id, {column} AS filename, {mime_col} FROM {table} WHERE id=?{extra}",
                         (image_id,)).fetchone()
    if not row or not row["filename"]:
        return None, None
    if row["user_id"] != user["id"] and user["role"] != "admin":
        return None, None
    path = folder / Path(row["filename"]).name
    return (path, row["mime"]) if path.is_file() else (None, None)


# ---------- Admin ----------

def admin_stats():
    with connect() as db:
        q = lambda sql: db.execute(sql).fetchone()[0]
        stats = {
            "users": q("SELECT COUNT(*) FROM users"),
            "briefs": q("SELECT COUNT(*) FROM briefs"),
            "generations": q("SELECT COUNT(*) FROM generations"),
            "generations_failed": q("SELECT COUNT(*) FROM generations WHERE status='failed'"),
            "reference_images": q("SELECT COUNT(*) FROM reference_images"),
        }
        users = [dict(r) for r in db.execute("""
            SELECT u.id, u.email, u.role, u.created_at, u.last_login_at,
                (SELECT COUNT(*) FROM briefs b WHERE b.user_id=u.id) AS briefs,
                (SELECT COUNT(*) FROM generations g WHERE g.user_id=u.id) AS generations
            FROM users u ORDER BY u.created_at DESC""")]
    return stats, users
