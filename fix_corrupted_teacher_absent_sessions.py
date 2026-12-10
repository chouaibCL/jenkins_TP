"""
One-time data repair script.

Problem
-------
`seed_attendance._submit_past_sessions()` bulk-set `attendance_submitted=True`
on ALL past sessions, including sessions that `close_ended_sessions` had
correctly flagged as `teacher_absent=True` (with `attendance_submitted=False`).

This left sessions in an impossible state:
    teacher_absent=True  AND  attendance_submitted=True

The dept-head dashboard then counted them in BOTH `absent_sessions` AND
`submitted_sessions`, making every teacher appear 100% absent and 100% submitted.

What this script does
---------------------
1. Finds all sessions where teacher_absent=True AND attendance_submitted=True.
2. Resets attendance_submitted=False (restoring the correct invariant).
3. Deletes any AttendanceRecord rows seeded for those sessions (fake data
   created by seed_attendance for sessions where the teacher was absent).
4. Prints a summary.

Run once after deploying the seed_attendance fix:

    python manage.py shell < fix_corrupted_teacher_absent_sessions.py

Or as a standalone Django shell script:

    python manage.py shell
    >>> exec(open('fix_corrupted_teacher_absent_sessions.py').read())
"""

import django
django.setup()  # no-op when running inside `manage.py shell`

from django.db import transaction
from apps.scheduling.models import Session
from apps.attendance.models import AttendanceRecord

# ── Find corrupted sessions ────────────────────────────────────────────────
corrupted = Session.objects.filter(
    teacher_absent=True,
    attendance_submitted=True,
)
count = corrupted.count()
print(f"Found {count} corrupted session(s) (teacher_absent=True AND attendance_submitted=True)")

if count == 0:
    print("Nothing to do.")
else:
    with transaction.atomic():
        # Delete fake AttendanceRecord rows seeded for teacher-absent sessions.
        # A session where the teacher was absent should have 0 student records.
        deleted_records, _ = AttendanceRecord.objects.filter(
            session__in=corrupted
        ).delete()
        print(f"Deleted {deleted_records} fake AttendanceRecord row(s) from teacher-absent sessions")

        # Reset attendance_submitted → False (restore the correct invariant)
        fixed = corrupted.update(attendance_submitted=False)
        print(f"Reset attendance_submitted=False on {fixed} session(s)")

    print("✓ Repair complete. Refresh the teacher-absences dashboard to verify.")
