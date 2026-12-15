"""
server.py - Flask web server for the Sunvale Smart City Citizen Services Portal.

DEMO ONLY: fictional city, fictional data, simulated admin. Not a real government system.

Run it with:   python server.py      then open  http://127.0.0.1:5000
"""
import csv
import hmac
import io
import logging
import os
import re
import secrets
import time
import uuid
from collections import defaultdict, deque
from functools import wraps

from flask import Flask, Response, jsonify, request, send_from_directory, session
from werkzeug.exceptions import HTTPException

try:  # python-dotenv reads the .env file (kept out of Git)
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:  # the app still runs; variables just must be set another way
    pass

import ai_features
import database as db

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = "/tmp/uploads" if os.environ.get("VERCEL") else os.path.join(BASE_DIR, "uploads")
MAX_IMAGE_BYTES = 2 * 1024 * 1024          # 2 MB per photo
ALLOWED_IMAGE_TYPES = {"jpg", "png", "webp"}
DESC_MIN, DESC_MAX, CLAR_MAX = 10, 1000, 600

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = MAX_IMAGE_BYTES + 512 * 1024
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
logging.basicConfig(level=logging.INFO)
log = logging.getLogger("smartcity")


def admin_pin():
    return os.environ.get("DEMO_ADMIN_PIN", "demo1234")


# ------------------------------------------------------------------ small helpers

def err(message, status=400):
    return jsonify({"ok": False, "error": message}), status


_hits = defaultdict(deque)


def too_many(bucket, limit, window=60):
    """Tiny in-memory rate limit (per visitor address) to protect the free AI quota."""
    key = (bucket, request.remote_addr)
    now = time.time()
    q = _hits[key]
    while q and now - q[0] > window:
        q.popleft()
    if len(q) >= limit:
        return True
    q.append(now)
    return False


def require_admin(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("demo_admin"):
            return err("Please sign in to the demo admin area first.", 401)
        return fn(*args, **kwargs)
    return wrapper


def json_body():
    """Mutating endpoints need real JSON. Browsers cannot send that cross-site without
    permission, which gives simple protection against forged requests."""
    if not request.is_json:
        return None
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


SENSITIVE_DIGITS = re.compile(r"\d[\d\s\-]{8,}\d")   # 10+ digits: phone, ID or card numbers
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,120}\.[A-Za-z]{2,}$")


def text_field(data, key, label, min_len, max_len, required=True):
    value = data.get(key, "")
    if not isinstance(value, str):
        return None, f"{label} must be text."
    value = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", value).strip()
    if not value and not required:
        return "", None
    if len(value) < min_len:
        return None, f"{label} is too short (at least {min_len} characters)."
    if len(value) > max_len:
        return None, f"{label} is too long (at most {max_len} characters)."
    if SENSITIVE_DIGITS.search(value):
        return None, (f"{label} looks like it contains a phone, ID or card number. "
                      "Please remove it - this demo must not collect real personal data.")
    return value, None


def csv_safe(value):
    """Stop spreadsheet programs from running text that starts with = + - @ as a formula."""
    s = "" if value is None else str(value)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


# ------------------------------------------------------------------ headers + pages

@app.after_request
def add_headers(resp):
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["Referrer-Policy"] = "same-origin"
    resp.headers["Content-Security-Policy"] = (
        "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; frame-ancestors 'none'")
    if request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/")
def page_index():
    return send_from_directory(BASE_DIR, "index.html")


@app.route("/styles.css")
def page_css():
    return send_from_directory(BASE_DIR, "styles.css")


@app.route("/app.js")
def page_js():
    return send_from_directory(BASE_DIR, "app.js")


# ------------------------------------------------------------------ public API

@app.route("/api/meta")
def api_meta():
    return jsonify({
        "ok": True,
        "city": "Sunvale (fictional)",
        "demo_label": db.DEMO_LABEL,
        "categories": db.get_categories(),
        "service_areas": db.SERVICE_AREAS,
        "statuses": db.STATUSES,
        "priorities": db.PRIORITIES,
        "officers": db.get_officers(),
        "ai_available": ai_features.groq_configured(),
        "limits": {"description_min": DESC_MIN, "description_max": DESC_MAX,
                   "clarification_max": CLAR_MAX, "image_mb": MAX_IMAGE_BYTES // (1024 * 1024),
                   "image_types": sorted(ALLOWED_IMAGE_TYPES)},
    })


@app.route("/api/stats")
def api_stats():
    return jsonify({"ok": True, "stats": db.stats()})


