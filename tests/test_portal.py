"""
Automated functional tests. Run from the project folder with:
    python -m unittest discover -s tests -v
They use a temporary database and a pretend Groq, so they never touch your real data or API quota.
"""
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

TMP = tempfile.mkdtemp()
os.environ["SMARTCITY_DB"] = os.path.join(TMP, "test.db")
os.environ["GROQ_API_KEY"] = ""          # start with "Groq unavailable"
os.environ["DEMO_ADMIN_PIN"] = "testpin"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ai_features  # noqa: E402
import database as db  # noqa: E402
import server  # noqa: E402

server.UPLOAD_DIR = os.path.join(TMP, "uploads")
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64

GOOD_AI = {"category": "Road Damage", "priority": "High", "summary": "A pothole is reported near a bus stop.",
           "clarification_questions": ["How big is the pothole?"], "department": "Hacked Dept"}


def valid_payload(**over):
    p = {"citizen_name": "Demo Tester", "contact_email": "tester@example.com", "service_area": "Riverside",
         "description": "There is a large pothole near the bus stop on the main lane.",
         "clarification": "", "category": "Road Damage", "priority": "Medium",
         "summary": "Pothole near the bus stop.", "confirmed": True}
    p.update(over)
    return p


class PortalTests(unittest.TestCase):
    def setUp(self):
        db.reset_db()
        server._hits.clear()
        os.environ["GROQ_API_KEY"] = ""
        self.c = server.app.test_client()

    def login(self):
        r = self.c.post("/api/admin/login", json={"pin": "testpin"})
        self.assertEqual(r.status_code, 200)

    # 1
    def test_01_seed_loads_30_and_does_not_duplicate(self):
        self.assertEqual(db.stats()["total"], 30)
        db.init_db(); db.init_db()   # simulates restarting the app
        self.assertEqual(db.stats()["total"], 30)
        with db.get_db() as conn:
            hist = conn.execute("SELECT COUNT(*) FROM status_history").fetchone()[0]
        self.assertEqual(hist, 93)

    # 2
    def test_02_ai_suggestion_validated_and_department_from_routing(self):
        os.environ["GROQ_API_KEY"] = "fake"
        with mock.patch.object(ai_features, "_call_groq", return_value=dict(GOOD_AI)):
            r = self.c.post("/api/analyze", json={"description": "Big pothole near the bus stop.", "service_area": "Riverside"})
        j = r.get_json()
        self.assertEqual(j["source"], "groq")
        self.assertEqual(j["suggestion"]["department"], "Public Works Department")  # not "Hacked Dept"
        self.assertEqual(j["suggestion"]["questions"], ["How big is the pothole?"])

    # 3
    def test_03_malformed_ai_output_uses_fallback(self):
        os.environ["GROQ_API_KEY"] = "fake"
        bad_outputs = [{"category": "Moon Base", "priority": "High", "summary": "x" * 20},
                       {"category": "Road Damage"},          # missing summary
                       {"nonsense": True}]
        for bad in bad_outputs:
            with mock.patch.object(ai_features, "_call_groq", return_value=bad):
                j = self.c.post("/api/analyze", json={"description": "A pothole on the road is damaged.",
                                                      "service_area": "Hillcrest"}).get_json()
            self.assertEqual(j["source"], "fallback")
            self.assertIn(j["suggestion"]["category"], [c["category"] for c in db.get_categories()])

    # 4
    def test_04_groq_unavailable_citizen_can_finish_manually(self):
        j = self.c.post("/api/analyze", json={"description": "Garbage bins are overflowing badly.",
                                              "service_area": "Old Market"}).get_json()
        self.assertEqual(j["source"], "fallback")
        self.assertIn("NOT AI", j["message"])
        r = self.c.post("/api/complaints", json=valid_payload(category="Garbage Problem",
                                                               description="Garbage bins are overflowing badly."))
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.get_json()["complaint"]["department"], "Sanitation Department")

    # 5
    def test_05_submit_needs_confirmation_and_creates_unique_ids(self):
        r = self.c.post("/api/complaints", json=valid_payload(confirmed=False))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(db.stats()["total"], 30)       # nothing saved yet
        a = self.c.post("/api/complaints", json=valid_payload()).get_json()["complaint"]
        b = self.c.post("/api/complaints", json=valid_payload()).get_json()["complaint"]
        self.assertNotEqual(a["complaint_id"], b["complaint_id"])
        self.assertEqual(a["complaint_id"], "SC-1031")
        self.assertTrue(a["created_at"])
        self.assertEqual(len(a["history"]), 1)
        self.assertEqual(a["history"][0]["status"], "Submitted")
        self.assertEqual(db.stats()["total"], 32)

    # 6
    def test_06_submit_validation_and_routing_enforced(self):
        for bad in (valid_payload(category="Moon Base"), valid_payload(priority="Super"),
                    valid_payload(service_area="Nowhere"), valid_payload(contact_email="not-an-email"),
                    valid_payload(description="short"), valid_payload(summary=""),
                    valid_payload(description="Call me on 98765 43210 about the pothole")):
            self.assertEqual(self.c.post("/api/complaints", json=bad).status_code, 400)
        r = self.c.post("/api/complaints", json=valid_payload(department="Hacked Dept"))
        self.assertEqual(r.get_json()["complaint"]["department"], "Public Works Department")

    # 7
    def test_07_tracking(self):
        j = self.c.get("/api/track/sc-1001").get_json()
        self.assertEqual(j["complaint"]["complaint_id"], "SC-1001")
        self.assertGreaterEqual(len(j["complaint"]["history"]), 1)
        self.assertNotIn("contact_email", j["complaint"])
        self.assertEqual(self.c.get("/api/track/SC-9999").status_code, 404)
        self.assertEqual(self.c.get("/api/track/hello").status_code, 400)

    # 8
    def test_08_admin_needs_pin_and_updates_history(self):
        self.assertEqual(self.c.get("/api/admin/complaints").status_code, 401)
        self.assertEqual(self.c.post("/api/admin/login", json={"pin": "wrong"}).status_code, 401)
        self.assertEqual(self.c.patch("/api/admin/complaints/SC-1003", json={"status": "Resolved"}).status_code, 401)
        self.login()
        before = len(db.get_history("SC-1003"))
        officer = db.get_officers()["Public Works Department"][0]
        r = self.c.patch("/api/admin/complaints/SC-1003",
                         json={"status": "Assigned", "assigned_officer": officer, "note": "Demo check"})
        self.assertEqual(r.status_code, 200)
        c = r.get_json()["complaint"]
        self.assertEqual((c["status"], c["assigned_officer"]), ("Assigned", officer))
        hist = r.get_json()["history"]
        self.assertEqual(len(hist), before + 1)
        self.assertIn("Status changed from Submitted to Assigned", hist[-1]["note"])
        self.assertEqual(hist[-1]["updated_by"], "Demo Admin")
        # invalid status / officer from another department are rejected
        self.assertEqual(self.c.patch("/api/admin/complaints/SC-1003", json={"status": "Teleported"}).status_code, 400)
        other = db.get_officers()["Sanitation Department"][0]
        self.assertEqual(self.c.patch("/api/admin/complaints/SC-1003", json={"assigned_officer": other}).status_code, 400)

    # 9
    def test_09_filters_and_csv_export(self):
        self.login()
        j = self.c.get("/api/admin/complaints?status=Resolved&category=Water Leakage").get_json()
        self.assertTrue(all(r["status"] == "Resolved" and r["category"] == "Water Leakage" for r in j["complaints"]))
        n = j["count"]
        self.assertGreater(n, 0)
        r = self.c.get("/api/admin/export.csv?status=Resolved&category=Water Leakage")
        text = r.get_data(as_text=True)
        self.assertEqual(len(text.strip().splitlines()), n + 1)
        self.assertIn("DEMO DATA", text)
        # spreadsheet formulas are neutralised
        self.c.post("/api/complaints", json=valid_payload(summary="=HYPERLINK(\"http://x\")"))
        text = self.c.get("/api/admin/export.csv?q=pothole").get_data(as_text=True)
        self.assertIn("'=HYPERLINK", text)

    # 10
    def test_10_upload_rules(self):
        def up(data, name):
            return self.c.post("/api/upload", data={"image": (io.BytesIO(data), name)},
                               content_type="multipart/form-data")
        ok = up(PNG, "photo.png")
        self.assertEqual(ok.status_code, 200)
        name = ok.get_json()["filename"]
        self.assertRegex(name, r"^[0-9a-f]{32}\.png$")
        self.assertEqual(up(b"MZ not an image", "evil.png").status_code, 400)        # fake extension
        self.assertEqual(up(b"<?php ?>", "shell.php").status_code, 400)
        self.assertEqual(up(PNG + b"0" * (3 * 1024 * 1024), "big.png").status_code, 413)
        r = self.c.post("/api/complaints", json=valid_payload(image_filename=name))
        self.assertEqual(r.status_code, 201)
        bad = self.c.post("/api/complaints", json=valid_payload(image_filename="../../etc/passwd"))
        self.assertEqual(bad.status_code, 400)

    # 11
    def test_11_assistant_only_uses_approved_faq(self):
        ok = self.c.post("/api/assistant", json={"question": "How do I track my complaint status?"}).get_json()
        self.assertTrue(ok["available"])
        faq_answers = {f["answer"] for f in db.get_faq()}
        self.assertIn(ok["answer"], faq_answers)
        no = self.c.post("/api/assistant", json={"question": "Who won the cricket match yesterday?"}).get_json()
        self.assertFalse(no["available"])
        self.assertIn("do not have approved information", no["answer"])
        # a pretend AI that invents an FAQ id or says "not answerable" is not trusted
        os.environ["GROQ_API_KEY"] = "fake"
        with mock.patch.object(ai_features, "_call_groq", return_value={"answerable": True, "faq_id": "FAQ-99"}):
            r = self.c.post("/api/assistant", json={"question": "How do I track my complaint?"}).get_json()
        self.assertFalse(r["available"])
        with mock.patch.object(ai_features, "_call_groq", return_value={"answerable": True, "faq_id": "FAQ-02"}):
            r = self.c.post("/api/assistant", json={"question": "How do I track my complaint?"}).get_json()
        self.assertEqual(r["sources"], ["FAQ-02"])

    # 12
    def test_12_api_key_never_exposed_and_headers(self):
        os.environ["GROQ_API_KEY"] = "gsk_SECRET_VALUE_123"
        for path in ("/api/meta", "/", "/app.js", "/api/stats"):
            body = self.c.get(path).get_data(as_text=True)
            self.assertNotIn("gsk_SECRET_VALUE_123", body)
        self.assertTrue(self.c.get("/api/meta").get_json()["ai_available"])
        self.assertIn("default-src 'self'", self.c.get("/").headers["Content-Security-Policy"])
        # a failing Groq call must not leak the key in the message
        with mock.patch("ai_features.requests.post", side_effect=ai_features.requests.Timeout()):
            j = self.c.post("/api/analyze", json={"description": "A pothole in the road.", "service_area": "Lakeview"}).get_json()
        self.assertNotIn("gsk_SECRET_VALUE_123", str(j))
        self.assertEqual(j["source"], "fallback")

    # 13
    def test_13_emergency_words_trigger_warning(self):
        j = self.c.post("/api/analyze", json={"description": "I can smell gas near the broken pipe!",
                                              "service_area": "Riverside"}).get_json()
        self.assertTrue(j["emergency_warning"])


if __name__ == "__main__":
    unittest.main()
