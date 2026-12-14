"""
Student Academic Alerts & Notifications.

Administrators only (require_admin: role read from the database on every request, two-step verification required):
  GET  /admin/students                              the student records (the shipped ten are SYNTHETIC DEMO DATA) with their derived alert flags
  PUT  /admin/students/{student_id}/link            link a record to an approved student account by email (null unlinks)
  GET  /admin/alerts/settings   PUT /admin/alerts/settings    the attendance threshold (default 75)
  GET  /admin/alerts/suggestions                    attendance alerts the server proposes (nothing is sent)
  POST /admin/alerts/suggestions/approve|dismiss    an administrator's decision; approve sends the server's own stored text
  POST /admin/alerts/notifications                  create a notification for chosen students
  GET  /admin/alerts/notifications                  recently sent notifications

Student accounts (role "student" only; the recipient is always the record linked to the caller's own account):
  GET  /notifications?status=all|unread|read        your notifications
  GET  /notifications/unread-count                  the sidebar badge
  POST /notifications/{id}/read                     mark one of yours read
  POST /notifications/read-all                      mark all of yours read
"""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, Field, StringConstraints, field_validator

from alerts import repository
from auth.deps import AuthUser, current_user, require_admin
from auth.errors import AuthError

router = APIRouter(tags=["Student alerts"])

Category = Literal["attendance", "assignments", "examinations", "academic_performance", "timetable", "general"]
Priority = Literal["low", "medium", "high"]
StudentId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{3,40}$")]


class NotificationRequest(BaseModel):
    student_ids: list[StudentId] = Field(min_length=1, max_length=repository.MAX_RECIPIENTS)
    category: Category
    priority: Priority
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=repository.MAX_TITLE)]
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=5, max_length=repository.MAX_MESSAGE)]


class SuggestionDecision(BaseModel):
    suggestion_ids: list[UUID] = Field(min_length=1, max_length=repository.MAX_RECIPIENTS)


class SettingsRequest(BaseModel):
    attendance_threshold: float = Field(ge=1, le=100)

    @field_validator("attendance_threshold")
    @classmethod
    def finite(cls, v):
        if v != v or v in (float("inf"), float("-inf")):
            raise ValueError("must be a number")
        return round(v, 1)


class LinkRequest(BaseModel):
    email: Annotated[str, StringConstraints(strip_whitespace=True, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")] | None = None


def _student_not_found():
    return AuthError(404, "student_not_found", "No student record with that ID.", status="rejected")


def _unknown_ids():
    return AuthError(404, "student_not_found", "One or more student IDs do not exist. Nothing was sent.", status="rejected")


# ------------------------------------------------------------------ administrators

@router.get("/admin/students", summary="Student records and their alert flags (administrators only)")
def students(user: AuthUser = Depends(require_admin)):
    rows = repository.list_students()
    return {"students": rows, "attendance_threshold": repository.get_threshold(), "demo_notice": "The shipped records are synthetic demo data: fictional students, not real people.",
            "categories": list(repository.CATEGORIES), "priorities": list(repository.PRIORITIES), "trace_id": str(user.trace_id)}


@router.put("/admin/students/{student_id}/link", summary="Link a student record to a student account")
def link(body: LinkRequest, student_id: StudentId = Path(...), user: AuthUser = Depends(require_admin)):
    try:
        row = repository.link_student(student_id, body.email)
    except repository.LinkError as e:
        raise AuthError(409 if e.code == "account_already_linked" else 422 if e.code != "account_not_found" else 404, e.code, e.reason, status="rejected")
    if row is None:
        raise _student_not_found()
    return {"student": row, "trace_id": str(user.trace_id)}


@router.get("/admin/alerts/settings", summary="Alert settings")
def get_settings(user: AuthUser = Depends(require_admin)):
    return {"attendance_threshold": repository.get_threshold(), "trace_id": str(user.trace_id)}


@router.put("/admin/alerts/settings", summary="Change the attendance threshold")
def put_settings(body: SettingsRequest, user: AuthUser = Depends(require_admin)):
    return {"attendance_threshold": repository.set_threshold(body.attendance_threshold, user.user_id), "trace_id": str(user.trace_id)}


@router.get("/admin/alerts/suggestions", summary="Proposed attendance alerts awaiting approval")
def suggestions(user: AuthUser = Depends(require_admin)):
    return {"suggestions": repository.refresh_suggestions(), "attendance_threshold": repository.get_threshold(), "trace_id": str(user.trace_id)}


def _decide(body: SuggestionDecision, user: AuthUser, approve: bool):
    result = repository.decide_suggestions([str(i) for i in body.suggestion_ids], approve, user.user_id, user.full_name)
    if result is None:
        raise AuthError(409, "suggestion_not_pending", "One or more suggestions do not exist or were already decided. Nothing was changed.", status="rejected")
    return {**result, "approved": approve, "trace_id": str(user.trace_id)}


@router.post("/admin/alerts/suggestions/approve", summary="Approve and send proposed attendance alerts")
def approve(body: SuggestionDecision, user: AuthUser = Depends(require_admin)):
    return _decide(body, user, True)


@router.post("/admin/alerts/suggestions/dismiss", summary="Dismiss proposed attendance alerts")
def dismiss(body: SuggestionDecision, user: AuthUser = Depends(require_admin)):
    return _decide(body, user, False)


@router.post("/admin/alerts/notifications", status_code=201, summary="Create a notification for students")
def create(body: NotificationRequest, user: AuthUser = Depends(require_admin)):
    ids = repository.create_notifications(body.student_ids, body.category, body.priority, body.title, body.message, user.user_id, user.full_name)
    if ids is None:
        raise _unknown_ids()
    return {"created": len(ids), "notification_ids": ids, "trace_id": str(user.trace_id)}


@router.get("/admin/alerts/notifications", summary="Recently sent notifications")
def sent(limit: int = Query(50, ge=1, le=200), user: AuthUser = Depends(require_admin)):
    return {"notifications": repository.list_sent(limit), "trace_id": str(user.trace_id)}


# ------------------------------------------------------------------ student accounts

def student_only(user: AuthUser = Depends(current_user)) -> AuthUser:
    if user.role != "student":
        raise AuthError(403, "not_student", f"Notifications are for student accounts. Role '{user.role}' has none.")
    return user


@router.get("/notifications", summary="Your notifications")
def mine(status: Literal["all", "unread", "read"] = "all", limit: int = Query(50, ge=1, le=repository.MAX_PAGE), offset: int = Query(0, ge=0, le=10000),
         user: AuthUser = Depends(student_only)):
    return {**repository.list_for_student(user.user_id, status, limit, offset), "trace_id": str(user.trace_id)}


@router.get("/notifications/unread-count", summary="Your unread count")
def unread(user: AuthUser = Depends(student_only)):
    return {"unread": repository.unread_count(user.user_id), "trace_id": str(user.trace_id)}


@router.post("/notifications/read-all", summary="Mark all of your notifications read")
def read_all(user: AuthUser = Depends(student_only)):
    return {"updated": repository.mark_all_read(user.user_id), "trace_id": str(user.trace_id)}


@router.post("/notifications/{notification_id}/read", summary="Mark one of your notifications read")
def read_one(notification_id: UUID = Path(...), user: AuthUser = Depends(student_only)):
    row = repository.mark_read(user.user_id, str(notification_id))
    if row is None:
        raise AuthError(404, "notification_not_found", "No notification of yours was found for that ID.", status="rejected")
    return {"notification": row, "trace_id": str(user.trace_id)}
