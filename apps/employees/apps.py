# apps/employees/apps.py
from django.apps import AppConfig


class EmployeesConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.employees"
    verbose_name = "Employees"

    def ready(self):
        from apps.employees import scheduler
        scheduler.start()