@app.route("/api/analyze", methods=["POST"])
def api_analyze():
    """Step 2/4 of the citizen flow. Returns suggestions only; nothing is saved."""
    data = json_body()
    if data is None:
        return err("Please send JSON.")
    if too_many("analyze", 20):
        return err("Too many requests. Please wait a minute and try again.", 429)
    description, e = text_field(data, "description", "Description", DESC_MIN, DESC_MAX)
    if e:
        return err(e)
    clarification, e = text_field(data, "clarification", "Extra details", 0, CLAR_MAX, required=False)
    if e:
        return err(e)
    area = data.get("service_area")
    if area not in db.SERVICE_AREAS:
        return err("Please choose a service area from the list.")
    result = ai_features.analyze_complaint(description, area, clarification, db.get_routing())
    return jsonify({"ok": True, **result})


@app.route("/api/upload", methods=["POST"])
def api_upload():
    """Saves ONE optional photo under a random safe name. Not linked to a complaint until confirmed."""
    if too_many("upload", 10):
        return err("Too many uploads. Please wait a minute.", 429)
    f = request.files.get("image")
    if not f or not f.filename:
        return err("No photo was selected.")
    data = f.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        return err(f"The photo is too big. The limit is {MAX_IMAGE_BYTES // (1024 * 1024)} MB.", 413)
    if not data:
        return err("The photo file is empty.")
    # Check the real file signature, not just the name the browser gave us.
    if data.startswith(b"\xff\xd8\xff"):
        ext = "jpg"
    elif data.startswith(b"\x89PNG\r\n\x1a\n"):
        ext = "png"
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        ext = "webp"
    else:
        return err("Only JPG, PNG or WEBP photos are allowed.")
    name = f"{uuid.uuid4().hex}.{ext}"
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    with open(os.path.join(UPLOAD_DIR, name), "wb") as out:
        out.write(data)
    return jsonify({"ok": True, "filename": name})


IMAGE_NAME_RE = re.compile(r"^[0-9a-f]{32}\.(jpg|png|webp)$")


@app.route("/api/complaints", methods=["POST"])
def api_submit():
    """Final step. Only runs after the citizen presses 'Confirm and submit'."""
    data = json_body()
    if data is None:
        return err("Please send JSON.")
    if data.get("confirmed") is not True:
        return err("Please confirm the review before submitting.")
    if too_many("submit", 10):
        return err("Too many submissions. Please wait a minute.", 429)

    name, e = text_field(data, "citizen_name", "Name", 2, 60)
    if e:
        return err(e)
    email = str(data.get("contact_email", "")).strip()
    if not EMAIL_RE.match(email) or len(email) > 150:
        return err("Please enter a valid demo email, for example name@example.com.")
    area = data.get("service_area")
    if area not in db.SERVICE_AREAS:
        return err("Please choose a service area from the list.")
    description, e = text_field(data, "description", "Description", DESC_MIN, DESC_MAX)
    if e:
        return err(e)
    clarification, e = text_field(data, "clarification", "Extra details", 0, CLAR_MAX, required=False)
    if e:
        return err(e)
    summary, e = text_field(data, "summary", "Summary", 5, 300)
    if e:
        return err(e)

    routing = db.get_routing()
    category = data.get("category")
    if category not in routing:
        return err("Please choose a category from the list.")
    priority = data.get("priority")
    if priority not in db.PRIORITIES:
        return err("Please choose a priority from the list.")

    image = data.get("image_filename") or ""
    if image:
        if not isinstance(image, str) or not IMAGE_NAME_RE.match(image) \
                or not os.path.isfile(os.path.join(UPLOAD_DIR, image)):
            return err("The attached photo could not be found. Please upload it again.")

    complaint = db.create_complaint({
        "citizen_name": name, "contact_email": email, "service_area": area,
        "description": description, "clarification": clarification,
        "category": category,
        "department": routing[category]["department"],   # enforced from the routing table
        "priority": priority, "summary": summary, "image_filename": image,
        "ai_assisted": data.get("ai_assisted") is True,
    })
    return jsonify({"ok": True, "complaint": public_view(complaint, db.get_history(complaint["complaint_id"]))}), 201


ID_RE = re.compile(r"^SC-\d{4,8}$")


def public_view(c, history):
    """What a citizen may see: no email, no name."""
    return {
        "complaint_id": c["complaint_id"], "created_at": c["created_at"],
        "service_area": c["service_area"], "category": c["category"],
        "department": c["department"], "priority": c["priority"], "status": c["status"],
        "assigned_officer": c["assigned_officer"], "summary": c["ai_summary"],
        "description": c["description"], "has_photo": bool(c["image_filename"]),
        "history": history, "demo_label": db.DEMO_LABEL,
    }


@app.route("/api/track/<cid>")
def api_track(cid):
    if too_many("track", 60):
        return err("Too many lookups. Please wait a minute.", 429)
    cid = cid.strip().upper()
    if not ID_RE.match(cid):
        return err("A complaint ID looks like SC-1001. Please check and try again.")
    c = db.get_complaint(cid)
    if not c:
        return err(f"No complaint was found with ID {cid}.", 404)
    return jsonify({"ok": True, "complaint": public_view(c, db.get_history(cid))})


