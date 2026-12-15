"""
database.py - local SQLite storage for the Sunvale Smart City Citizen Services Portal.

DEMO ONLY: all data in this project is fictional classroom data.

What this file does:
  * creates the tables the first time the app runs
  * seeds them ONCE from the CSV files in demo_data/ (never duplicates on restart)
  * offers small, safe helper functions the server uses (all SQL uses ? placeholders)

Command line helpers:
  python database.py --init     create tables and seed if empty (safe to repeat)
  python database.py --reset    DELETE everything and re-import the CSV files
"""
import csv
import os
import sqlite3
import sys
from contextlib import contextmanager
from datetime import datetime, timezone

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEMO_DIR = os.path.join(BASE_DIR, "demo_data")


def db_path():
    # Read at call time so tests can point to a temporary database.
    default = "/tmp/smartcity.db" if os.environ.get("VERCEL") else os.path.join(BASE_DIR, "smartcity.db")
    return os.environ.get("SMARTCITY_DB", default)


STATUSES = ["Submitted", "Under Review", "Assigned", "In Progress", "Resolved"]
PRIORITIES = ["Low", "Medium", "High", "Urgent"]
SERVICE_AREAS = ["Riverside", "Hillcrest", "Old Market", "Lakeview", "Greenfield", "Harbor Point"]
DEMO_LABEL = "DEMO DATA - fictional classroom prototype, not a real government system"


def now_str():
    """Current time in UTC as 'YYYY-MM-DD HH:MM:SS'."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


@contextmanager
def get_db():
    conn = sqlite3.connect(db_path(), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS categories (
    category TEXT PRIMARY KEY,
    department TEXT NOT NULL,
    default_priority TEXT NOT NULL,
    description TEXT
);
CREATE TABLE IF NOT EXISTS officers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    department TEXT NOT NULL,
    officer_name TEXT NOT NULL,
    UNIQUE (department, officer_name)
);
CREATE TABLE IF NOT EXISTS complaints (
    complaint_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    citizen_name TEXT NOT NULL,
    contact_email TEXT NOT NULL,
    service_area TEXT NOT NULL,
    description TEXT NOT NULL,
    clarification TEXT DEFAULT '',
    category TEXT NOT NULL,
    department TEXT NOT NULL,
    priority TEXT NOT NULL,
    ai_summary TEXT DEFAULT '',
    status TEXT NOT NULL,
    assigned_officer TEXT DEFAULT '',
    image_filename TEXT DEFAULT '',
    ai_assisted INTEGER NOT NULL DEFAULT 0,
    is_seed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS status_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    complaint_id TEXT NOT NULL REFERENCES complaints(complaint_id),
    changed_at TEXT NOT NULL,
    status TEXT NOT NULL,
    note TEXT DEFAULT '',
    updated_by TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS faq (
    faq_id TEXT PRIMARY KEY,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    keywords TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_history_complaint ON status_history(complaint_id);
CREATE INDEX IF NOT EXISTS idx_complaints_status ON complaints(status);
"""


def _read_csv(name):
    path = os.path.join(DEMO_DIR, name)
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def _seed(conn):
    """Import the CSV files. Called only when the database has not been seeded yet."""
    categories = _read_csv("categories_and_routing.csv")
    routing = {}
    for row in categories:
        routing[row["category"].strip()] = row["department"].strip()
        conn.execute(
            "INSERT OR IGNORE INTO categories (category, department, default_priority, description) "
            "VALUES (?, ?, ?, ?)",
            (row["category"].strip(), row["department"].strip(),
             row["default_priority"].strip(), row.get("description", "").strip()),
        )
    for row in _read_csv("officers.csv"):
        conn.execute(
            "INSERT OR IGNORE INTO officers (department, officer_name) VALUES (?, ?)",
            (row["department"].strip(), row["officer_name"].strip()),
        )
    for row in _read_csv("complaints.csv"):
        category = row["category"].strip()
        if category not in routing:
            raise ValueError(f"complaints.csv: unknown category '{category}' for {row['complaint_id']}")
        if row["status"].strip() not in STATUSES:
            raise ValueError(f"complaints.csv: bad status for {row['complaint_id']}")
        if row["priority"].strip() not in PRIORITIES:
            raise ValueError(f"complaints.csv: bad priority for {row['complaint_id']}")
        conn.execute(
            """INSERT OR IGNORE INTO complaints
               (complaint_id, created_at, citizen_name, contact_email, service_area, description,
                category, department, priority, status, assigned_officer, is_seed)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)""",
            (row["complaint_id"].strip(), row["created_at"].strip(), row["citizen_name"].strip(),
             row["contact_email"].strip(), row["service_area"].strip(), row["description"].strip(),
             category, routing[category],  # department always comes from the routing table
             row["priority"].strip(), row["status"].strip(), row.get("assigned_officer", "").strip()),
        )
    for row in _read_csv("status_history.csv"):
        conn.execute(
            "INSERT INTO status_history (complaint_id, changed_at, status, note, updated_by) "
            "VALUES (?, ?, ?, ?, ?)",
            (row["complaint_id"].strip(), row["changed_at"].strip(), row["status"].strip(),
             row.get("note", "").strip(), row.get("updated_by", "").strip()),
        )
    for row in _read_csv("approved_faq.csv"):
        conn.execute(
            "INSERT OR IGNORE INTO faq (faq_id, question, answer, keywords) VALUES (?, ?, ?, ?)",
            (row["faq_id"].strip(), row["question"].strip(), row["answer"].strip(),
             row.get("keywords", "").strip()),
        )
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('seeded', ?)", (now_str(),))


