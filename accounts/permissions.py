from .models import PlatformSettings


def can_view_worker_details(
    user,
    worker_user=None,
    *,
    session=None,
    check_verification=True,
    require_directory_access=True,
    check_unlock=False,
):
    """فحص صلاحية صاحب العمل لعرض تفاصيل العامل بنفس شروط كل موضع."""
    if user.is_superuser or user.is_staff:
        return True
    if check_verification:
        if user.is_action_blocked_by_verification():
            return False
        if user.is_blocked_by_verification_limit("profile_open", worker_user):
            return False
    if require_directory_access and not user.has_full_directory_access():
        return False
    if check_unlock and worker_user is not None:
        if PlatformSettings.get_settings().is_free_mode_active:
            return True
        if user.has_unlocked_worker(worker_user):
            return True
        unlocked_ids = list(session.get("unlocked_worker_ids", [])) if session is not None else []
        return worker_user.pk in unlocked_ids
    return True


def can_view_shop_details(user, target=None, *, action="profile_open"):
    """فحص صلاحية العامل/المستخدم لعرض تفاصيل المحل أو الوظيفة بنفس شروط كل موضع."""
    if user.is_superuser or user.is_staff:
        return True
    if action == "job_open":
        if not user.is_worker():
            return True
        if user.is_blocked_by_verification_limit("job_open", target):
            return False
        return user.has_job_application_quota()
    if user.is_action_blocked_by_verification():
        return False
    if user.is_blocked_by_verification_limit("profile_open", target):
        return False
    return user.has_job_application_quota()

