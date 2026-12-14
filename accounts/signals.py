from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver


def ensure_user_verified_on_activation(user):
    """اعتماد وتوثيق الحساب عند التفعيل أو الدخول قبل رفع البيانات الكاملة (بدون منح باقة تلقائياً)."""
    if not user or getattr(user, "is_superuser", False) or getattr(user, "is_staff", False):
        return
    if not user.profile_completed and user.verification_status == user.VerificationStatus.PENDING:
        user.mark_verified()


@receiver(user_logged_in)
def auto_verify_user_on_login(sender, request, user, **kwargs):
    ensure_user_verified_on_activation(user)
    if (
        user
        and not getattr(user, "is_superuser", False)
        and not getattr(user, "is_staff", False)
        and not getattr(user, "free_plan_granted", False)
        and not getattr(user, "registered_in_free_mode", False)
        and not user.subscriptions.exists()
    ):
        user.apply_default_plan()

