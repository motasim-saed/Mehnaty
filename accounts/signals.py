from django.contrib.auth.signals import user_logged_in
from django.dispatch import receiver


@receiver(user_logged_in)
def auto_verify_user_on_login(sender, request, user, **kwargs):
    if (
        user
        and not getattr(user, "is_superuser", False)
        and not getattr(user, "is_staff", False)
        and not getattr(user, "free_plan_granted", False)
        and not getattr(user, "registered_in_free_mode", False)
        and not user.subscriptions.exists()
    ):
        user.apply_default_plan()

