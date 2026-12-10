# App: ingestion
# Responsibilities: tracking data-ingestion runs (FET XML timetables and
# Excel student rosters). Each ImportRun is one upload — a row exists from
# the moment a file is parsed for preview, and is later either committed
# (DB rows applied) or cancelled. The summary_json field carries the full
# preview report so commit can replay the exact same diff that the operator
# saw and approved.

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


class ImportKind(models.TextChoices):
    FET_TIMETABLE   = "FET_TIMETABLE",   _("FET timetable XML")
    STUDENT_ROSTER  = "STUDENT_ROSTER",  _("Student roster Excel")
    EMPLOYEE_ROSTER = "EMPLOYEE_ROSTER", _("Employee roster Excel")


class ImportStatus(models.TextChoices):
    PENDING_REVIEW = "PENDING_REVIEW", _("Pending review")
    COMMITTED      = "COMMITTED",      _("Committed")
    FAILED         = "FAILED",         _("Failed")
    CANCELLED      = "CANCELLED",      _("Cancelled")


class ImportRun(models.Model):
    """
    Audit row for one upload.

    The lifecycle is:
      1. Operator uploads → row created with status=PENDING_REVIEW and the
         full preview report stored in ``summary_json``.
      2. Operator confirms → status flips to COMMITTED, ``committed_at`` is
         set, and the actual DB writes happen inside the same transaction.
      3. Operator cancels or closes the page → status remains
         PENDING_REVIEW; a separate cleanup job (or manual admin action)
         can move stale rows to CANCELLED.
    """

    uploader     = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="ingestion_runs",
    )
    kind         = models.CharField(max_length=20, choices=ImportKind.choices)
    status       = models.CharField(
        max_length=20,
        choices=ImportStatus.choices,
        default=ImportStatus.PENDING_REVIEW,
    )
    source_file  = models.FileField(upload_to="ingestion/%Y/%m/")
    # Operator-supplied parameters (e.g. semester_start, n_weeks for FET;
    # level/specialty/department for student rosters). Free-form on purpose.
    params_json  = models.JSONField(default=dict, blank=True)
    # Preview/commit report. Same shape returned to the UI; storing it
    # makes commit deterministic (commit re-runs the same diff) and gives
    # us an audit trail of what was actually applied.
    summary_json = models.JSONField(default=dict, blank=True)
    error_message = models.TextField(blank=True)
    created_at   = models.DateTimeField(auto_now_add=True)
    committed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"ImportRun #{self.pk} {self.kind} ({self.status})"
