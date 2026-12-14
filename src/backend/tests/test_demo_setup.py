"""The local demo link: one designated account, one synthetic 71% record, the other nine unlinked, history kept, idempotent, nothing hard-coded in production code."""

import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import database
import main
from alerts import demo_config, demo_setup, repository
from auth_helpers import make_account, open_session

EMAIL = "jaswanthbhaskar@klh.edu.in"
BACKEND = Path(__file__).resolve().parent.parent


class Caller:
    def __init__(self, client, user):
        self.client, self.user = client, user
        self.cookies, self.headers = open_session(user)

    def call(self, method, url, **kw):
        self.client.cookies.clear()
        return self.client.request(method, url, cookies=self.cookies, headers=self.headers, **kw)


@pytest.fixture
def client():
    with TestClient(main.app, raise_server_exceptions=False) as c:
        yield c


def links():
    return {s["student_id"]: s["linked_email"] for s in repository.list_students() if s["linked"]}


def test_config_names_the_designated_account_and_the_71_percent_record():
    assert demo_config.DEMO_STUDENT_EMAIL == EMAIL
    record = repository.get_student(demo_config.DEMO_STUDENT_RECORD)
    assert record["attendance_pct"] == 71 and record["attendance_pct"] < repository.get_threshold() and record["is_synthetic"]
    assert [s["student_id"] for s in repository.list_students() if s["attendance_pct"] == 71] == [demo_config.DEMO_STUDENT_RECORD]


def test_the_email_is_not_hard_coded_in_authentication_or_alert_logic():
    for path in [*(BACKEND / "auth").glob("*.py"), BACKEND / "routers" / "alerts.py", BACKEND / "alerts" / "repository.py", BACKEND / "alerts" / "demo_data.py", BACKEND / "main.py", BACKEND / "database.py"]:
        assert "jaswanthbhaskar" not in path.read_text(), path


def test_links_exactly_one_record_and_leaves_the_other_nine_untouched():
    make_account("student", email=EMAIL)
    before = {s["student_id"]: {k: v for k, v in s.items() if k not in ("linked", "linked_email")} for s in repository.list_students()}
    r = demo_setup.apply_demo_link(EMAIL, "KLH-DEMO-008")
    assert r["ok"] and r["attendance"]["below_threshold"] is True
    assert links() == {"KLH-DEMO-008": EMAIL}
    after = {s["student_id"]: {k: v for k, v in s.items() if k not in ("linked", "linked_email")} for s in repository.list_students()}
    assert after == before                                                              # no record changed except the link


def test_it_is_idempotent_and_dry_run_writes_nothing():
    make_account("student", email=EMAIL)
    assert demo_setup.apply_demo_link(EMAIL, "KLH-DEMO-008", dry_run=True)["actions"] == [f"link KLH-DEMO-008 to {EMAIL}"]
    assert links() == {}
    demo_setup.apply_demo_link(EMAIL, "KLH-DEMO-008")
    again = demo_setup.apply_demo_link(EMAIL, "KLH-DEMO-008")
    assert again["actions"] == [f"KLH-DEMO-008 is already linked to {EMAIL}"] and links() == {"KLH-DEMO-008": EMAIL}


def test_a_previous_link_to_meera_or_to_another_record_is_replaced_without_losing_history(client):
    old, me = make_account("student"), make_account("student", email=EMAIL)
    admin = Caller(client, make_account("admin", full_name="Dr. Admin"))
    repository.link_student("KLH-DEMO-008", old.email)                                   # the record was linked to a different account before
    repository.link_student("KLH-DEMO-002", me.email)                                    # and the designated account sat on another record
    admin.call("POST", "/admin/alerts/notifications", json={"student_ids": ["KLH-DEMO-008"], "category": "general", "priority": "low", "title": "Old notice", "message": "Sent to the record earlier."})
    r = demo_setup.apply_demo_link(EMAIL, "KLH-DEMO-008", mark_existing_read=True)
    assert links() == {"KLH-DEMO-008": EMAIL}
    assert any("unlink" in a and "KLH-DEMO-002" in a for a in r["actions"]) and any("replace the previous link" in a for a in r["actions"])
    assert r["notifications"] == {"total": 1, "unread": 1, "attendance": 0, "kept": True}
    mine = Caller(client, me)
    data = mine.call("GET", "/notifications").json()
    assert data["total"] == 1 and data["unread"] == 0 and data["notifications"][0]["title"] == "Old notice"      # kept, but read: a clean badge
    assert Caller(client, old).call("GET", "/notifications").json()["total"] == 0                                  # the former account receives nothing now
    assert len(admin.call("GET", "/admin/alerts/notifications").json()["notifications"]) == 1                      # nothing deleted


