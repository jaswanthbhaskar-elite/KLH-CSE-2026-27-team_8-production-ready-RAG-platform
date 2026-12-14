"""Student Academic Alerts & Notifications: storage, ownership, authorization, validation, approval flow, and the synthetic demo data."""

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

import database
import main
from alerts import repository
from alerts.demo_data import DEMO_STUDENTS
from auth_helpers import make_account, open_session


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


@pytest.fixture
def admin(client):
    return Caller(client, make_account("admin", full_name="Dr. Admin"))


def student_account(client, email=None):
    return Caller(client, make_account("student", email=email, full_name="Demo Learner"))


def body(**kw):
    return {"student_ids": ["KLH-DEMO-001"], "category": "general", "priority": "medium", "title": "Campus notice", "message": "The library closes early on Friday.", **kw}


def link(admin, student_id, user):
    r = admin.call("PUT", f"/admin/students/{student_id}/link", json={"email": user.user.email})
    assert r.status_code == 200, r.text
    return r


# ------------------------------------------------------------------ the synthetic demo data

def test_ten_synthetic_students_with_varied_scenarios(admin):
    r = admin.call("GET", "/admin/students")
    assert r.status_code == 200
    data = r.json()
    rows = data["students"]
    assert len(rows) == 10 and "synthetic demo data" in data["demo_notice"].lower()
    assert all(s["is_synthetic"] and s["email"].endswith("@demo.klh.example") and s["student_id"].startswith("KLH-DEMO-") for s in rows)
    flags = {s["student_id"]: {f["category"] for f in s["flags"]} for s in rows}
    assert "attendance" in flags["KLH-DEMO-001"] and "assignments" in flags["KLH-DEMO-002"] and "examinations" in flags["KLH-DEMO-003"]
    assert "academic_performance" in flags["KLH-DEMO-004"] and "timetable" in flags["KLH-DEMO-005"] and "academic_performance" in flags["KLH-DEMO-006"]
    assert any("Credit warning" in f["label"] for f in next(s for s in rows if s["student_id"] == "KLH-DEMO-007")["flags"])
    assert len(flags["KLH-DEMO-008"]) >= 3 and flags["KLH-DEMO-009"] == set() and flags["KLH-DEMO-010"] == set()
    assert len(DEMO_STUDENTS) == 10


def test_seeding_never_overwrites_an_existing_record(client, admin):
    admin.call("GET", "/admin/students")
    with database.get_connection() as c:
        c.execute("UPDATE students SET full_name = 'Edited Name' WHERE student_id = 'KLH-DEMO-001'")
    rows = admin.call("GET", "/admin/students").json()["students"]
    assert [s["full_name"] for s in rows if s["student_id"] == "KLH-DEMO-001"] == ["Edited Name"] and len(rows) == 10


# ------------------------------------------------------------------ authorization

ADMIN_ENDPOINTS = [("GET", "/admin/students", None), ("GET", "/admin/alerts/settings", None), ("PUT", "/admin/alerts/settings", {"attendance_threshold": 70}),
                   ("GET", "/admin/alerts/suggestions", None), ("POST", "/admin/alerts/notifications", body()), ("GET", "/admin/alerts/notifications", None),
                   ("POST", "/admin/alerts/suggestions/approve", {"suggestion_ids": [str(uuid4())]}), ("PUT", "/admin/students/KLH-DEMO-001/link", {"email": None})]


@pytest.mark.parametrize("method,url,payload", ADMIN_ENDPOINTS)
def test_admin_endpoints_refuse_students_researchers_and_anonymous(client, method, url, payload):
    assert client.request(method, url, json=payload).status_code == 401
    for role in ("student", "researcher"):
        who = Caller(client, make_account(role))
        assert who.call(method, url, json=payload).status_code == 403


