# apps/accounts/urls.py
#
# Template-rendered pages for the accounts app.
#
# All views here return HTML responses. The corresponding REST API
# endpoints live in accounts/api_urls.py and are consumed by
# the Alpine.js fetch() calls in these templates.

from django.urls import path
from . import views

app_name = "accounts"

# Page URL patterns (HTML responses)
page_urlpatterns = [
    # User management — accessible to ADMIN and DEPT_HEAD only.
    # Template: templates/accounts/users_list.html
    path(
        "users/",
        views.UsersListPageView.as_view(),
        name="users_list",
    ),
    # ── NEW: logged-in user's own profile page ────────────────────────────
    path(
        "profile/",
        views.ProfilePageView.as_view(),
        name="profile",
    ),

]

urlpatterns = page_urlpatterns
