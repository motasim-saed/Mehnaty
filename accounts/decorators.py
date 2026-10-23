from functools import wraps

from django.contrib import messages
from django.shortcuts import redirect


def role_required(allowed_roles):
    """يسمح فقط للأدوار المحددة. مثلا: role_required(['worker'])"""
    if isinstance(allowed_roles, str):
        allowed_roles = [allowed_roles]

    def decorator(view_func):
        @wraps(view_func)
        def _wrapped(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect("accounts:login")
            if request.user.is_superuser or request.user.is_staff:
                return view_func(request, *args, **kwargs)
            if request.user.role not in allowed_roles:
                messages.error(request, "ليس لديك صلاحية للوصول إلى هذه الصفحة.")
                return redirect("accounts:dashboard")
            return view_func(request, *args, **kwargs)

        return _wrapped

    return decorator
