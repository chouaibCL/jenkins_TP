# academics/signals.py
#
# Connects the StudentProfile post_save signal to the enrollment service.
# Registered in AcademicsConfig.ready() — never import this module directly.

from django.db.models.signals import post_save
from django.dispatch import receiver


@receiver(post_save, sender="accounts.StudentProfile")
def on_student_profile_save(sender, instance, created, **kwargs):
    """
    Auto-enroll the student in all courses for their track whenever their
    profile is saved (create or update).  The service is idempotent —
    bulk_create with ignore_conflicts=True means re-saves are always safe.
    """
    from .services import enroll_student_in_track
    enroll_student_in_track(instance)