def test_other_links_are_kept_only_when_asked():
    make_account("student", email=EMAIL)
    other = make_account("student")
    repository.link_student("KLH-DEMO-003", other.email)
    demo_setup.apply_demo_link(EMAIL, "KLH-DEMO-008", unlink_others=False)
    assert links() == {"KLH-DEMO-003": other.email, "KLH-DEMO-008": EMAIL}
    demo_setup.apply_demo_link(EMAIL, "KLH-DEMO-008")
    assert links() == {"KLH-DEMO-008": EMAIL}


@pytest.mark.parametrize("make,expected", [(None, "No account"), (("researcher", "approved"), "APPROVED STUDENT"), (("student", "pending"), "APPROVED STUDENT")])
def test_it_refuses_an_unsuitable_account_and_changes_nothing(make, expected):
    if make:
        make_account(make[0], status=make[1], email=EMAIL)
    r = demo_setup.apply_demo_link(EMAIL, "KLH-DEMO-008")
    assert r["ok"] is False and expected in r["error"] and links() == {}


def test_it_refuses_a_record_that_does_not_exist():
    make_account("student", email=EMAIL)
    assert demo_setup.apply_demo_link(EMAIL, "KLH-DEMO-999")["ok"] is False


def test_only_the_linked_account_receives_the_attendance_notification(client):
    me, other = make_account("student", email=EMAIL), make_account("student")
    repository.link_student("KLH-DEMO-001", other.email)                                 # the 62% record, linked to someone else for the demo
    demo_setup.apply_demo_link(EMAIL, "KLH-DEMO-008", mark_existing_read=True)
    admin = Caller(client, make_account("admin", full_name="Dr. Admin"))
    sug = admin.call("GET", "/admin/alerts/suggestions").json()["suggestions"]
    pick = next(s for s in sug if s["student_id"] == "KLH-DEMO-008")
    assert "71%" in pick["title"]
    assert admin.call("POST", "/admin/alerts/suggestions/approve", json={"suggestion_ids": [pick["suggestion_id"]]}).status_code == 200
    got = Caller(client, me).call("GET", "/notifications").json()
    assert got["total"] == 1 and got["notifications"][0]["category"] == "attendance" and "71%" in got["notifications"][0]["title"]
    assert Caller(client, other).call("GET", "/notifications").json()["total"] == 0
    assert admin.call("GET", "/admin/alerts/suggestions").json()["suggestions"][0]["student_id"] == "KLH-DEMO-001"       # no duplicate for 008


def test_the_command_line_tool_reports_and_writes(tmp_path):
    make_account("student", email=EMAIL)
    import os
    out = subprocess.run([sys.executable, "tools/link_demo_student.py", "--dry-run"], cwd=BACKEND, capture_output=True, text=True, env={**os.environ, "KNOWLEDGE_DB_PATH": str(database.get_db_path())})
    assert out.returncode == 0 and "DRY RUN" in out.stdout and "attendance 71" in out.stdout and "below" in out.stdout
    assert links() == {}
    done = subprocess.run([sys.executable, "tools/link_demo_student.py"], cwd=BACKEND, capture_output=True, text=True, env={**os.environ, "KNOWLEDGE_DB_PATH": str(database.get_db_path())})
    assert done.returncode == 0 and links() == {"KLH-DEMO-008": EMAIL}
    missing = subprocess.run([sys.executable, "tools/link_demo_student.py", "--email", "nobody@klh.edu.in"], cwd=BACKEND, capture_output=True, text=True, env={**os.environ, "KNOWLEDGE_DB_PATH": str(database.get_db_path())})
    assert missing.returncode == 1 and "ERROR" in missing.stdout


# ------------------------------------------------------------------ the rename of KLH-DEMO-008 (Meera Joshi -> Jaswanth Bhaskar)

def _old_database_with_meera():
    """The state of an existing local database: seeded with the old name, linked, one old notification, one pending suggestion written with the old name."""
    repository.list_students()
    with database.get_connection() as c:
        c.execute("UPDATE students SET full_name = 'Meera Joshi' WHERE student_id = 'KLH-DEMO-008'")


def test_a_new_database_ships_the_new_name():
    s = repository.get_student("KLH-DEMO-008")
    assert s["full_name"] == "Jaswanth Bhaskar" and s["attendance_pct"] == 71 and s["email"] == "klh-demo-008@demo.klh.example"
    assert not any("Meera" in x["full_name"] for x in repository.list_students())