@pytest.mark.parametrize("method,url", [("GET", "/notifications"), ("GET", "/notifications/unread-count"), ("POST", "/notifications/read-all"), ("POST", f"/notifications/{uuid4()}/read")])
def test_student_endpoints_refuse_anonymous_admins_and_researchers(client, admin, method, url):
    assert client.request(method, url).status_code == 401
    assert admin.call(method, url).status_code == 403
    assert Caller(client, make_account("researcher")).call(method, url).status_code == 403


def test_mutations_need_the_csrf_header(client, admin):
    client.cookies.clear()
    r = client.post("/admin/alerts/notifications", json=body(), cookies=admin.cookies)
    assert r.status_code == 403


# ------------------------------------------------------------------ creating and receiving notifications

def test_admin_creates_a_notification_and_only_the_linked_student_sees_it(client, admin):
    alice, bob = student_account(client), student_account(client)
    link(admin, "KLH-DEMO-001", alice)
    link(admin, "KLH-DEMO-002", bob)
    r = admin.call("POST", "/admin/alerts/notifications", json=body(category="attendance", priority="high", title="Attendance warning"))
    assert r.status_code == 201 and r.json()["created"] == 1
    mine = alice.call("GET", "/notifications").json()
    assert mine["total"] == 1 and mine["unread"] == 1 and mine["linked"] is True
    n = mine["notifications"][0]
    assert (n["category"], n["priority"], n["title"], n["sender_name"], n["read"]) == ("attendance", "high", "Attendance warning", "Dr. Admin", False) and n["created_at"]
    assert bob.call("GET", "/notifications").json()["total"] == 0
    assert alice.call("GET", "/notifications/unread-count").json()["unread"] == 1 and bob.call("GET", "/notifications/unread-count").json()["unread"] == 0


def test_one_notification_for_several_students_makes_one_row_each(client, admin):
    r = admin.call("POST", "/admin/alerts/notifications", json=body(student_ids=["KLH-DEMO-001", "KLH-DEMO-002", "KLH-DEMO-001"]))
    assert r.json()["created"] == 2                                           # duplicates collapse
    sent = admin.call("GET", "/admin/alerts/notifications").json()["notifications"]
    assert {n["student_id"] for n in sent} == {"KLH-DEMO-001", "KLH-DEMO-002"}


def test_an_unknown_recipient_sends_nothing(client, admin):
    r = admin.call("POST", "/admin/alerts/notifications", json=body(student_ids=["KLH-DEMO-001", "KLH-DEMO-999"]))
    assert r.status_code == 404
    assert admin.call("GET", "/admin/alerts/notifications").json()["notifications"] == []


@pytest.mark.parametrize("patch", [{"category": "spam"}, {"priority": "urgent"}, {"title": " "}, {"title": "x" * 121}, {"message": "hi"}, {"message": "x" * 1001},
                                   {"student_ids": []}, {"student_ids": ["bad id!"]}, {"student_ids": [f"S{i:03d}" for i in range(51)]}, {"category": None}])
def test_invalid_input_is_rejected(client, admin, patch):
    assert admin.call("POST", "/admin/alerts/notifications", json=body(**patch)).status_code == 422


def test_a_client_cannot_choose_the_sender_or_an_account_recipient(client, admin):
    r = admin.call("POST", "/admin/alerts/notifications", json=body(sender_name="The Vice Chancellor", user_id="x", recipient_user_id="y"))
    assert r.status_code == 201
    assert admin.call("GET", "/admin/alerts/notifications").json()["notifications"][0]["sender_name"] == "Dr. Admin"


# ------------------------------------------------------------------ student ownership and read state

