from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver


def ensure_user_verified_on_activation(user):
    """اعتماد وتوثيق الحساب وتفعيل الباقة المجانية تلقائياً عند التفعيل أو الدخول قبل رفع البيانات الكاملة."""
    if not user or getattr(user, "is_superuser", False) or getattr(user, "is_staff", False):
        return
    if not user.profile_completed and user.verification_status == user.VerificationStatus.PENDING:
        user.mark_verified()
    elif user.is_verified() and not user.subscriptions.exists():
        profile = getattr(user, "worker_profile", None)
        worker_type = getattr(profile, "worker_type", None) if user.is_worker() else None
        user.apply_default_plan(worker_type)


@receiver(user_logged_in)
def auto_verify_user_on_login(sender, request, user, **kwargs):
    ensure_user_verified_on_activation(user)

