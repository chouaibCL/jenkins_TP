# apps/analytics/views/charts_api.py
import logging
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from django.shortcuts import get_object_or_404
from django.db.models import Count, Q, Avg, F
from django.db.models.functions import TruncDate
from datetime import date, timedelta
from collections import defaultdict

from apps.attendance.models import AttendanceRecord, AttendanceStatus
from apps.academics.models import Course, Enrollment
from apps.accounts.models import CustomUser, Role, Department, StudentProfile
from apps.scheduling.models import Session, Timetable

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# TASK 4: Department Head restriction helper
# ---------------------------------------------------------------------------

def _get_dept_head_department_id(user):
    """
    If the user is a DEPT_HEAD, return their department's PK (int).
    Otherwise return None (no restriction).
    headed_department is a reverse OneToOne — NOT a Manager.
    Access it directly; catch RelatedObjectDoesNotExist if unassigned.
    """
    from apps.accounts.models import Role
    if getattr(user, 'role', None) == Role.DEPT_HEAD:
        try:
            dept = user.headed_department  # Department object, not queryset
            return dept.pk if dept else None
        except Exception:
            return None
    return None


def _enforce_dept_head_filter(user, requested_department_id):
    """
    For DEPT_HEAD users: always use their own department regardless of the
    requested param (prevents spoofing to see other departments' data).
    If dept head has no department assigned, returns '__none__' so all
    filter helpers return empty querysets rather than leaking global data.
    For Admin: use whatever was requested (or empty = all).
    Returns the department_id string to use in filter helpers.
    """
    from apps.accounts.models import Role as _Role
    if getattr(user, 'role', None) == _Role.DEPT_HEAD:
        forced = _get_dept_head_department_id(user)
        if forced is not None:
            return str(forced)
        # Dept head with no department: return a sentinel that matches nothing
        return '__none__'
    return requested_department_id


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _get_date_range(period):
    """Return (start_date, today, days_count) for the given period string."""
    today = date.today()
    if period == 'week':
        return today - timedelta(days=7), today, 8
    elif period == 'month':
        return today - timedelta(days=30), today, 31
    elif period == 'semester':
        return today - timedelta(days=120), today, 121
    return today - timedelta(days=7), today, 8


def _get_prev_date_range(period):
    """Return (prev_start, prev_end) for the previous period (for trend computation).

    The boundary is kept exclusive so the two periods never share a day.
    For each period of N days the previous window ends one day before the
    current window starts (today - N - 1) and spans the same N days.
    """
    today = date.today()
    if period == 'week':
        end   = today - timedelta(days=8)   # one day before current window starts
        start = end   - timedelta(days=6)   # 7-day window
    elif period == 'month':
        end   = today - timedelta(days=31)  # one day before current window starts
        start = end   - timedelta(days=29)  # 30-day window
    elif period == 'semester':
        end   = today - timedelta(days=121) # one day before current window starts
        start = end   - timedelta(days=119) # 120-day window
    else:
        end   = today - timedelta(days=8)
        start = end   - timedelta(days=6)
    return start, end


def _filter_records_by_student(qs, department_id, year):
    if department_id:
        try:
            dept_pk = int(department_id)
            if Department.objects.filter(id=dept_pk).exists():
                qs = qs.filter(student__student_profile__department_id=dept_pk)
            else:
                return qs.none()
        except (ValueError, TypeError):
            return qs.none()
    if year:
        try:
            qs = qs.filter(student__student_profile__year_of_study=int(year))
        except (ValueError, TypeError):
            pass
    return qs


def _filter_users(qs, department_id, year):
    if department_id:
        try:
            dept_pk = int(department_id)
            if Department.objects.filter(id=dept_pk).exists():
                qs = qs.filter(student_profile__department_id=dept_pk)
            else:
                return qs.none()
        except (ValueError, TypeError):
            return qs.none()
    if year:
        try:
            qs = qs.filter(student_profile__year_of_study=int(year))
        except (ValueError, TypeError):
            pass
    return qs