def test_students_can_only_read_and_mark_their_own_notifications(client, admin):
    alice, bob = student_account(client), student_account(client)
    link(admin, "KLH-DEMO-001", alice)
    link(admin, "KLH-DEMO-002", bob)
    admin.call("POST", "/admin/alerts/notifications", json=body(student_ids=["KLH-DEMO-001"]))
    nid = alice.call("GET", "/notifications").json()["notifications"][0]["notification_id"]
    assert bob.call("POST", f"/notifications/{nid}/read").status_code == 404          # someone else's is "not found"
    assert alice.call("GET", "/notifications?status=unread").json()["total"] == 1
    assert alice.call("POST", f"/notifications/{nid}/read").json()["notification"]["read"] is True
    assert alice.call("POST", f"/notifications/{nid}/read").status_code == 200       # idempotent
    assert alice.call("GET", "/notifications/unread-count").json()["unread"] == 0


def test_status_filters_and_mark_all_read(client, admin):
    alice = student_account(client)
    link(admin, "KLH-DEMO-001", alice)
    for i in range(3):
        admin.call("POST", "/admin/alerts/notifications", json=body(title=f"Notice {i}"))
    first = alice.call("GET", "/notifications").json()["notifications"][0]["notification_id"]
    alice.call("POST", f"/notifications/{first}/read")
    assert alice.call("GET", "/notifications?status=unread").json()["matching"] == 2
    assert alice.call("GET", "/notifications?status=read").json()["matching"] == 1
    assert alice.call("GET", "/notifications?status=all").json()["matching"] == 3
    assert alice.call("POST", "/notifications/read-all").json()["updated"] == 2
    assert alice.call("GET", "/notifications?status=unread").json()["notifications"] == []
    assert alice.call("GET", "/notifications?status=bogus").status_code == 422
    assert alice.call("GET", "/notifications?limit=1000").status_code == 422


def test_mark_all_read_never_touches_another_students_rows(client, admin):
    alice, bob = student_account(client), student_account(client)
    link(admin, "KLH-DEMO-001", alice)
    link(admin, "KLH-DEMO-002", bob)
    admin.call("POST", "/admin/alerts/notifications", json=body(student_ids=["KLH-DEMO-001", "KLH-DEMO-002"]))
    alice.call("POST", "/notifications/read-all")
    assert bob.call("GET", "/notifications/unread-count").json()["unread"] == 1


def test_an_unlinked_student_account_has_no_notifications(client, admin):
    admin.call("POST", "/admin/alerts/notifications", json=body())
    lone = student_account(client)
    data = lone.call("GET", "/notifications").json()
    assert data["linked"] is False and data["total"] == 0 and data["notifications"] == []


def test_the_newest_notification_comes_first(client, admin):
    alice = student_account(client)
    link(admin, "KLH-DEMO-001", alice)
    for t in ("First one", "Second one"):
        admin.call("POST", "/admin/alerts/notifications", json=body(title=t))
    assert alice.call("GET", "/notifications").json()["notifications"][0]["title"] == "Second one"


# ------------------------------------------------------------------ linking

def test_linking_rules(client, admin):
    a, b = student_account(client), student_account(client)
    link(admin, "KLH-DEMO-001", a)
    assert admin.call("PUT", "/admin/students/KLH-DEMO-002/link", json={"email": a.user.email}).status_code == 409        # one record per account
    assert admin.call("PUT", "/admin/students/KLH-DEMO-002/link", json={"email": "nobody@nowhere.example"}).status_code == 404
    assert admin.call("PUT", "/admin/students/KLH-DEMO-002/link", json={"email": admin.user.email}).status_code == 422      # not a student account
    assert admin.call("PUT", "/admin/students/KLH-DEMO-999/link", json={"email": b.user.email}).status_code == 404
    assert admin.call("PUT", "/admin/students/KLH-DEMO-002/link", json={"email": "not-an-email"}).status_code == 422
    pending = make_account("student", status="pending")
    assert admin.call("PUT", "/admin/students/KLH-DEMO-002/link", json={"email": pending.email}).status_code == 422
    assert admin.call("PUT", "/admin/students/KLH-DEMO-001/link", json={"email": None}).json()["student"]["linked"] is False
    assert a.call("GET", "/notifications").json()["linked"] is False


# ------------------------------------------------------------------ attendance suggestions need approval

