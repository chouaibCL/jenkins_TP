from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from django.utils import timezone
from datetime import date, timedelta
from apps.accounts.models import Role
from apps.academics.models import Course, Enrollment, Level, Specialty, Department
from apps.scheduling.models import Session, Timetable, Classroom
from apps.attendance.models import AttendanceRecord, AttendanceStatus, TeacherPunctualityLog, PunctualityStatus

User = get_user_model()

class Command(BaseCommand):
    help = 'Seed attendance data for testing justifications'

    def handle(self, *args, **options):
        self.stdout.write(self.style.SUCCESS('=' * 50))
        self.stdout.write(self.style.SUCCESS('Seeding attendance data...'))
        self.stdout.write(self.style.SUCCESS('=' * 50))
        
        # Get or create department
        dept, _ = Department.objects.get_or_create(
            name="Informatique",
            defaults={"code": "INFO"}
        )
        self.stdout.write(f'✓ Department: {dept.name}')
        
        # Get or create level
        level, _ = Level.objects.get_or_create(
            name="1ère Année Licence",
            defaults={"department": dept, "year": 1}
        )
        self.stdout.write(f'✓ Level: {level.name}')
        
        # Get or create specialty
        specialty, _ = Specialty.objects.get_or_create(
            name="Informatique",
            defaults={"department": dept, "level": level}
        )
        self.stdout.write(f'✓ Specialty: {specialty.name}')
        
        # Create student if doesn't exist
        student, created = User.objects.get_or_create(
            username="menai.maram.2023",
            defaults={
                "email": "maram.menai@univ-tebessa.dz",
                "first_name": "Maram",
                "last_name": "Menai",
                "role": Role.STUDENT,
            }
        )
        student.set_password("test123")
        student.save()
        
        # Update student profile with department/level/specialty
        profile = student.student_profile
        profile.department = dept
        profile.level = level
        profile.specialty = specialty
        profile.save()
        
        self.stdout.write(f'✓ Student: {student.username} ({student.get_full_name()})')
        
        # Create teacher if doesn't exist
        teacher, created = User.objects.get_or_create(
            username="h.slimi.fet",
            defaults={
                "email": "h.slimi@univ-tebessa.dz", 
                "first_name": "H.",
                "last_name": "Slimi",
                "role": Role.TEACHER,
            }
        )
        teacher.set_password("test123")
        teacher.save()
        self.stdout.write(f'✓ Teacher: {teacher.username} ({teacher.get_full_name()})')
        
        # Create course (without code or coefficient fields)
        course, created = Course.objects.get_or_create(
            name="Algorithmique et Programmation",
            defaults={
                "department": dept,
                "level": level,
                "specialty": specialty,
            }
        )
        self.stdout.write(f'✓ Course: {course.name}')
        
        # Create classroom
        classroom, created = Classroom.objects.get_or_create(
            name="Amphi A",
            defaults={
                "capacity": 150,
                "building": "Main Building",
            }
        )
        self.stdout.write(f'✓ Classroom: {classroom.name}')
        
        # Enroll student
        enrollment, created = Enrollment.objects.get_or_create(
            student=student,
            course=course,
            defaults={
                "is_active": True,
                "enrollment_date": date(2025, 9, 1),
            }
        )
        self.stdout.write(f'✓ Student enrolled in {course.name}')
        
        # Create session dates for May 2026
        session_dates = [
            date(2026, 5, 4),   # Monday
            date(2026, 5, 6),   # Wednesday
            date(2026, 5, 11),  # Monday
            date(2026, 5, 13),  # Wednesday
            date(2026, 5, 18),  # Monday
        ]
        
        self.stdout.write(self.style.SUCCESS('\nCreating sessions and attendance records...'))
        
        absences_created = 0
        for i, session_date in enumerate(session_dates, 1):
            # Create timetable
            timetable, created = Timetable.objects.get_or_create(
                course=course,
                session_date=session_date,
                start_time="08:00",
                end_time="09:30",
                defaults={
                    "session_type": "TD",
                    "teacher": teacher,
                    "classroom": classroom,
                }
            )
            
            # Create session
            session, created = Session.objects.get_or_create(
                timetable=timetable,
                defaults={"attendance_submitted": False}
            )
            
            # Create absence record for student
            record, created = AttendanceRecord.objects.get_or_create(
                student=student,
                session=session,
                defaults={
                    "date": session_date,
                    "status": AttendanceStatus.ABSENT,
                }
            )
            
            if created:
                absences_created += 1
                self.stdout.write(self.style.SUCCESS(f'  ✓ Absence {i}: {session_date} - {course.name}'))
            else:
                self.stdout.write(f'  ℹ Absence {i}: {session_date} already exists')
        
        self.stdout.write(self.style.SUCCESS(f'\n✓ Created {absences_created} student absences'))
        
        # Create teacher punctuality logs
        self.stdout.write(self.style.SUCCESS('\nCreating teacher punctuality logs...'))
        
        teacher_logs_data = [
            {"date": date(2026, 5, 6), "status": PunctualityStatus.ABSENT, "reason": "Medical appointment"},
            {"date": date(2026, 5, 13), "status": PunctualityStatus.LATE, "reason": "Traffic accident on highway"},
            {"date": date(2026, 5, 20), "status": PunctualityStatus.ABSENT, "reason": "Family emergency"},
        ]
        
        logs_created = 0
        for log_data in teacher_logs_data:
            # Find session for this date if exists
            session_for_date = None
            try:
                timetable = Timetable.objects.filter(course=course, session_date=log_data["date"]).first()
                if timetable:
                    session_for_date = Session.objects.filter(timetable=timetable).first()
            except:
                pass
            
            log, created = TeacherPunctualityLog.objects.get_or_create(
                teacher=teacher,
                date=log_data["date"],
                defaults={
                    "session": session_for_date,
                    "status": log_data["status"],
                    "reason": log_data["reason"],
                    "teacher_notified": False,
                }
            )
            
            if created:
                logs_created += 1
                self.stdout.write(self.style.SUCCESS(f'  ✓ Teacher {log_data["status"]}: {log_data["date"]}'))
            else:
                self.stdout.write(f'  ℹ Teacher log for {log_data["date"]} already exists')
        
        self.stdout.write(self.style.SUCCESS(f'\n✓ Created {logs_created} teacher logs'))
        
        # Summary
        self.stdout.write(self.style.SUCCESS('\n' + '=' * 50))
        self.stdout.write(self.style.SUCCESS('✅ SEED DATA CREATED SUCCESSFULLY!'))
        self.stdout.write(self.style.SUCCESS('=' * 50))
        self.stdout.write(f'\n📊 Student: {student.get_full_name()}')
        self.stdout.write(f'   Username: {student.username}')
        self.stdout.write(f'   Password: test123')
        self.stdout.write(f'   Absences: {absences_created}')
        self.stdout.write(f'\n👨‍🏫 Teacher: {teacher.get_full_name()}')
        self.stdout.write(f'   Username: {teacher.username}')
        self.stdout.write(f'   Password: test123')
        self.stdout.write(f'   Punctuality logs: {logs_created}')
        self.stdout.write(f'\n📝 Next steps:')
        self.stdout.write(f'   1. Login as student at /accounts/login/')
        self.stdout.write(f'   2. Go to "My Justifications" to see absences')
        self.stdout.write(f'   3. Submit justifications for absences')
        self.stdout.write(f'   4. Login as department head/admin to review')
        self.stdout.write(f'   5. Go to "Justification Queue" to approve/reject')