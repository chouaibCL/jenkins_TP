# apps/attendance/views_student_attendance.py
#
# Teacher-facing "Student Attendance" page.
#
# CHANGES (Read-Only Conversion):
#   - StudentAttendanceMarkView renamed to StudentAttendanceReadOnlyView
#   - POST method removed entirely — GET only
#   - AbsenceWeight import kept only for counting; no choices exposed to template
#   - _get_absence_map returns total count per student (not list of records)
#   - Template swapped to student_attendance_readonly.html
#   - Graceful handling if ManualAbsenceRecord table doesn't exist (shows 0)
#
# Flow (unchanged):
#   1. List Attendance      → landing (select a course)
#   2. Select Course        → filtered to the logged-in teacher only
#   3. Select Section       → sections for that course's level/specialty
#   4. Select Group         → groups within the chosen section
#   5. List Students (READ-ONLY) → students in that group, absence totals only

from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import OperationalError, ProgrammingError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views import View
from django.views.generic import TemplateView

from apps.academics.models import Course, Enrollment, Group, Section
from apps.accounts.models import CustomUser

from apps.attendance.models import ManualAbsenceRecord


# ---------------------------------------------------------------------------
# Mixins
# ---------------------------------------------------------------------------

class TeacherRequiredMixin(LoginRequiredMixin):
    """Restrict access to users with role=TEACHER."""

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return self.handle_no_permission()
        if not getattr(request.user, "is_teacher", False):
            from django.core.exceptions import PermissionDenied
            raise PermissionDenied
        return super().dispatch(request, *args, **kwargs)



# ---------------------------------------------------------------------------
# Helper: fetch a course the teacher is allowed to access
# (owner OR has TD/TP timetable entries for it)
# ---------------------------------------------------------------------------

def _get_course_for_teacher(course_id, teacher):
    """
    Return the Course if the teacher is allowed to access it:
      - they are the course owner, OR
      - they have at least one TD/TP timetable entry for the course.
    Raises Http404 if not found or not allowed.
    """
    from django.http import Http404
    from apps.scheduling.models import Timetable
    from django.db.models import Q

    try:
        course = Course.objects.select_related("level", "specialty").get(pk=course_id)
    except Course.DoesNotExist:
        raise Http404

    is_owner = course.teacher_id == teacher.pk
    has_timetable = Timetable.objects.filter(
        course=course,
        teacher=teacher,
    ).exists()

    if not (is_owner or has_timetable):
        raise Http404

    return course


# ---------------------------------------------------------------------------
# 1. Main landing — course selector (unchanged)
# ---------------------------------------------------------------------------

class StudentAttendanceLandingView(TeacherRequiredMixin, TemplateView):
    """
    Landing page: shows all courses the logged-in teacher is involved in.

    This includes:
      - Courses where the teacher is the course owner (Course.teacher)
      - Courses where the teacher has TD/TP timetable entries
        (i.e. they teach TD/TP for a course owned by another teacher)
    """
    template_name = "attendance/student_attendance/landing.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        teacher = self.request.user

        from apps.scheduling.models import Timetable
        from django.db.models import Q

        # Course IDs where this teacher has any timetable entry
        timetable_course_ids = (
            Timetable.objects
            .filter(teacher=teacher)
            .values_list("course_id", flat=True)
            .distinct()
        )

        courses = (
            Course.objects
            .filter(
                Q(teacher=teacher) | Q(pk__in=timetable_course_ids)
            )
            .select_related("level", "specialty")
            .distinct()
            .order_by("level__order", "semester", "name")
        )
        ctx["courses"] = courses
        return ctx


# ---------------------------------------------------------------------------
# 2. Section selector — for a given course (unchanged)
# ---------------------------------------------------------------------------

class StudentAttendanceSectionView(TeacherRequiredMixin, TemplateView):
    """
    Shows sections belonging to the course's level/specialty.
    The teacher picks a section to see its groups.
    """
    template_name = "attendance/student_attendance/section_select.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        from apps.scheduling.models import Timetable
        teacher = self.request.user
        course = _get_course_for_teacher(self.kwargs["course_id"], teacher)

        # If teacher owns the course, show all sections for the level/specialty.
        # If teacher only has timetable entries for this course (not owner),
        # restrict to sections they actually teach.
        is_owner = course.teacher_id == teacher.pk
        if is_owner:
            sections = Section.objects.filter(level=course.level).order_by("name")
            if course.specialty_id:
                sections = sections.filter(specialty=course.specialty)
        else:
            # Get section IDs from the teacher's timetable entries for this course
            section_ids = (
                Timetable.objects
                .filter(teacher=teacher, course=course)
                .exclude(section=None)
                .values_list("section_id", flat=True)
                .distinct()
            )
            sections = Section.objects.filter(pk__in=section_ids).order_by("name")

        ctx["course"] = course
        ctx["sections"] = sections
        return ctx


# ---------------------------------------------------------------------------
# 3. Group selector — for a given course + section (unchanged)
# ---------------------------------------------------------------------------

class StudentAttendanceGroupView(TeacherRequiredMixin, TemplateView):
    """
    Shows the groups within the selected section.
    """
    template_name = "attendance/student_attendance/group_select.html"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        from apps.scheduling.models import Timetable
        teacher = self.request.user
        course = _get_course_for_teacher(self.kwargs["course_id"], teacher)
        section = get_object_or_404(
            Section, pk=self.kwargs["section_id"], level=course.level
        )

        # If teacher owns the course, show all groups in the section.
        # Otherwise, restrict to groups they actually have timetable entries for.
        is_owner = course.teacher_id == teacher.pk
        if is_owner:
            groups = section.groups.order_by("name")
        else:
            group_ids = (
                Timetable.objects
                .filter(teacher=teacher, course=course, section=section)
                .exclude(group=None)
                .values_list("group_id", flat=True)
                .distinct()
            )
            from apps.academics.models import Group
            groups = Group.objects.filter(pk__in=group_ids).order_by("name")

        ctx["course"] = course
        ctx["section"] = section
        ctx["groups"] = groups
        return ctx