@app.route("/api/assistant", methods=["POST"])
def api_assistant():
    data = json_body()
    if data is None:
        return err("Please send JSON.")
    if too_many("assistant", 20):
        return err("Too many questions. Please wait a minute.", 429)
    question, e = text_field(data, "question", "Question", 3, 300)
    if e:
        return err(e)
    return jsonify({"ok": True, **ai_features.answer_question(question, db.get_faq())})


# ------------------------------------------------------------------ demo admin API

@app.route("/api/admin/login", methods=["POST"])
def admin_login():
    data = json_body()
    if data is None:
        return err("Please send JSON.")
    if too_many("login", 10):
        return err("Too many attempts. Please wait a minute.", 429)
    pin = str(data.get("pin", ""))
    if hmac.compare_digest(pin.encode(), admin_pin().encode()):
        session["demo_admin"] = True
        return jsonify({"ok": True})
    return err("That PIN is not correct.", 401)


@app.route("/api/admin/logout", methods=["POST"])
def admin_logout():
    session.pop("demo_admin", None)
    return jsonify({"ok": True})


@app.route("/api/admin/session")
def admin_session():
    return jsonify({"ok": True, "signed_in": bool(session.get("demo_admin"))})


def filters_from_request():
    return {k: request.args.get(k, "") for k in ("status", "category", "department", "priority",
                                                  "service_area", "q")}


@app.route("/api/admin/complaints")
@require_admin
def admin_list():
    rows = db.list_complaints(filters_from_request())
    return jsonify({"ok": True, "count": len(rows), "complaints": rows})


@app.route("/api/admin/complaints/<cid>")
@require_admin
def admin_detail(cid):
    c = db.get_complaint(cid.strip().upper())
    if not c:
        return err("Complaint not found.", 404)
    return jsonify({"ok": True, "complaint": c, "history": db.get_history(c["complaint_id"])})


@app.route("/api/admin/complaints/<cid>", methods=["PATCH"])
@require_admin
def admin_update(cid):
    """Only place where a status can change. AI text is never used here."""
    data = json_body()
    if data is None:
        return err("Please send JSON.")
    c = db.get_complaint(cid.strip().upper())
    if not c:
        return err("Complaint not found.", 404)
    status = data.get("status") or None
    if status is not None and status not in db.STATUSES:
        return err("That status is not allowed.")
    officer = data.get("assigned_officer")
    if officer is not None:
        if not isinstance(officer, str):
            return err("Officer must be text.")
        officer = officer.strip()
        allowed = db.get_officers().get(c["department"], [])
        if officer and officer not in allowed:
            return err("Please choose an officer from this department's demo list.")
    note, e = text_field(data, "note", "Note", 0, 300, required=False)
    if e:
        return err(e)
    if status is None and officer is None and not note:
        return err("Nothing to update. Change the status, the officer, or add a note.")
    updated = db.update_complaint(c["complaint_id"], status, officer, note, "Demo Admin")
    return jsonify({"ok": True, "complaint": updated, "history": db.get_history(c["complaint_id"])})


@app.route("/api/admin/export.csv")
@require_admin
def admin_export():
    rows = db.list_complaints(filters_from_request())
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["data_label", "complaint_id", "created_at_utc", "service_area", "category", "department",
                "priority", "status", "assigned_officer", "description", "summary"])
    for r in rows:
        w.writerow([csv_safe(x) for x in (
            "DEMO DATA", r["complaint_id"], r["created_at"], r["service_area"], r["category"],
            r["department"], r["priority"], r["status"], r["assigned_officer"], r["description"],
            r["ai_summary"])])
    body = "﻿" + buf.getvalue()  # BOM so Excel shows characters correctly
    return Response(body, mimetype="text/csv; charset=utf-8",
                    headers={"Content-Disposition": "attachment; filename=complaints_export_DEMO.csv"})


@app.route("/api/admin/image/<name>")
@require_admin
def admin_image(name):
    if not IMAGE_NAME_RE.match(name):
        return err("Not found.", 404)
    return send_from_directory(UPLOAD_DIR, name)


# ------------------------------------------------------------------ errors

@app.errorhandler(404)
def not_found(_):
    return err("Not found.", 404)


@app.errorhandler(405)
def bad_method(_):
    return err("That action is not allowed here.", 405)


@app.errorhandler(413)
def too_large(_):
    return err("That file is too big.", 413)


@app.errorhandler(Exception)
def crash(exc):
    if isinstance(exc, HTTPException):
        return err(exc.description or "Request problem.", exc.code or 400)
    log.exception("Unexpected error")  # details go to the terminal only
    return err("Something went wrong on our side. Please try again.", 500)


db.init_db()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    print(f"\nSunvale Smart City Portal (DEMO) running at http://127.0.0.1:{port}")
    print("AI:", "Groq key found" if ai_features.groq_configured() else "no Groq key - manual fallback mode")
    app.run(host="127.0.0.1", port=port, debug=False)
