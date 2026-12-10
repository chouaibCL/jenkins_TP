from django.apps import AppConfig

class AcademicsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.academics'
    label = 'academics'

    def ready(self):
        import apps.academics.signals  # noqa: F401  — registers signal handlers

