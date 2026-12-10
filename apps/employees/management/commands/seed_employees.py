"""
Management command: seed_employees
Usage: python manage.py seed_employees

Populates the database with realistic demo data for:
  - Employee users (EMPLOYEE role)
  - EmployeeProfile (staff + guards)
  - EmployeeShift (guards only)
  - BiometricLog (check-in/check-out events)
  - DailyEmployeeAttendanceSummary (precomputed cache)
  - EmployeeAbsenceJustification (pending / approved / rejected)

Place this file at:
  apps/employees/management/commands/seed_employees.py
"""

import datetime
import random

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_aware(d: datetime.date, t: datetime.time) -> datetime.datetime:
    return timezone.make_aware(datetime.datetime.combine(d, t))


def _worked_minutes(check_in: datetime.time, check_out: datetime.time) -> int:
    base = datetime.date.today()
    delta = (
        datetime.datetime.combine(base, check_out)
        - datetime.datetime.combine(base, check_in)
    )
    return max(0, int(delta.total_seconds() // 60))


class Command(BaseCommand):
    help = "Seed employee users, profiles, shifts, biometric logs, and attendance summaries."

    def add_arguments(self, parser):
        parser.add_argument(
            "--flush",
            action="store_true",
            help="Delete all existing employee seed data before re-seeding.",
        )

    def handle(self, *args, **options):
        self.stdout.write(self.style.WARNING("🌱  Seeding employees …"))

        if options["flush"]:
            self._flush()

        with transaction.atomic():
            employees, guards = self._seed_users()
            self._seed_profiles(employees, guards)
            self._seed_shifts(guards)
            self._seed_biometric_logs(employees, guards)
            self._seed_daily_summaries(employees, guards)
            self._seed_justifications(employees)

        self.stdout.write(self.style.SUCCESS("✅  Employee seed complete!"))

    # ------------------------------------------------------------------
    # 0. Flush (optional)
    # ------------------------------------------------------------------
    def _flush(self):
        from apps.employees.models import (
            EmployeeShift,
            BiometricLog,
            DailyEmployeeAttendanceSummary,
            EmployeeAbsenceJustification,
            EmployeeProfile,
        )
        from apps.accounts.models import CustomUser, Role

        self.stdout.write("  → Flushing existing employee data …")
        EmployeeAbsenceJustification.objects.all().delete()
        DailyEmployeeAttendanceSummary.objects.all().delete()
        BiometricLog.objects.all().delete()
        EmployeeShift.objects.all().delete()
        EmployeeProfile.objects.all().delete()
        CustomUser.objects.filter(role=Role.EMPLOYEE).delete()
        self.stdout.write("  ✓ Flush done.")

    # ------------------------------------------------------------------
    # 1. Employee users
    # ------------------------------------------------------------------
    def _seed_users(self):
        from apps.accounts.models import CustomUser, Role

        self.stdout.write("  → Creating employee users …")

        # ---------- Regular staff (non-guard) ----------
        staff_data = [
            ("emp_karim",   "كريم",   "بوزيد",   "karim.bouzid@faculty.dz",   "EMP001"),
            ("emp_samia",   "سامية",  "بلقاسم",  "samia.belkasem@faculty.dz", "EMP002"),
            ("emp_omar",    "عمر",    "حمدي",    "omar.hamdi@faculty.dz",      "EMP003"),
            ("emp_nadia",   "نادية",  "سعدي",    "nadia.saadi@faculty.dz",     "EMP004"),
            ("emp_youcef",  "يوسف",   "مزيان",   "youcef.maziane@faculty.dz",  "EMP005"),
            ("emp_fatima",  "فاطمة",  "عمراوي",  "fatima.amraoui@faculty.dz",  "EMP006"),
        ]
        # ---------- Guards ----------
        guard_data = [
            ("guard_ali",   "علي",    "خالدي",   "ali.khaldi@faculty.dz",      "GRD001"),
            ("guard_Hassan","حسان",   "بلعيد",   "hassan.belaid@faculty.dz",   "GRD002"),
            ("guard_zineb", "زينب",   "قاسم",    "zineb.kasem@faculty.dz",     "GRD003"),
        ]

        employees = []
        for username, fn, ln, email, fp_id in staff_data:
            u, created = CustomUser.objects.get_or_create(
                username=username,
                defaults=dict(
                    first_name=fn, last_name=ln,
                    email=email, role=Role.EMPLOYEE,
                ),
            )
            if created:
                u.set_password("pass1234")
                u.save()
                self.stdout.write(f"    + staff  {username}")
            employees.append((u, fp_id))

        guards = []
        for username, fn, ln, email, fp_id in guard_data:
            u, created = CustomUser.objects.get_or_create(
                username=username,
                defaults=dict(
                    first_name=fn, last_name=ln,
                    email=email, role=Role.EMPLOYEE,
                ),
            )
            if created:
                u.set_password("pass1234")
                u.save()
                self.stdout.write(f"    + guard  {username}")
            guards.append((u, fp_id))

        self.stdout.write("  ✓ Users done.")
        return employees, guards

    # ------------------------------------------------------------------
    # 2. EmployeeProfile
    # ------------------------------------------------------------------
    def _seed_profiles(self, employees, guards):
        from apps.employees.models import EmployeeProfile

        self.stdout.write("  → Creating employee profiles …")

        salaries_staff = [55000, 60000, 48000, 52000, 70000, 45000]
        salaries_guard = [42000, 42000, 42000]

        for (user, fp_id), salary in zip(employees, salaries_staff):
            EmployeeProfile.objects.get_or_create(
                user=user,
                defaults=dict(
                    is_guard=False,
                    job_title=random.choice(["أمين مخبر", "سكرتير", "مستشار إداري", "محاسب"]),
                    monthly_salary=salary,
                    fingerprint_id=fp_id,
                ),
            )

        for (user, fp_id), salary in zip(guards, salaries_guard):
            EmployeeProfile.objects.get_or_create(
                user=user,
                defaults=dict(
                    is_guard=True,
                    job_title="حارس أمن",
                    monthly_salary=salary,
                    fingerprint_id=fp_id,
                ),
            )

        self.stdout.write("  ✓ Profiles done.")

    # ------------------------------------------------------------------
    # 3. EmployeeShift  (guards only, past 14 days)
    # ------------------------------------------------------------------
    def _seed_shifts(self, guards):
        from apps.employees.models import EmployeeShift

        self.stdout.write("  → Creating guard shifts …")

        today = datetime.date.today()
        # Three rotating 8-hour bands within 06:00 – 22:00
        shift_slots = [
            (datetime.time(6,  0), datetime.time(14, 0)),
            (datetime.time(14, 0), datetime.time(22, 0)),
            (datetime.time(8,  0), datetime.time(16, 0)),
        ]

        created = 0
        for i in range(14):
            day = today - datetime.timedelta(days=i)
            for idx, (user, _) in enumerate(guards):
                start, end = shift_slots[idx % len(shift_slots)]
                _, was_created = EmployeeShift.objects.get_or_create(
                    employee=user,
                    date=day,
                    defaults=dict(start_time=start, end_time=end),
                )
                if was_created:
                    created += 1

        self.stdout.write(f"  ✓ Shifts done ({created} rows).")

    # ------------------------------------------------------------------
    # 4. BiometricLog  (past 14 days, mix of fingerprint + manual)
    # ------------------------------------------------------------------
    def _seed_biometric_logs(self, employees, guards):
        from apps.employees.models import BiometricLog, EmployeeShift

        self.stdout.write("  → Creating biometric logs …")

        today = datetime.date.today()
        created = 0

        # ----- Regular staff: fixed 08:00-12:00 / 13:00-16:30 -----
        staff_check_in_range  = (datetime.time(7, 50), datetime.time(8, 20))
        staff_check_out_range = (datetime.time(16, 25), datetime.time(16, 45))

        def rand_time(t_from: datetime.time, t_to: datetime.time) -> datetime.time:
            base = datetime.date.today()
            dt_from = datetime.datetime.combine(base, t_from)
            dt_to   = datetime.datetime.combine(base, t_to)
            delta   = int((dt_to - dt_from).total_seconds())
            offset  = random.randint(0, delta)
            result  = dt_from + datetime.timedelta(seconds=offset)
            return result.time().replace(second=0, microsecond=0)

        # Absent days — one per employee chosen randomly in the past 7 days
        absent_map = {
            user.pk: today - datetime.timedelta(days=random.randint(2, 6))
            for user, _ in employees
        }

        for i in range(14):
            day = today - datetime.timedelta(days=i)
            # Skip weekends (Friday=4, Saturday=5 in Python weekday())
            if day.weekday() in (4, 5):
                continue

            for user, _ in employees:
                if absent_map.get(user.pk) == day:
                    continue  # intentional absence — no logs

                ci = rand_time(*staff_check_in_range)
                co = rand_time(*staff_check_out_range)
                source = (
                    BiometricLog.SOURCE_FINGERPRINT
                    if random.random() > 0.1
                    else BiometricLog.SOURCE_MANUAL
                )
                for t in (ci, co):
                    _, was_created = BiometricLog.objects.get_or_create(
                        employee=user,
                        timestamp=_make_aware(day, t),
                        defaults=dict(
                            source=source,
                            device_id="GATE-MAIN" if source == BiometricLog.SOURCE_FINGERPRINT else "",
                        ),
                    )
                    if was_created:
                        created += 1

        # ----- Guards: log relative to their shift -----
        for i in range(14):
            day = today - datetime.timedelta(days=i)
            if day.weekday() in (4, 5):
                continue

            for user, _ in guards:
                shift = EmployeeShift.objects.filter(employee=user, date=day).first()
                if not shift:
                    continue

                # 10% chance the guard was absent
                if random.random() < 0.10:
                    continue

                start_dt = datetime.datetime.combine(day, shift.start_time)
                late_offset = random.randint(-5, 20)  # minutes
                ci = (start_dt + datetime.timedelta(minutes=late_offset)).time().replace(second=0)

                end_dt   = datetime.datetime.combine(day, shift.end_time)
                early_off = random.randint(-10, 10)
                co = (end_dt + datetime.timedelta(minutes=early_off)).time().replace(second=0)

                for t in (ci, co):
                    _, was_created = BiometricLog.objects.get_or_create(
                        employee=user,
                        timestamp=_make_aware(day, t),
                        defaults=dict(
                            source=BiometricLog.SOURCE_FINGERPRINT,
                            device_id="GATE-GUARD",
                        ),
                    )
                    if was_created:
                        created += 1

        self.stdout.write(f"  ✓ Biometric logs done ({created} rows).")
        self.absent_map = absent_map  # pass to summary seeder

    # ------------------------------------------------------------------
    # 5. DailyEmployeeAttendanceSummary
    # ------------------------------------------------------------------
    def _seed_daily_summaries(self, employees, guards):
        from apps.employees.models import DailyEmployeeAttendanceSummary, BiometricLog

        self.stdout.write("  → Building daily attendance summaries …")

        today = datetime.date.today()
        all_users = [u for u, _ in employees] + [u for u, _ in guards]
        created = updated = 0

        for i in range(14):
            day = today - datetime.timedelta(days=i)
            if day.weekday() in (4, 5):
                continue

            for user in all_users:
                logs = (
                    BiometricLog.objects
                    .filter(employee=user, timestamp__date=day)
                    .order_by("timestamp")
                )
                timestamps = [l.timestamp.time().replace(second=0) for l in logs]

                if not timestamps:
                    # Absent
                    _, was_created = DailyEmployeeAttendanceSummary.objects.update_or_create(
                        employee=user, date=day,
                        defaults=dict(
                            first_check_in=None,
                            last_check_out=None,
                            worked_minutes=0,
                            late_minutes=0,
                            is_absent=True,
                            source="",
                        ),
                    )
                else:
                    ci = timestamps[0]
                    co = timestamps[-1] if len(timestamps) > 1 else ci
                    wm = _worked_minutes(ci, co)

                    # Late if check-in after 08:10 for staff
                    late_threshold = datetime.time(8, 10)
                    late_min = max(
                        0,
                        int(
                            (
                                datetime.datetime.combine(day, ci)
                                - datetime.datetime.combine(day, late_threshold)
                            ).total_seconds() // 60
                        ),
                    ) if ci > late_threshold else 0

                    source = logs.last().source if logs.exists() else ""
                    _, was_created = DailyEmployeeAttendanceSummary.objects.update_or_create(
                        employee=user, date=day,
                        defaults=dict(
                            first_check_in=ci,
                            last_check_out=co,
                            worked_minutes=wm,
                            late_minutes=late_min,
                            is_absent=False,
                            source=source,
                        ),
                    )

                if was_created:
                    created += 1
                else:
                    updated += 1

        self.stdout.write(f"  ✓ Summaries done ({created} created, {updated} updated).")

    # ------------------------------------------------------------------
    # 6. EmployeeAbsenceJustification
    # ------------------------------------------------------------------
    def _seed_justifications(self, employees):
        from apps.employees.models import EmployeeAbsenceJustification, JustificationStatus
        from apps.accounts.models import CustomUser, Role

        self.stdout.write("  → Creating absence justifications …")

        admin_user = (
            CustomUser.objects.filter(role=Role.ADMIN).first()
            or CustomUser.objects.filter(is_superuser=True).first()
        )

        today = datetime.date.today()
        created = 0

        reasons = [
            "كنت مريضاً ولم أتمكن من الحضور، أرفق شهادة طبية.",
            "ظروف عائلية طارئة اضطررت للتغيب بسببها.",
            "تعطل وسيلة النقل ولم أتمكن من الوصول في الوقت المناسب.",
            "التزام رسمي خارج الولاية بموجب مهمة إدارية.",
            "عطل مفاجئ في المنزل استوجب التواجد.",
        ]

        # Build a list of absent days from what was computed in _seed_biometric_logs
        absent_map = getattr(self, "absent_map", {})

        statuses = [
            JustificationStatus.PENDING,
            JustificationStatus.APPROVED,
            JustificationStatus.REJECTED,
            JustificationStatus.PENDING,
            JustificationStatus.APPROVED,
            JustificationStatus.REJECTED,
        ]

        for idx, (user, _) in enumerate(employees):
            absent_day = absent_map.get(user.pk)
            if absent_day is None:
                # fallback: pick a recent weekday
                for offset in range(3, 10):
                    candidate = today - datetime.timedelta(days=offset)
                    if candidate.weekday() not in (4, 5):
                        absent_day = candidate
                        break

            status = statuses[idx % len(statuses)]

            reviewed_by = admin_user if status != JustificationStatus.PENDING else None
            reviewed_at = (
                timezone.now() - datetime.timedelta(hours=random.randint(1, 48))
                if status != JustificationStatus.PENDING
                else None
            )
            review_note = (
                "تمت الموافقة على العذر." if status == JustificationStatus.APPROVED
                else ("العذر المقدم غير كافٍ." if status == JustificationStatus.REJECTED else "")
            )

            _, was_created = EmployeeAbsenceJustification.objects.get_or_create(
                employee=user,
                date=absent_day,
                defaults=dict(
                    reason=random.choice(reasons),
                    status=status,
                    reviewed_by=reviewed_by,
                    reviewed_at=reviewed_at,
                    review_note=review_note,
                ),
            )
            if was_created:
                created += 1

        self.stdout.write(f"  ✓ Justifications done ({created} rows).")
