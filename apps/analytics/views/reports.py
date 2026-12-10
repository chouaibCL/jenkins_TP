# apps/analytics/views/reports.py
import logging
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from django.http import HttpResponse
from django.db.models import Q, Count, Sum
import csv
from datetime import date, timedelta

from apps.attendance.models import AttendanceRecord, AttendanceStatus
from apps.academics.models import Course, Enrollment
from apps.accounts.models import CustomUser, Role

logger = logging.getLogger(__name__)


def _enforce_dept_head_department_id(user, requested_department_id):
    """
    For DEPT_HEAD: always use their own department_id (prevents cross-dept access).
    For others: use whatever was requested.
    """
    if getattr(user, 'role', None) == Role.DEPT_HEAD:
        try:
            dept = user.headed_department
            return str(dept.pk) if dept else '__none__'
        except Exception:
            return '__none__'
    return requested_department_id



class AttendanceReportAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            department_id = _enforce_dept_head_department_id(
                request.user, request.query_params.get('department')
            )
            start_date_str = request.query_params.get('start_date')
            end_date_str = request.query_params.get('end_date')
            
            start_date = date.fromisoformat(start_date_str) if start_date_str else date.today() - timedelta(days=30)
            end_date = date.fromisoformat(end_date_str) if end_date_str else date.today()
            
            records = AttendanceRecord.objects.filter(
                date__gte=start_date,
                date__lte=end_date
            ).select_related('student', 'session__timetable__course')
            
            if department_id:
                records = records.filter(student__student_profile__department_id=department_id)
            
            # Calculate totals
            total_students = records.values('student').distinct().count()
            total_sessions = records.values('session').distinct().count()
            total_records = records.count()
            total_present = records.filter(status=AttendanceStatus.PRESENT).count()
            total_absent = records.filter(status=AttendanceStatus.ABSENT).count()
            # Use the full record count as denominator so that adding new statuses
            # in the future won't silently inflate the rate.
            overall_rate = round((total_present / total_records) * 100) if total_records > 0 else 0
            
            # Get data for export
            report_data = []
            for record in records[:1000]:
                report_data.append({
                    'student': record.student.get_full_name(),
                    # student_id lives on StudentProfile, not on CustomUser directly.
                    'student_id': getattr(
                        getattr(record.student, 'student_profile', None),
                        'student_id',
                        '',
                    ) or '',
                    'course': record.session.timetable.course.name,
                    'date': record.date.strftime('%Y-%m-%d'),
                    'status': record.status
                })
            
            format_type = request.query_params.get('format', 'json')
            
            if format_type == 'csv':
                response = HttpResponse(content_type='text/csv')
                response['Content-Disposition'] = 'attachment; filename="attendance_report.csv"'
                writer = csv.writer(response)
                writer.writerow(['Student', 'Student ID', 'Course', 'Date', 'Status'])
                for data in report_data:
                    writer.writerow([data['student'], data['student_id'], data['course'], data['date'], data['status']])
                return response
            
            return Response({
                'summary': {
                    'total_students': total_students,
                    'total_sessions': total_sessions,
                    'total_present': total_present,
                    'total_absent': total_absent,
                    'overall_rate': overall_rate
                },
                'records': report_data[:100]
            })
        except Exception as e:
            logger.error(f"AttendanceReportAPIView error: {e}")
            return Response({
                'summary': {},
                'records': []
            })


class CoursePerformanceReportAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            department_id = _enforce_dept_head_department_id(
                request.user, request.query_params.get('department')
            )
            
            courses = Course.objects.all()
            
            if department_id:
                courses = courses.filter(
                    Q(specialty__department_id=department_id) | 
                    Q(level__department_id=department_id)
                )
            
            report_data = []
            for course in courses:
                records = AttendanceRecord.objects.filter(
                    session__timetable__course=course
                )
                total = records.count()
                if total > 0:
                    present = records.filter(status=AttendanceStatus.PRESENT).count()
                    attendance_rate = round((present / total) * 100)
                    
                    report_data.append({
                        'course': course.name,
                        'total_sessions': records.values('session').distinct().count(),
                        'total_students': records.values('student').distinct().count(),
                        'attendance_rate': attendance_rate,
                        'present_count': present,
                        'absent_count': total - present
                    })
            
            report_data.sort(key=lambda x: x['attendance_rate'])
            
            format_type = request.query_params.get('format', 'json')
            
            if format_type == 'csv':
                response = HttpResponse(content_type='text/csv')
                response['Content-Disposition'] = 'attachment; filename="course_performance.csv"'
                writer = csv.writer(response)
                writer.writerow(['Course', 'Total Sessions', 'Total Students', 'Attendance Rate', 'Present', 'Absent'])
                for data in report_data:
                    writer.writerow([data['course'], data['total_sessions'], data['total_students'], 
                                   f"{data['attendance_rate']}%", data['present_count'], data['absent_count']])
                return response
            
            return Response(report_data)
        except Exception as e:
            logger.error(f"CoursePerformanceReportAPIView error: {e}")
            return Response([])