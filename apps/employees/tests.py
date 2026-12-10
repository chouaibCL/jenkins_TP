"""
Unit tests for the employees app.

Covers:
  1. Aggregation logic (aggregate_day / run_daily_aggregation)
  2. 72-hour justification rule (is_penalized / is_waiting_justification)
  3. Absence detection (compute_daily_status)
  4. Guard shift-based attendance
  5. Idempotency of aggregation
"""

import datetime
from unittest.mock import patch

from django.test import TestCase
from django.utils import timezone

from apps.accounts.models import CustomUser, Role
from apps.employees.models import (
    BiometricLog,
    DailyEmployeeAttendanceSummary,
    EmployeeAbsenceJustification,
    EmployeeProfile,
    EmployeeShift,
    MORNING_START,
)
from apps.employees.services import (
    aggregate_day,
    compute_daily_status,
    get_absent_today,
    is_penalized,
    is_waiting_justification,
    run_daily_aggregation,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_employee(username, is_guard=False):
    user = CustomUser.objects.create_user(
        username=username,
        password="x",
        first_name="Test",
        last_name=username.capitalize(),
        role="EMPLOYEE",
    )
    EmployeeProfile.objects.create(user=user, is_guard=is_guard)
    return user


def make_log(employee, dt):
    """Create a BiometricLog at the given naive local datetime."""
    aware_dt = timezone.make_aware(dt) if timezone.is_naive(dt) else dt
    return BiometricLog.objects.create(employee=employee, timestamp=aware_dt, device_id="TEST")


def today_dt(hour, minute=0):
    today = timezone.localdate()
    return datetime.datetime(today.year, today.month, today.day, hour, minute)


# ---------------------------------------------------------------------------
# 1. Absence detection — compute_daily_status
# ---------------------------------------------------------------------------

class ComputeDailyStatusTest(TestCase):

    def setUp(self):
        self.emp = make_employee("alice")
        self.today = timezone.localdate()

    def test_absent_when_no_logs(self):
        result = compute_daily_status(self.emp.pk, self.today, is_guard=False)
        self.assertTrue(result.is_absent)
        self.assertIsNone(result.first_check_in)
        self.assertEqual(result.worked_minutes, 0)
        self.assertEqual(result.late_minutes, 0)

    def test_present_on_time(self):
        make_log(self.emp, today_dt(8, 0))   # check-in on time
        make_log(self.emp, today_dt(16, 30)) # check-out
        result = compute_daily_status(self.emp.pk, self.today, is_guard=False)
        self.assertFalse(result.is_absent)
        self.assertEqual(result.late_minutes, 0)
        self.assertEqual(result.worked_minutes, 510)  # 8.5 hours
        self.assertEqual(result.status_label, "present")

    def test_late_arrival(self):
        make_log(self.emp, today_dt(8, 30))  # 30 minutes late
        make_log(self.emp, today_dt(16, 30))
        result = compute_daily_status(self.emp.pk, self.today, is_guard=False)
        self.assertFalse(result.is_absent)
        self.assertEqual(result.late_minutes, 30)
        self.assertEqual(result.status_label, "late")

    def test_single_log_still_not_absent(self):
        """A single check-in still counts as present (worked_minutes = 0 but not absent)."""
        make_log(self.emp, today_dt(8, 5))
        result = compute_daily_status(self.emp.pk, self.today, is_guard=False)
        self.assertFalse(result.is_absent)
        self.assertEqual(result.worked_minutes, 0)


# ---------------------------------------------------------------------------
# 2. Guard shift-based attendance
# ---------------------------------------------------------------------------

class GuardAttendanceTest(TestCase):

    def setUp(self):
        self.guard = make_employee("bob_guard", is_guard=True)
        self.today = timezone.localdate()
        self.shift = EmployeeShift.objects.create(
            employee=self.guard,
            date=self.today,
            start_time=datetime.time(6, 0),
            end_time=datetime.time(14, 0),
        )

    def test_guard_present_within_shift(self):
        make_log(self.guard, today_dt(6, 0))
        make_log(self.guard, today_dt(14, 0))
        result = compute_daily_status(
            self.guard.pk, self.today, is_guard=True, shift=self.shift
        )
        self.assertFalse(result.is_absent)
        self.assertEqual(result.late_minutes, 0)

    def test_guard_late(self):
        make_log(self.guard, today_dt(6, 20))  # 20 minutes late
        make_log(self.guard, today_dt(14, 0))
        result = compute_daily_status(
            self.guard.pk, self.today, is_guard=True, shift=self.shift
        )
        self.assertEqual(result.late_minutes, 20)

    def test_guard_logs_outside_shift_ignored(self):
        """Logs outside the guard's shift window must not count."""
        make_log(self.guard, today_dt(5, 0))   # before shift — ignored
        make_log(self.guard, today_dt(15, 0))  # after shift — ignored
        result = compute_daily_status(
            self.guard.pk, self.today, is_guard=True, shift=self.shift
        )
        self.assertTrue(result.is_absent)

    def test_guard_no_shift_treated_as_absent(self):
        """A guard with no shift for the day has no valid logs → absent."""
        make_log(self.guard, today_dt(6, 0))
        result = compute_daily_status(
            self.guard.pk, self.today, is_guard=True, shift=None
        )
        self.assertTrue(result.is_absent)


# ---------------------------------------------------------------------------
# 3. Aggregation logic
# ---------------------------------------------------------------------------

class AggregationTest(TestCase):

    def setUp(self):
        self.emp = make_employee("carol")
        self.today = timezone.localdate()

    def test_aggregate_absent_day(self):
        summary = aggregate_day(self.emp.pk, self.today)
        self.assertTrue(summary.is_absent)
        self.assertIsNone(summary.first_check_in)
        self.assertEqual(summary.worked_minutes, 0)

    def test_aggregate_present_day(self):
        make_log(self.emp, today_dt(8, 0))
        make_log(self.emp, today_dt(16, 30))
        summary = aggregate_day(self.emp.pk, self.today)
        self.assertFalse(summary.is_absent)
        self.assertEqual(summary.worked_minutes, 510)

    def test_aggregate_is_idempotent(self):
        """Running aggregate_day twice for the same (employee, date) must not
        create duplicate rows — it must update the existing one."""
        make_log(self.emp, today_dt(8, 0))
        make_log(self.emp, today_dt(12, 0))

        aggregate_day(self.emp.pk, self.today)
        aggregate_day(self.emp.pk, self.today)  # second run

        count = DailyEmployeeAttendanceSummary.objects.filter(
            employee=self.emp, date=self.today
        ).count()
        self.assertEqual(count, 1)

    def test_run_daily_aggregation_processes_all(self):
        emp2 = make_employee("dave")
        make_log(self.emp, today_dt(8, 0))

        result = run_daily_aggregation(self.today)
        self.assertEqual(result["processed"], 2)
        self.assertEqual(result["errors"], 0)

        # Both employees should have a summary
        self.assertTrue(
            DailyEmployeeAttendanceSummary.objects.filter(employee=self.emp, date=self.today).exists()
        )
        self.assertTrue(
            DailyEmployeeAttendanceSummary.objects.filter(employee=emp2, date=self.today).exists()
        )


# ---------------------------------------------------------------------------
# 4. 72-hour justification rule
# ---------------------------------------------------------------------------

class JustificationRuleTest(TestCase):

    def setUp(self):
        self.emp = make_employee("eve")
        self.today = timezone.localdate()
        # Create an absence summary for today
        DailyEmployeeAttendanceSummary.objects.create(
            employee=self.emp,
            date=self.today,
            is_absent=True,
        )

    def test_not_penalized_within_72h(self):
        """Absence today — 72 hours have not passed — not penalized."""
        self.assertFalse(is_penalized(self.emp.pk, self.today))

    def test_penalized_after_72h_no_justification(self):
        """Absence 4 days ago + no justification → penalized."""
        old_date = self.today - datetime.timedelta(days=4)
        DailyEmployeeAttendanceSummary.objects.create(
            employee=self.emp, date=old_date, is_absent=True
        )
        self.assertTrue(is_penalized(self.emp.pk, old_date))

    def test_not_penalized_with_approved_justification(self):
        """Absence 4 days ago + approved justification → NOT penalized."""
        old_date = self.today - datetime.timedelta(days=4)
        DailyEmployeeAttendanceSummary.objects.create(
            employee=self.emp, date=old_date, is_absent=True
        )
        EmployeeAbsenceJustification.objects.create(
            employee=self.emp,
            date=old_date,
            reason="Medical",
            status="APPROVED",
        )
        self.assertFalse(is_penalized(self.emp.pk, old_date))

    def test_penalized_with_pending_justification(self):
        """Absence 4 days ago + PENDING (not approved) justification → still penalized."""
        old_date = self.today - datetime.timedelta(days=4)
        DailyEmployeeAttendanceSummary.objects.create(
            employee=self.emp, date=old_date, is_absent=True
        )
        EmployeeAbsenceJustification.objects.create(
            employee=self.emp,
            date=old_date,
            reason="Pending reason",
            status="PENDING",
        )
        self.assertTrue(is_penalized(self.emp.pk, old_date))

    def test_waiting_justification_within_72h(self):
        """Absent today, no justification submitted → waiting."""
        self.assertTrue(is_waiting_justification(self.emp.pk, self.today))

    def test_not_waiting_when_justification_submitted(self):
        """Absent today, justification already submitted → not 'waiting'."""
        EmployeeAbsenceJustification.objects.create(
            employee=self.emp,
            date=self.today,
            reason="Family",
            status="PENDING",
        )
        self.assertFalse(is_waiting_justification(self.emp.pk, self.today))

    def test_not_waiting_after_72h(self):
        """Absence is past the 72-hour window → not 'waiting', just penalized."""
        old_date = self.today - datetime.timedelta(days=4)
        self.assertFalse(is_waiting_justification(self.emp.pk, old_date))


# ---------------------------------------------------------------------------
# 5. EmployeeShift model validation
# ---------------------------------------------------------------------------

class EmployeeShiftValidationTest(TestCase):

    def setUp(self):
        self.guard = make_employee("frank_guard", is_guard=True)
        self.today = timezone.localdate()

    def test_valid_8h_shift(self):
        from django.core.exceptions import ValidationError
        shift = EmployeeShift(
            employee=self.guard,
            date=self.today,
            start_time=datetime.time(6, 0),
            end_time=datetime.time(14, 0),
        )
        shift.clean()  # Should not raise

    def test_shift_must_be_8_hours(self):
        from django.core.exceptions import ValidationError
        shift = EmployeeShift(
            employee=self.guard,
            date=self.today,
            start_time=datetime.time(8, 0),
            end_time=datetime.time(12, 0),
        )
        with self.assertRaises(ValidationError):
            shift.clean()

    def test_shift_cannot_start_before_6am(self):
        from django.core.exceptions import ValidationError
        shift = EmployeeShift(
            employee=self.guard,
            date=self.today,
            start_time=datetime.time(5, 0),
            end_time=datetime.time(13, 0),
        )
        with self.assertRaises(ValidationError):
            shift.clean()

    def test_shift_cannot_end_after_10pm(self):
        from django.core.exceptions import ValidationError
        shift = EmployeeShift(
            employee=self.guard,
            date=self.today,
            start_time=datetime.time(15, 0),
            end_time=datetime.time(23, 0),
        )
        with self.assertRaises(ValidationError):
            shift.clean()
