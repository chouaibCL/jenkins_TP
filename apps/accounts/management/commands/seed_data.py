"""
Management command: seed_data
Usage: python manage.py seed_data
Populates the database with realistic demo data for all apps.
"""

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
import datetime
import random


class Command(BaseCommand):
    help = "Seed the database with demo data"

    def handle(self, *args, **options):
        self.stdout.write(self.style.WARNING("🌱 Starting seed..."))
        with transaction.atomic():
            self._seed_users_and_departments()
            self._seed_academics()
            self._seed_scheduling()
            self._seed_attendance()
        self.stdout.write(self.style.SUCCESS("✅ Seed complete!"))

    # ------------------------------------------------------------------
    # 1. Users & Departments
    # ------------------------------------------------------------------
    def _seed_users_and_departments(self):
        from apps.accounts.models import (
            CustomUser, Role, Department,
            TeacherProfile, StudentProfile,
        )
        from apps.academics.models import Level, Specialty, Cycle

        self.stdout.write("  → Users & Departments...")

        # Admin
        admin, _ = CustomUser.objects.get_or_create(
            username="admin",
            defaults=dict(
                first_name="أمين", last_name="بوزيد",
                email="admin@faculty.dz", role=Role.ADMIN,
                is_staff=True, is_superuser=True,
            ),
        )
        admin.set_password("admin1234")
        admin.save()

        # Department Heads
        dh_cs, _ = CustomUser.objects.get_or_create(
            username="dh_cs",
            defaults=dict(
                first_name="كريم", last_name="مزيان",
                email="dh_cs@faculty.dz", role=Role.DEPT_HEAD,
            ),
        )
        dh_cs.set_password("pass1234"); dh_cs.save()

        dh_math, _ = CustomUser.objects.get_or_create(
            username="dh_math",
            defaults=dict(
                first_name="سامية", last_name="بلقاسم",
                email="dh_math@faculty.dz", role=Role.DEPT_HEAD,
            ),
        )
        dh_math.set_password("pass1234"); dh_math.save()

        # Departments
        dept_cs, _ = Department.objects.get_or_create(
            name="علوم الحاسوب",
            defaults={"head": dh_cs},
        )
        dept_math, _ = Department.objects.get_or_create(
            name="الرياضيات",
            defaults={"head": dh_math},
        )
        self.dept_cs = dept_cs
        self.dept_math = dept_math

        # Teachers
        teacher_data = [
            ("teacher_ali",   "علي",    "حمدي",   "ali@faculty.dz",    dept_cs),
            ("teacher_sara",  "سارة",   "قاسم",   "sara@faculty.dz",   dept_cs),
            ("teacher_omar",  "عمر",    "بلال",   "omar@faculty.dz",   dept_math),
            ("teacher_nadia", "نادية",  "سعدي",   "nadia@faculty.dz",  dept_math),
        ]
        self.teachers = []
        for username, fn, ln, email, dept in teacher_data:
            u, _ = CustomUser.objects.get_or_create(
                username=username,
                defaults=dict(first_name=fn, last_name=ln,
                              email=email, role=Role.TEACHER),
            )
            u.set_password("pass1234"); u.save()
            TeacherProfile.objects.get_or_create(user=u, defaults={"department": dept})
            self.teachers.append(u)

        # Levels  CS: L1(no spec), L2(no spec), L3(has spec), M1(has spec), M2(has spec)
        self.l1_cs, _ = Level.objects.get_or_create(
            department=dept_cs, code="L1",
            defaults={"cycle": Cycle.LICENCE, "has_specialties": False, "order": 1},
        )
        self.l2_cs, _ = Level.objects.get_or_create(
            department=dept_cs, code="L2",
            defaults={"cycle": Cycle.LICENCE, "has_specialties": False, "order": 2},
        )
        self.l3_cs, _ = Level.objects.get_or_create(
            department=dept_cs, code="L3",
            defaults={"cycle": Cycle.LICENCE, "has_specialties": True, "order": 3},
        )
        self.m1_cs, _ = Level.objects.get_or_create(
            department=dept_cs, code="M1",
            defaults={"cycle": Cycle.MASTER, "has_specialties": True, "order": 4},
        )
        self.m2_cs, _ = Level.objects.get_or_create(
            department=dept_cs, code="M2",
            defaults={"cycle": Cycle.MASTER, "has_specialties": True, "order": 5},
        )

        # Math levels
        self.l1_math, _ = Level.objects.get_or_create(
            department=dept_math, code="L1",
            defaults={"cycle": Cycle.LICENCE, "has_specialties": False, "order": 1},
        )
        self.l2_math, _ = Level.objects.get_or_create(
            department=dept_math, code="L2",
            defaults={"cycle": Cycle.LICENCE, "has_specialties": False, "order": 2},
        )

        # Specialties
        self.spec_isil, _ = Specialty.objects.get_or_create(
            department=dept_cs, name="ISIL",
        )
        self.spec_isil.levels.set([self.l3_cs])

        self.spec_si, _ = Specialty.objects.get_or_create(
            department=dept_cs, name="SI",
        )
        self.spec_si.levels.set([self.l3_cs])

        self.spec_sym, _ = Specialty.objects.get_or_create(
            department=dept_cs, name="SYM",
        )
        self.spec_sym.levels.set([self.m1_cs, self.m2_cs])

        self.spec_rsx, _ = Specialty.objects.get_or_create(
            department=dept_cs, name="RSX",
        )
        self.spec_rsx.levels.set([self.m1_cs, self.m2_cs])

        # Section Heads