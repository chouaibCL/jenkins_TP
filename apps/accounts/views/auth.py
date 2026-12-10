# apps/accounts/views/auth.py
from django.shortcuts import redirect, render
from django.conf import settings
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods
from django.contrib.auth import authenticate, login, logout

from apps.common.views import BaseServiceAPIView
from ..models import CustomUser


def _get_post_login_redirect(user):
    """Return the correct redirect URL for a freshly authenticated user."""
    role = getattr(user, 'role', None)
    if role == 'EMPLOYEE':
        return '/my-attendance/'
    # All other roles land on the analytics hub, which then dispatches further
    # based on role (teacher → teacher_dashboard, student → student_dashboard, etc.)
    return '/'


@csrf_protect
@require_http_methods(["GET", "POST"])
def login_view(request):
    if request.method == 'POST':
        username = request.POST['username']
        password = request.POST['password']
        user = authenticate(request, username=username, password=password)
        if user:
            login(request, user)
            return redirect(_get_post_login_redirect(user))
        return render(request, 'accounts/login.html', {'error': 'بيانات خاطئة'})
    return render(request, 'accounts/login.html')


def custom_logout(request):
    """Custom logout view that clears session and redirects to login."""
    logout(request)
    return redirect('/login/')