def test_attendance_suggestions_are_proposed_but_not_sent_until_approved(client, admin):
    r = admin.call("GET", "/admin/alerts/suggestions").json()
    ids = {s["student_id"] for s in r["suggestions"]}
    assert r["attendance_threshold"] == 75.0 and ids == {"KLH-DEMO-001", "KLH-DEMO-008"}          # 62% and 71%
    assert admin.call("GET", "/admin/alerts/notifications").json()["notifications"] == []           # nothing sent by suggesting
    alice = student_account(client)
    link(admin, "KLH-DEMO-001", alice)
    assert alice.call("GET", "/notifications").json()["total"] == 0
    sid = next(s["suggestion_id"] for s in r["suggestions"] if s["student_id"] == "KLH-DEMO-001")
    ok = admin.call("POST", "/admin/alerts/suggestions/approve", json={"suggestion_ids": [sid]})
    assert ok.status_code == 200 and len(ok.json()["sent"]) == 1
    n = alice.call("GET", "/notifications").json()["notifications"][0]
    assert n["category"] == "attendance" and n["source"] == "attendance_suggestion" and "62%" in n["title"] and "75%" in n["message"] and n["sender_name"] == "Dr. Admin"
    assert {s["student_id"] for s in admin.call("GET", "/admin/alerts/suggestions").json()["suggestions"]} == {"KLH-DEMO-008"}
    assert admin.call("POST", "/admin/alerts/suggestions/approve", json={"suggestion_ids": [sid]}).status_code == 409        # cannot be sent twice


def test_dismissing_a_suggestion_sends_nothing_and_it_does_not_come_back(client, admin):
    sid = admin.call("GET", "/admin/alerts/suggestions").json()["suggestions"][0]["suggestion_id"]
    assert admin.call("POST", "/admin/alerts/suggestions/dismiss", json={"suggestion_ids": [sid]}).json()["decided"] == 1
    assert admin.call("GET", "/admin/alerts/notifications").json()["notifications"] == []
    assert sid not in {s["suggestion_id"] for s in admin.call("GET", "/admin/alerts/suggestions").json()["suggestions"]}


def test_the_client_cannot_supply_suggestion_content_and_unknown_ids_change_nothing(client, admin):
    real = admin.call("GET", "/admin/alerts/suggestions").json()["suggestions"]
    r = admin.call("POST", "/admin/alerts/suggestions/approve", json={"suggestion_ids": [real[0]["suggestion_id"], str(uuid4())], "title": "Forged", "message": "Forged"})
    assert r.status_code == 409
    assert len(admin.call("GET", "/admin/alerts/suggestions").json()["suggestions"]) == len(real)          # all still pending
    assert admin.call("POST", "/admin/alerts/suggestions/approve", json={"suggestion_ids": ["not-a-uuid"]}).status_code == 422
    assert admin.call("POST", "/admin/alerts/suggestions/approve", json={"suggestion_ids": []}).status_code == 422


def test_the_threshold_is_configurable_and_validated(client, admin):
    assert admin.call("PUT", "/admin/alerts/settings", json={"attendance_threshold": 85}).json()["attendance_threshold"] == 85
    ids = {s["student_id"] for s in admin.call("GET", "/admin/alerts/suggestions").json()["suggestions"]}
    assert ids == {"KLH-DEMO-001", "KLH-DEMO-008", "KLH-DEMO-007", "KLH-DEMO-006"}               # 62, 71, 82, 84 percent
    assert admin.call("GET", "/admin/students").json()["attendance_threshold"] == 85
    for bad in (0, 101, -5, "abc", None):
        assert admin.call("PUT", "/admin/alerts/settings", json={"attendance_threshold": bad}).status_code == 422
    assert repository.get_threshold() == 85


def test_default_threshold_is_75(client, admin):
    assert admin.call("GET", "/admin/alerts/settings").json()["attendance_threshold"] == 75.0