def test_an_existing_database_is_renamed_in_place_keeping_everything_else(client):
    me = make_account("student", email=EMAIL)
    _old_database_with_meera()
    repository.link_student("KLH-DEMO-008", EMAIL)
    admin = Caller(client, make_account("admin", full_name="Dr. Admin"))
    admin.call("POST", "/admin/alerts/notifications", json={"student_ids": ["KLH-DEMO-008"], "category": "general", "priority": "low", "title": "Earlier notice", "message": "Written while the record was still named Meera."})
    mine = Caller(client, me)
    mine.call("POST", f"/notifications/{mine.call('GET', '/notifications').json()['notifications'][0]['notification_id']}/read")
    admin.call("POST", "/admin/alerts/notifications", json={"student_ids": ["KLH-DEMO-008"], "category": "general", "priority": "low", "title": "Second notice", "message": "Still unread."})
    before_students = {s["student_id"]: s for s in repository.list_students()}
    before_notes = mine.call("GET", "/notifications").json()
    before_total = len(admin.call("GET", "/admin/alerts/notifications").json()["notifications"])

    rows = admin.call("GET", "/admin/students").json()["students"]                       # the ordinary request applies the rename
    assert len(rows) == 10
    row = next(s for s in rows if s["student_id"] == "KLH-DEMO-008")
    assert row["full_name"] == "Jaswanth Bhaskar" and row["linked"] and row["linked_email"] == EMAIL and row["attendance_pct"] == 71
    assert {k: v for k, v in row.items() if k != "full_name"} == {k: v for k, v in before_students["KLH-DEMO-008"].items() if k != "full_name"}      # every other field identical
    for sid, s in before_students.items():
        if sid != "KLH-DEMO-008":
            assert {k: v for k, v in rows and next(r for r in rows if r["student_id"] == sid).items()} == s          # the other nine are untouched
    after_notes = mine.call("GET", "/notifications").json()
    assert after_notes["notifications"] == before_notes["notifications"] and after_notes["unread"] == 1 == before_notes["unread"]      # same ids, text, read state and timestamps
    assert len(admin.call("GET", "/admin/alerts/notifications").json()["notifications"]) == before_total                              # no duplicates
    again = admin.call("GET", "/admin/students").json()["students"]
    assert again == rows                                                                                                           # idempotent


def test_a_name_an_administrator_chose_is_never_overwritten():
    repository.list_students()
    with database.get_connection() as c:
        c.execute("UPDATE students SET full_name = 'Custom Name' WHERE student_id = 'KLH-DEMO-008'")
    assert repository.get_student("KLH-DEMO-008")["full_name"] == "Custom Name"


def test_an_unsent_attendance_suggestion_written_with_the_old_name_now_uses_the_new_one_and_sent_ones_are_kept(client):
    me = make_account("student", email=EMAIL)
    admin = Caller(client, make_account("admin", full_name="Dr. Admin"))
    _old_database_with_meera()
    with database.get_connection() as c:
        c.execute("INSERT INTO alert_suggestions (suggestion_id, suggestion_key, student_id, category, priority, title, message, attendance_pct, threshold_pct, created_at) "
                  "VALUES ('11111111-1111-4111-8111-111111111111', 'attendance:KLH-DEMO-008:71:75', 'KLH-DEMO-008', 'attendance', 'medium', 'Low attendance: 71%', 'Hello Meera, your attendance is 71%.', 71, 75, 't')")
    repository.link_student("KLH-DEMO-008", EMAIL)
    sug = [s for s in admin.call("GET", "/admin/alerts/suggestions").json()["suggestions"] if s["student_id"] == "KLH-DEMO-008"]
    assert len(sug) == 1 and sug[0]["suggestion_id"] == "11111111-1111-4111-8111-111111111111"            # the same suggestion, not a duplicate
    assert sug[0]["student_name"] == "Jaswanth Bhaskar" and sug[0]["message"].startswith("Hello Jaswanth,") and "Meera" not in sug[0]["message"]
    assert admin.call("POST", "/admin/alerts/suggestions/approve", json={"suggestion_ids": [sug[0]["suggestion_id"]]}).status_code == 200
    got = Caller(client, me).call("GET", "/notifications").json()["notifications"]
    assert len(got) == 1 and got[0]["message"].startswith("Hello Jaswanth,") and "71%" in got[0]["title"]
    sent = admin.call("GET", "/admin/alerts/notifications").json()["notifications"]
    assert sent[0]["student_name"] == "Jaswanth Bhaskar"
    # a notification that was already sent keeps its stored text exactly, even if it names the old name
    with database.get_connection() as c:
        c.execute("UPDATE notifications SET message = 'Hello Meera, history.' WHERE notification_id = ?", (got[0]["notification_id"],))
    assert Caller(client, me).call("GET", "/notifications").json()["notifications"][0]["message"] == "Hello Meera, history."
    assert admin.call("GET", "/admin/alerts/suggestions").json()["suggestions"] == [s for s in admin.call("GET", "/admin/alerts/suggestions").json()["suggestions"] if s["student_id"] != "KLH-DEMO-008"]
