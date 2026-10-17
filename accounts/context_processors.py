from accounts.models import PlatformSettings


def platform_settings(request):
    """جعل إعدادات المنصة وقنوات الدعم متاحة في جميع القوالب والفوتر."""
    try:
        settings = PlatformSettings.get_settings()
    except Exception:
        settings = None
    return {"platform_settings": settings}