# ---------------------------------------------------------------------------
# 4. READ-ONLY student list  (was: StudentAttendanceMarkView)
# ---------------------------------------------------------------------------

class StudentAttendanceReadOnlyView(TeacherRequiredMixin, View):
    """
    GET-only view that lists students in the selected group along with
    their total absence count.  No forms, no POST, no data modification.
    """
    template_name = "attendance/student_attendance_readonly.html"

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _get_course_section_group(self, course_id, section_id, group_id, teacher):
        course  = _get_course_for_teacher(course_id, teacher)
        section = get_object_or_404(Section, pk=section_id, level=course.level)
        group   = get_object_or_404(Group, pk=group_id, section=section)
        return course, section, group

    def _get_students(self, course, group):
        """
        Return students who are:
          - enrolled in the course (active enrollment)
          - assigned to this group (via their StudentProfile)

        Uses select_related + prefetch_related for efficiency.
        """
        enrolled_ids = (
            Enrollment.objects
            .filter(course=course, is_active=True)
            .values_list("student_id", flat=True)
        )
        students = (
            CustomUser.objects
            .filter(
                pk__in=enrolled_ids,
                student_profile__group=group,
            )
            .select_related("student_profile")
            .order_by("last_name", "first_name")
        )
        return students

    def _get_absence_counts(self, students, course):
        """
        Returns {student_id: {"total": int, "td": int, "tp": int}} —
        real absence counts from AttendanceRecord, broken down by session type.

        Queries the actual AttendanceRecord table (status=ABSENT) so the
        numbers match what every other attendance page shows.
        """
        from apps.attendance.models import AttendanceRecord, AttendanceStatus
        from django.db.models import Count, Q

        student_ids = [s.pk for s in students]
        if not student_ids:
            return {}

        rows = (
            AttendanceRecord.objects
            .filter(
                student_id__in=student_ids,
                session__timetable__course=course,
                status=AttendanceStatus.ABSENT,
            )
            .values("student_id")
            .annotate(
                total=Count("id"),
                td=Count("id", filter=Q(session__timetable__session_type="TD")),
                tp=Count("id", filter=Q(session__timetable__session_type="TP")),
            )
        )

        counts = {}
        for row in rows:
            counts[row["student_id"]] = {
                "total": row["total"],
                "td":    row["td"],
                "tp":    row["tp"],
            }
        return counts

    # ------------------------------------------------------------------
    # GET — read-only, no POST method defined
    # ------------------------------------------------------------------

    def get(self, request, course_id, section_id, group_id):
        course, section, group = self._get_course_section_group(
            course_id, section_id, group_id, request.user
        )
        students      = self._get_students(course, group)
        absence_counts = self._get_absence_counts(students, course)

        student_rows = [
            {
                "student":         student,
                "matricule":       getattr(getattr(student, "student_profile", None), "matricule", "—"),
                "total_absences":  absence_counts.get(student.pk, {}).get("total", 0),
                "td_absences":     absence_counts.get(student.pk, {}).get("td", 0),
                "tp_absences":     absence_counts.get(student.pk, {}).get("tp", 0),
            }
            for student in students
        ]

        context = {
            "course":       course,
            "section":      section,
            "group":        group,
            "student_rows": student_rows,
        }
        return render(request, self.template_name, context)


# ---------------------------------------------------------------------------
# AJAX helpers — unchanged, read-only by nature
# ---------------------------------------------------------------------------

class StudentAttendanceSectionsAPIView(TeacherRequiredMixin, View):
    """Returns JSON list of sections for a teacher's course."""

    def get(self, request, course_id):
        course = _get_course_for_teacher(course_id, request.user)
        sections_qs = Section.objects.filter(level=course.level).order_by("name")
        if course.specialty_id:
            sections_qs = sections_qs.filter(specialty=course.specialty)

        data = [{"id": s.pk, "name": str(s)} for s in sections_qs]
        return JsonResponse({"sections": data})


class StudentAttendanceGroupsAPIView(TeacherRequiredMixin, View):
    """Returns JSON list of groups for a section."""

    def get(self, request, section_id):
        section = get_object_or_404(Section, pk=section_id)
        groups = section.groups.order_by("name")
        data = [{"id": g.pk, "name": str(g)} for g in groups]
        return JsonResponse({"groups": data})


class StudentAbsenceDetailAPIView(TeacherRequiredMixin, View):
    """
    GET /api/attendance/students/<student_id>/course/<course_id>/absence-detail/

    Returns the absence history for a specific student in a specific course,
    including the date and justification status (Justified/Unjustified).

    The teacher can see this information but cannot approve/reject justifications
    or access uploaded documents.

    Used by the teacher's student-list page when clicking on the absence count.
    """

    def get(self, request, student_id, course_id):
        student = get_object_or_404(CustomUser, pk=student_id)
        course = _get_course_for_teacher(course_id, request.user)

        from apps.attendance import services
        detail = services.get_student_absence_detail_for_course(student, course)

        return JsonResponse({
            "student_id": student.pk,
            "student_name": student.get_full_name() or student.username,
            "course_id": course.pk,
            "course_name": course.name,
            "absences": detail,
        })