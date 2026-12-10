from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.shortcuts import redirect, render
from django.urls import path, include
from django.contrib.auth import views as auth_views
from django.conf.urls.i18n import i18n_patterns   # ← keep the import

from apps.academics.api_urls import task_urlpatterns


def home(request):
    if request.user.is_authenticated:
        if getattr(request.user, 'role', None) == 'EMPLOYEE':
            return redirect('/my-attendance/')
        return redirect(settings.LOGIN_REDIRECT_URL)
    return render(request, "landing.html")


# These MUST stay outside i18n_patterns
urlpatterns = [
    path("i18n/", include("django.conf.urls.i18n")),
    path("__reload__/", include("django_browser_reload.urls")),
]

# Wrap ALL regular URLs in i18n_patterns so /ar/ and /en/ prefixes work
urlpatterns += i18n_patterns(
    path("admin/", admin.site.urls),
    path("", home, name="home"),
    path("login/",  auth_views.LoginView.as_view(template_name="accounts/login.html"), name="login"),
    path("logout/", auth_views.LogoutView.as_view(next_page="/"), name="logout"),

    path("", include("apps.accounts.urls",   namespace="accounts")),
    path("", include("apps.scheduling.urls", namespace="scheduling")),
    path("", include("apps.attendance.urls", namespace="attendance")),
    path("", include("apps.academics.urls",  namespace="academics")),
    path("", include("apps.analytics.urls",  namespace="analytics")),
    path("", include("apps.ingestion.urls",  namespace="ingestion")),
    path("", include("apps.employees.urls",  namespace="employees")),

    path("api/accounts/",   include("apps.accounts.api_urls")),
    path("api/scheduling/", include("apps.scheduling.api_urls")),
    path("api/attendance/", include("apps.attendance.api_urls")),
    path("api/academics/",  include("apps.academics.api_urls")),
    path("api/analytics/",  include("apps.analytics.api_urls")),
    path("api/ingestion/",  include("apps.ingestion.api_urls")),
    path("api/employees/",  include("apps.employees.api_urls")),
    path("api/tasks/",      include(task_urlpatterns)),

    prefix_default_language=False,   # /en/ prefix is suppressed; /ar/ is added
)

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL,  document_root=settings.MEDIA_ROOT)
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)