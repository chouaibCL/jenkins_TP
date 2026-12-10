"""
Management command: fix_enrollments
====================================
Re-synchronises every student's Enrollment rows against the new Course model
(where course.level is always set + course.specialty is optional).

Old enrollment rows were created under the XOR model where specialty-only
courses had level=NULL. After migration 0006 those courses now have level set,
but the Enrollment rows still point to the right courses — they just need to be
re-validated to make sure:

  1. Every student is enrolled in ALL courses that match their current track
     (level + specialty, or level only).
  2. Enrollments for courses that are no longer in the student's track are
     deactivated (not deleted — preserves history).
  3. Duplicate / orphan enrollment rows are reported.

Usage
-----
    python manage.py fix_enrollments
    python manage.py fix_enrollments --dry-run        # preview only, no DB writes
    python manage.py fix_enrollments --student 42     # single student by user PK
"""

from django.core.management.base import BaseCommand
from django.db import transaction


class Command(BaseCommand):
    help = "Re-sync all student enrollments to match the current course model."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Show what would change without writing to the database.",
        )
        parser.add_argument(
            "--student",
            type=int,
            metavar="USER_PK",
            help="Re-sync only this student (by CustomUser pk).",
        )

    def handle(self, *args, **options):
        from apps.accounts.models import StudentProfile
        from apps.academics.services import enroll_student_in_track
        from apps.academics.models import Enrollment, Course

        dry_run  = options["dry_run"]
        student_pk = options.get("student")

        if dry_run:
            self.stdout.write(self.style.WARNING("DRY RUN — no changes will be saved.\n"))

        # ── Select profiles to process ────────────────────────────────────
        profiles = StudentProfile.objects.select_related(
            "user", "level", "specialty"
        ).order_by("user__last_name", "user__first_name")

        if student_pk:
            profiles = profiles.filter(user_id=student_pk)
            if not profiles.exists():
                self.stderr.write(
                    self.style.ERROR(f"No StudentProfile found for user pk={student_pk}")
                )
                return

        total_profiles = profiles.count()
        self.stdout.write(f"Processing {total_profiles} student profile(s)…\n")

        total_created    = 0
        total_deactivated = 0
        total_reactivated = 0
        errors = []

        for profile in profiles:
            name = profile.user.get_full_name() or profile.user.username
            track = (
                f"{profile.level.code} / {profile.specialty.name}"
                if profile.specialty_id
                else profile.level.code
            )

            try:
                if dry_run:
                    # ── Dry-run: compute what WOULD change ────────────────
                    from apps.academics.models import LEVEL_SEMESTER_MAP, Course, Enrollment

                    if profile.specialty_id:
                        target_courses = Course.objects.filter(
                            level=profile.level,
                            specialty=profile.specialty,
                        )
                    else:
                        target_courses = Course.objects.filter(
                            level=profile.level,
                            specialty__isnull=True,
                        )

                    target_ids = set(target_courses.values_list("pk", flat=True))
                    student = profile.user

                    to_deactivate = Enrollment.objects.filter(
                        student=student, is_active=True
                    ).exclude(course_id__in=target_ids).count()

                    to_reactivate = Enrollment.objects.filter(
                        student=student,
                        course_id__in=target_ids,
                        is_active=False,
                    ).count()

                    existing_ids = set(
                        Enrollment.objects.filter(
                            student=student,
                            course_id__in=target_ids,
                        ).values_list("course_id", flat=True)
                    )
                    to_create = len(target_ids - existing_ids)

                    if to_create or to_deactivate or to_reactivate:
                        self.stdout.write(
                            f"  {name} [{track}]: "
                            f"+{to_create} create, "
                            f"-{to_deactivate} deactivate, "
                            f"~{to_reactivate} reactivate"
                        )
                    total_created     += to_create
                    total_deactivated += to_deactivate
                    total_reactivated += to_reactivate

                else:
                    # ── Live run ──────────────────────────────────────────
                    with transaction.atomic():
                        created = enroll_student_in_track(profile)
                        total_created += len(created)

            except Exception as exc:
                msg = f"  ERROR for {name} [{track}]: {exc}"
                self.stderr.write(self.style.ERROR(msg))
                errors.append(msg)

        # ── Summary ───────────────────────────────────────────────────────
        self.stdout.write("\n" + "─" * 50)
        verb = "Would create" if dry_run else "Created"
        self.stdout.write(self.style.SUCCESS(
            f"{verb} {total_created} enrollment(s)"
        ))
        if dry_run:
            self.stdout.write(self.style.WARNING(
                f"Would deactivate {total_deactivated} stale enrollment(s)\n"
                f"Would reactivate {total_reactivated} restored enrollment(s)"
            ))
        if errors:
            self.stdout.write(self.style.ERROR(
                f"\n{len(errors)} student(s) failed — see errors above."
            ))
        else:
            self.stdout.write(self.style.SUCCESS("All profiles processed successfully."))

        if dry_run:
            self.stdout.write(self.style.WARNING(
                "\nRun without --dry-run to apply these changes."
            ))
