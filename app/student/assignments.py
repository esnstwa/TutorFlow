"""View data for the student assignment workspace, separate from the JSON API."""
from datetime import datetime

from app.homework.service import MOSCOW, aware, local_aware, recipient_status, review_dict, submission_dict
from app.student.service import MONTHS_SHORT, WEEKDAYS, long_date

ACTIVE_STATUSES = ("REVISION_REQUIRED", "OVERDUE", "ASSIGNED")
STATUS_ORDER = (*ACTIVE_STATUSES, "SUBMITTED", "COMPLETED")


def assignment_row(item):
    homework = item.homework
    teacher = homework.teacher
    due = local_aware(homework.due_at)
    due = due.astimezone(MOSCOW) if due else None
    status, label = recipient_status(item)
    return {
        "id": item.id,
        "title": homework.title,
        "teacher": f"{teacher.first_name} {teacher.last_name}".strip(),
        "subject": homework.lesson.subject if homework.lesson else None,
        "status": status,
        "label": "Выполняется" if status == "ASSIGNED" else label,
        "active": status in ACTIVE_STATUSES,
        "kind": homework.kind,
        "due": due,
        "short_due": f"{due.day} {MONTHS_SHORT[due.month - 1]}" if due else None,
        "full_due": f"{long_date(due)}, {due:%H:%M}" if due else None,
    }


def workspace_context(items, selected_id=None):
    rows = [(item, assignment_row(item)) for item in items]
    rows.sort(key=lambda pair: STATUS_ORDER.index(pair[1]["status"]))
    selected = next((pair for pair in rows if pair[0].id == selected_id), None) if selected_id is not None else (rows[0] if rows else None)
    detail = None
    if selected:
        item, row = selected
        attempts = sorted(item.submissions, key=lambda attempt: (aware(attempt.created_at), attempt.id))
        history = [
            {"kind": "submission", "data": submission_dict(attempt), "files": attempt.attachments, "number": number}
            for number, attempt in enumerate(attempts, start=1)
        ]
        history.extend({"kind": "review", "data": review_dict(review)} for review in item.reviews)
        history.sort(key=lambda event: datetime.fromisoformat(event["data"]["created_at"]))
        detail = {
            **row,
            "description": item.homework.description,
            "attachments": item.homework.attachments,
            "history": history,
            "latest_review": review_dict(item.reviews[-1]) if item.reviews else None,
        }
    assignments = [row for _, row in rows]
    today = datetime.now(MOSCOW).date()
    return {
        "active_assignments": [row for row in assignments if row["active"]],
        "other_assignments": [row for row in assignments if not row["active"]],
        "recipient": detail,
        "explicit_selection": selected_id is not None,
        "today_caption": f"{WEEKDAYS[today.weekday()].capitalize()}, {long_date(today)}",
    }