def _filter_courses(qs, department_id):
    if department_id:
        try:
            dept_pk = int(department_id)
            if Department.objects.filter(id=dept_pk).exists():
                qs = qs.filter(
                    Q(specialty__department_id=dept_pk) |
                    Q(level__department_id=dept_pk)
                )
            else:
                return qs.none()
        except (ValueError, TypeError):
            return qs.none()
    return qs


def _filter_sessions(qs, department_id):
    if department_id:
        try:
            dept_pk = int(department_id)
            if Department.objects.filter(id=dept_pk).exists():
                qs = qs.filter(
                    Q(timetable__course__specialty__department_id=dept_pk) |
                    Q(timetable__course__level__department_id=dept_pk)
                )
            else:
                return qs.none()
        except (ValueError, TypeError):
            return qs.none()
    return qs


def _compute_session_type_coverage(sessions_qs):
    """
    Break down session coverage by session type (Lectures / TD / TP).

    session_type lives on Timetable, not Session.  We use a GROUP BY query
    via values('timetable__session_type') to avoid loading every Session object.

    Returns:
      [
        {'label': 'Lectures',    'pct': 92, 'done': 87, 'total': 95},
        {'label': 'TD Sessions', 'pct': 78, 'done': 63, 'total': 81},
        {'label': 'TP Sessions', 'pct': 65, 'done': 41, 'total': 63},
      ]
    """
    TYPE_LABELS = {
        'LECTURE':   'Lectures',
        'lecture':   'Lectures',
        'CM':        'Lectures',
        'cm':        'Lectures',
        'COURS':     'Lectures',
        'cours':     'Lectures',
        'TD':        'TD Sessions',
        'td':        'TD Sessions',
        'DIRECTED':  'TD Sessions',
        'TP':        'TP Sessions',
        'tp':        'TP Sessions',
        'LAB':       'TP Sessions',
        'PRACTICAL': 'TP Sessions',
    }
    ORDER = ['Lectures', 'TD Sessions', 'TP Sessions']

    # Aggregate directly in the DB — one query, grouped by timetable__session_type
    rows = (
        sessions_qs
        .values('timetable__session_type')
        .annotate(
            total=Count('id'),
            done=Count('id', filter=Q(attendance_submitted=True)),
        )
    )

    coverage = {}
    for row in rows:
        raw   = row['timetable__session_type'] or 'Other'
        label = TYPE_LABELS.get(str(raw), str(raw))
        if label not in coverage:
            coverage[label] = {'done': 0, 'total': 0}
        coverage[label]['total'] += row['total']
        coverage[label]['done']  += row['done']

    if not coverage:
        return []

    result, seen = [], set()
    for label in ORDER:
        if label in coverage:
            d   = coverage[label]
            pct = round((d['done'] / d['total']) * 100) if d['total'] > 0 else 0
            result.append({'label': label, 'pct': pct, 'done': d['done'], 'total': d['total']})
            seen.add(label)
    for label, d in coverage.items():
        if label not in seen:
            pct = round((d['done'] / d['total']) * 100) if d['total'] > 0 else 0
            result.append({'label': label, 'pct': pct, 'done': d['done'], 'total': d['total']})

    return result


# ---------------------------------------------------------------------------
# Views
# ---------------------------------------------------------------------------

class KPIsAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            department_id = request.query_params.get('department', '')
            # TASK 4: Enforce dept head department restriction
            department_id = _enforce_dept_head_filter(request.user, department_id)
            period        = request.query_params.get('period', 'week')
            year          = request.query_params.get('year', '')
            try:
                threshold = int(request.query_params.get('threshold', 75))
            except (ValueError, TypeError):
                threshold = 75

            start_date, today, _ = _get_date_range(period)
            prev_start, prev_end = _get_prev_date_range(period)

            # ── Current period records ──────────────────────────────────
            records_qs = AttendanceRecord.objects.filter(date__gte=start_date)
            records_qs = _filter_records_by_student(records_qs, department_id, year)

            # ── Previous period records (for trends) ────────────────────
            prev_records_qs = AttendanceRecord.objects.filter(
                date__gte=prev_start, date__lte=prev_end
            )
            prev_records_qs = _filter_records_by_student(prev_records_qs, department_id, year)

            # ── Avg. Attendance rate ────────────────────────────────────
            total_records   = records_qs.count()
            present_records = records_qs.filter(status=AttendanceStatus.PRESENT).count()
            attendance_rate_val = (
                round((present_records / total_records) * 100) if total_records > 0 else 0
            )
            prev_total   = prev_records_qs.count()
            prev_present = prev_records_qs.filter(status=AttendanceStatus.PRESENT).count()
            prev_att_rate = (
                round((prev_present / prev_total) * 100) if prev_total > 0 else None
            )
            att_trend = (
                attendance_rate_val - prev_att_rate if prev_att_rate is not None else None
            )

            # ── Student list ────────────────────────────────────────────
            students_qs    = CustomUser.objects.filter(role=Role.STUDENT, is_active=True)
            students_qs    = _filter_users(students_qs, department_id, year)
            total_students = students_qs.count()

            # ── Sessions Held ────────────────────────────────────────────
            # Count sessions where attendance has been submitted, not sessions
            # that merely have at least one attendance record.  The two diverge
            # whenever a teacher hasn't submitted yet.
            sessions_held_qs = Session.objects.filter(
                attendance_submitted=True,
                timetable__session_date__gte=start_date,
                timetable__session_date__lte=today,
            )
            sessions_held_qs = _filter_sessions(sessions_held_qs, department_id)
            sessions_held = sessions_held_qs.count()

            # ── At-Risk Students ─────────────────────────────────────────
            # Aggregate per-student counts in a single query instead of N+1.
            from django.db.models import FloatField, ExpressionWrapper

            def _at_risk_count_for_qs(student_ids_qs, date_start, date_end=None):
                """Return the number of at-risk students using a single aggregation."""
                rec_filter = Q(student__in=student_ids_qs, date__gte=date_start)
                if date_end:
                    rec_filter &= Q(date__lte=date_end)
                per_student = (
                    AttendanceRecord.objects
                    .filter(rec_filter)
                    .values('student')
                    .annotate(
                        total=Count('id'),
                        present=Count('id', filter=Q(status=AttendanceStatus.PRESENT)),
                    )
                )
                count = 0
                for row in per_student:
                    if row['total'] > 0 and round((row['present'] / row['total']) * 100) < threshold:
                        count += 1
                return count

            at_risk_count      = _at_risk_count_for_qs(students_qs, start_date)
            prev_at_risk_count = _at_risk_count_for_qs(students_qs, prev_start, prev_end)

            # Show the trend whenever we have previous attendance data — even
            # if prev_at_risk_count was 0.  A jump from 0 → N is the most
            # important trend to surface.  We gate on whether any previous
            # records exist at all, not on whether anyone was at-risk.
            prev_had_records = (
                AttendanceRecord.objects
                .filter(student__in=students_qs, date__gte=prev_start, date__lte=prev_end)
                .exists()
            )
            at_risk_trend = (
                at_risk_count - prev_at_risk_count if prev_had_records else None
            )

            # ── Unrecorded Sessions ──────────────────────────────────────
            sessions_qs_all = Session.objects.filter(
                timetable__session_date__gte=start_date,
                timetable__session_date__lte=today,
            )
            sessions_qs_all = _filter_sessions(sessions_qs_all, department_id)
            if year:
                try:
                    sessions_qs_all = sessions_qs_all.filter(
                        Q(timetable__course__level__students__student_profile__year_of_study=int(year)) |
                        Q(timetable__course__specialty__levels__students__student_profile__year_of_study=int(year))
                    ).distinct()
                except (ValueError, TypeError):
                    pass
            unrecorded = sessions_qs_all.filter(attendance_submitted=False).count()

            # ── Session Coverage by Type (Lectures / TD / TP) ───────────
            coverage_stats = _compute_session_type_coverage(sessions_qs_all)
            if not coverage_stats:
                coverage_stats = [{'label': 'All Sessions', 'pct': 0, 'done': 0, 'total': 0}]

            # ── Justified Absences ───────────────────────────────────────
            # AttendanceStatus has only PRESENT / ABSENT.  "Justified" is a
            # property of an absence that has an approved AbsenceJustification,
            # not a status value on AttendanceRecord.
            from apps.attendance.models import AbsenceJustification, JustificationStatus
            total_absences = records_qs.filter(status=AttendanceStatus.ABSENT).count()
            justified_absences = (
                AbsenceJustification.objects
                .filter(
                    attendance_record__in=records_qs.filter(status=AttendanceStatus.ABSENT),
                    status=JustificationStatus.APPROVED,
                )
                .count()
            )
            justified_pct = (
                round((justified_absences / total_absences) * 100)
                if total_absences > 0 else 0
            )

            # ── Period Summary ───────────────────────────────────────────
            courses_qs       = _filter_courses(Course.objects.all(), department_id)
            active_courses    = courses_qs.count()
            dist_students     = records_qs.values('student').distinct().count()
            avg_absences      = (
                round(total_absences / dist_students, 1) if dist_students > 0 else 0
            )
            days_in_period    = max(1, (today - start_date).days)
            sessions_per_day  = round(sessions_held / days_in_period, 1)

            summary_stats = [
                {'label': 'Total Students',    'value': str(total_students)},
                {'label': 'Active Courses',     'value': str(active_courses)},
                {'label': 'Avg. Absences',      'value': str(avg_absences)},
                {'label': 'Sessions/Day',       'value': str(sessions_per_day)},
                {'label': 'Justified Absences', 'value': f"{justified_pct}%"},
            ]

            return Response({
                'attendance_rate': {
                    'value':    f"{attendance_rate_val}%",
                    'trend':    att_trend,
                    'trend_up': (att_trend >= 0) if att_trend is not None else True,
                },
                'sessions_held': {
                    'value': str(sessions_held), 'trend': None, 'trend_up': None,
                },
                'at_risk_count': {
                    'value':     str(at_risk_count),
                    'trend':     at_risk_trend,
                    'trend_up':  (at_risk_trend <= 0) if at_risk_trend is not None else True,
                    'threshold': threshold,
                },
                'unrecorded': {
                    'value': str(unrecorded), 'trend': None, 'trend_up': None,
                },
                'coverage': coverage_stats,
                'summary':  summary_stats,
            })

        except Exception as e:
            logger.error(f"KPIsAPIView error: {e}", exc_info=True)
            return Response({
                'attendance_rate': {'value': '0%',  'trend': None, 'trend_up': True},
                'sessions_held':   {'value': '0',   'trend': None, 'trend_up': None},
                'at_risk_count':   {'value': '0',   'trend': None, 'trend_up': True},
                'unrecorded':      {'value': '0',   'trend': None, 'trend_up': None},
                'coverage': [],
                'summary':  [],
            })


class AttendanceChartAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            department_id = request.query_params.get('department', '')
            # TASK 4: Enforce dept head department restriction
            department_id = _enforce_dept_head_filter(request.user, department_id)
            period        = request.query_params.get('period', 'week')
            year          = request.query_params.get('year', '')

            start_date, today, days_count = _get_date_range(period)

            records_qs = AttendanceRecord.objects.filter(date__gte=start_date)
            records_qs = _filter_records_by_student(records_qs, department_id, year)

            attendance_by_date = defaultdict(lambda: {'total': 0, 'present': 0})
            for record in records_qs.select_related('student').iterator():
                attendance_by_date[record.date]['total'] += 1
                if record.status == AttendanceStatus.PRESENT:
                    attendance_by_date[record.date]['present'] += 1

            attendance_trend = []
            for i in range(days_count):
                current_date = start_date + timedelta(days=i)
                if current_date > today:
                    break
                data    = attendance_by_date.get(current_date, {'total': 0, 'present': 0})
                total   = data['total']
                present = data['present']
                rate    = round((present / total) * 100) if total > 0 else 0
                label   = current_date.strftime('%d/%m')
                attendance_trend.append({
                    'date':        label,
                    'short_label': label,
                    'show_label':  days_count <= 14 or i % max(1, days_count // 10) == 0,
                    'rate':        rate,
                    'present':     present,
                    'total':       total,
                })

            courses_qs        = _filter_courses(Course.objects.all(), department_id)
            absence_by_course = []
            for course in courses_qs:
                course_records = AttendanceRecord.objects.filter(
                    session__timetable__course=course,
                    date__gte=start_date,
                )
                if year:
                    try:
                        course_records = course_records.filter(
                            student__student_profile__year_of_study=int(year)
                        )
                    except (ValueError, TypeError):
                        pass
                total = course_records.count()
                if total > 0:
                    absent       = course_records.filter(status=AttendanceStatus.ABSENT).count()
                    absence_rate = round((absent / total) * 100)
                    absence_by_course.append({
                        'id':           course.id,
                        'name':         course.name[:30],
                        'absence_rate': absence_rate,
                    })

            absence_by_course.sort(key=lambda x: -x['absence_rate'])

            return Response({
                'attendance_trend':  attendance_trend,
                'absence_by_course': absence_by_course[:8],
            })

        except Exception as e:
            logger.error(f"AttendanceChartAPIView error: {e}", exc_info=True)
            return Response({'attendance_trend': [], 'absence_by_course': []})


class AtRiskChartAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            department_id = request.query_params.get('department', '')
            # TASK 4: Enforce dept head department restriction
            department_id = _enforce_dept_head_filter(request.user, department_id)
            year          = request.query_params.get('year', '')
            period        = request.query_params.get('period', 'week')
            threshold     = int(request.query_params.get('threshold', 75))

            start_date, today, _ = _get_date_range(period)

            students = CustomUser.objects.filter(role=Role.STUDENT, is_active=True)
            students = _filter_users(students, department_id, year)

            # ── Step 1: aggregate overall attendance per student in one query ──
            per_student_totals = (
                AttendanceRecord.objects
                .filter(student__in=students, date__gte=start_date)
                .values('student')
                .annotate(
                    total=Count('id'),
                    present=Count('id', filter=Q(status=AttendanceStatus.PRESENT)),
                )
            )

            # Build a dict of student_id → {total, present, rate} for at-risk students only
            at_risk_map = {}
            for row in per_student_totals:
                if row['total'] == 0:
                    continue
                rate = round((row['present'] / row['total']) * 100)
                if rate < threshold:
                    at_risk_map[row['student']] = {
                        'total':   row['total'],
                        'present': row['present'],
                        'rate':    rate,
                    }

            if not at_risk_map:
                return Response([])

            # ── Step 2: find worst-performing course per at-risk student — one query ──
            per_student_course = (
                AttendanceRecord.objects
                .filter(student__in=list(at_risk_map.keys()), date__gte=start_date)
                .values('student', 'session__timetable__course', 'session__timetable__course__name')
                .annotate(
                    c_total=Count('id'),
                    c_present=Count('id', filter=Q(status=AttendanceStatus.PRESENT)),
                )
            )

            worst_course_map = {}  # student_id → {course_id, course_name, rate}
            for row in per_student_course:
                sid        = row['student']
                c_total    = row['c_total']
                c_present  = row['c_present']
                course_id  = row['session__timetable__course']
                course_name = row['session__timetable__course__name'] or 'N/A'
                if c_total == 0:
                    continue
                c_rate = round((c_present / c_total) * 100)
                if sid not in worst_course_map or c_rate < worst_course_map[sid]['rate']:
                    worst_course_map[sid] = {
                        'course_id':   course_id,
                        'course_name': course_name,
                        'rate':        c_rate,
                    }

            # ── Step 3: fetch user + profile data for at-risk students only ──
            at_risk_users = (
                students
                .filter(id__in=list(at_risk_map.keys()))
                .select_related('student_profile', 'student_profile__group', 'student_profile__section')
            )

            at_risk_data = []
            for student in at_risk_users:
                sid  = student.id
                agg  = at_risk_map[sid]
                wc   = worst_course_map.get(sid, {})

                try:
                    profile        = student.student_profile
                    student_id_val = profile.student_id or ''
                    if profile.group:
                        group_label = profile.group.name
                    elif profile.section:
                        group_label = profile.section.name
                    else:
                        group_label = '—'
                except Exception:
                    student_id_val = ''
                    group_label    = '—'

                initials = (
                    (student.first_name[0] if student.first_name else '') +
                    (student.last_name[0]  if student.last_name  else '')
                ).upper()

                at_risk_data.append({
                    'id':             sid,
                    'full_name':      student.get_full_name(),
                    'student_id':     student_id_val,
                    'initials':       initials,
                    'absences':       agg['total'] - agg['present'],
                    'total_sessions': agg['total'],
                    'rate':           agg['rate'],
                    'course_name':    wc.get('course_name', 'N/A'),
                    'group':          group_label,
                    'course_id':      wc.get('course_id'),
                })

            at_risk_data.sort(key=lambda x: x['rate'])
            return Response(at_risk_data[:20])

        except Exception as e:
            logger.error(f"AtRiskChartAPIView error: {e}", exc_info=True)
            return Response([])


class TeacherPunctualityChartAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        try:
            from apps.attendance.models import TeacherPunctualityLog

            department_id = request.query_params.get('department', '')
            # TASK 4: Enforce dept head department restriction
            department_id = _enforce_dept_head_filter(request.user, department_id)
            logs = TeacherPunctualityLog.objects.all()
            if department_id:
                logs = logs.filter(teacher__teacher_profile__department_id=department_id)

            months = ['Jan','Feb','Mar','Apr','May','Jun',
                      'Jul','Aug','Sep','Oct','Nov','Dec']
            punctuality_data = []
            for idx, month in enumerate(months, 1):
                month_logs = logs.filter(date__month=idx)
                total = month_logs.count()
                late  = month_logs.filter(status='LATE').count()
                rate  = round(((total - late) / total) * 100) if total > 0 else 100
                punctuality_data.append({'month': month, 'rate': rate, 'total': total, 'late': late})
            return Response(punctuality_data)

        except Exception as e:
            logger.error(f"TeacherPunctualityChartAPIView error: {e}", exc_info=True)
            return Response([])


class WeeklyAttendanceStatsAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, teacher_id):
        try:
            teacher    = get_object_or_404(CustomUser, pk=teacher_id)
            today      = date.today()
            week_start = today - timedelta(days=today.weekday())
            week_end   = week_start + timedelta(days=6)
            day_names  = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

            # Bulk query 1: attendance record counts per date — one query.
            from django.db.models import Count, Q
            record_rows = (
                AttendanceRecord.objects
                .filter(
                    session__timetable__teacher=teacher,
                    session__timetable__session_date__gte=week_start,
                    session__timetable__session_date__lte=week_end,
                )
                .values('session__timetable__session_date')
                .annotate(
                    total=Count('id'),
                    present=Count('id', filter=Q(status=AttendanceStatus.PRESENT)),
                )
            )
            records_by_date = {
                row['session__timetable__session_date']: row
                for row in record_rows
            }

            # Bulk query 2: session counts per date — one query.
            session_counts_by_date = dict(
                Session.objects
                .filter(
                    timetable__teacher=teacher,
                    timetable__session_date__gte=week_start,
                    timetable__session_date__lte=week_end,
                )
                .values('timetable__session_date')
                .annotate(cnt=Count('id'))
                .values_list('timetable__session_date', 'cnt')
            )

            result = []
            for i in range(7):
                current_date = week_start + timedelta(days=i)
                row = records_by_date.get(current_date)
                total_records   = row['total']   if row else 0
                present_records = row['present'] if row else 0
                rate = round((present_records / total_records) * 100) if total_records > 0 else 0
                result.append({
                    'day':            day_names[i],
                    'rate':           rate,
                    'is_today':       current_date == today,
                    'total_sessions': session_counts_by_date.get(current_date, 0),
                })
            return Response(result)

        except Exception as e:
            logger.error(f"WeeklyAttendanceStatsAPIView error: {e}", exc_info=True)
            return Response([])