def init_db():
    """Create tables and seed once. Safe to call on every start."""
    with get_db() as conn:
        conn.executescript(SCHEMA)
        done = conn.execute("SELECT value FROM meta WHERE key = 'seeded'").fetchone()
        if not done:
            _seed(conn)


def reset_db():
    """Delete the database file and import the CSV files again (wipes new complaints)."""
    path = db_path()
    if os.path.exists(path):
        os.remove(path)
    init_db()


# ---------------------------------------------------------------- lookups

def get_categories():
    with get_db() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM categories ORDER BY rowid")]


def get_routing():
    return {c["category"]: c for c in get_categories()}


def get_officers():
    with get_db() as conn:
        rows = conn.execute("SELECT department, officer_name FROM officers ORDER BY id").fetchall()
    result = {}
    for r in rows:
        result.setdefault(r["department"], []).append(r["officer_name"])
    return result


def get_faq():
    with get_db() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM faq ORDER BY faq_id")]


# ---------------------------------------------------------------- complaints

def _next_id(conn):
    row = conn.execute(
        "SELECT MAX(CAST(SUBSTR(complaint_id, 4) AS INTEGER)) AS m FROM complaints"
    ).fetchone()
    return f"SC-{max(1000, row['m'] or 0) + 1}"


def create_complaint(data):
    """
    Insert a confirmed complaint. `data` must already be validated by the server.
    The ID and timestamp are created here, at the moment of confirmation.
    """
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")  # lock so two people cannot get the same ID
        cid = _next_id(conn)
        created = now_str()
        conn.execute(
            """INSERT INTO complaints
               (complaint_id, created_at, citizen_name, contact_email, service_area, description,
                clarification, category, department, priority, ai_summary, status,
                image_filename, ai_assisted, is_seed)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Submitted', ?, ?, 0)""",
            (cid, created, data["citizen_name"], data["contact_email"], data["service_area"],
             data["description"], data.get("clarification", ""), data["category"],
             data["department"], data["priority"], data.get("summary", ""),
             data.get("image_filename", ""), 1 if data.get("ai_assisted") else 0),
        )
        conn.execute(
            "INSERT INTO status_history (complaint_id, changed_at, status, note, updated_by) "
            "VALUES (?, ?, 'Submitted', ?, 'Citizen (demo)')",
            (cid, created, "Complaint confirmed by the citizen and received (demo record)."),
        )
    return get_complaint(cid)


def get_complaint(complaint_id):
    with get_db() as conn:
        row = conn.execute("SELECT * FROM complaints WHERE complaint_id = ?", (complaint_id,)).fetchone()
        return dict(row) if row else None


def get_history(complaint_id):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT changed_at, status, note, updated_by FROM status_history "
            "WHERE complaint_id = ? ORDER BY changed_at, id",
            (complaint_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def _like_escape(text):
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def list_complaints(filters=None):
    """Filters: status, category, department, priority, service_area, q (text search)."""
    filters = filters or {}
    where, params = [], []
    for key in ("status", "category", "department", "priority", "service_area"):
        value = (filters.get(key) or "").strip()
        if value:
            where.append(f"{key} = ?")  # key comes from the fixed tuple above, never from the user
            params.append(value)
    q = (filters.get("q") or "").strip()
    if q:
        like = f"%{_like_escape(q)}%"
        where.append("(complaint_id LIKE ? ESCAPE '\\' OR description LIKE ? ESCAPE '\\' "
                     "OR citizen_name LIKE ? ESCAPE '\\')")
        params += [like, like, like]
    sql = "SELECT * FROM complaints"
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY created_at DESC, complaint_id DESC"
    with get_db() as conn:
        return [dict(r) for r in conn.execute(sql, params)]


def stats():
    out = {}
    with get_db() as conn:
        out["total"] = conn.execute("SELECT COUNT(*) FROM complaints").fetchone()[0]
        for key in ("status", "category", "priority", "department"):
            rows = conn.execute(f"SELECT {key} AS k, COUNT(*) AS n FROM complaints GROUP BY {key}").fetchall()
            out["by_" + key] = {r["k"]: r["n"] for r in rows}
    out["resolved"] = out["by_status"].get("Resolved", 0)
    out["open"] = out["total"] - out["resolved"]
    return out


def update_complaint(complaint_id, status=None, officer=None, note="", updated_by="Demo Admin"):
    """
    Demo admin action. Appends to the history so it always matches what happened.
    Returns the updated complaint, or None when the ID does not exist.
    """
    with get_db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM complaints WHERE complaint_id = ?", (complaint_id,)).fetchone()
        if not row:
            return None
        new_status = status or row["status"]
        changes = []
        if status and status != row["status"]:
            changes.append(f"Status changed from {row['status']} to {status}.")
        if officer is not None and officer != row["assigned_officer"]:
            changes.append(f"Officer assigned: {officer}." if officer else "Officer assignment cleared.")
        note = (note or "").strip()
        if not changes and not note:
            return dict(row)  # nothing to do
        text = " ".join(changes + ([f"Note: {note}"] if note else []))
        conn.execute(
            "UPDATE complaints SET status = ?, assigned_officer = ? WHERE complaint_id = ?",
            (new_status, row["assigned_officer"] if officer is None else officer, complaint_id),
        )
        conn.execute(
            "INSERT INTO status_history (complaint_id, changed_at, status, note, updated_by) "
            "VALUES (?, ?, ?, ?, ?)",
            (complaint_id, now_str(), new_status, text, updated_by),
        )
    return get_complaint(complaint_id)


if __name__ == "__main__":
    if "--reset" in sys.argv:
        reset_db()
        print("Database reset and re-imported from demo_data/*.csv")
    else:
        init_db()
        print("Database ready:", db_path())
    print("Complaints stored:", stats()["total"])
