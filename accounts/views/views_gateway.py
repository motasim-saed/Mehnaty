import hmac
import json
import os

from django.conf import settings
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from ..services.sms_gateway import (
    fetch_gateway_requests,
    update_gateway_heartbeat,
    update_sms_request_status,
)


def _is_valid_gateway_request(request) -> bool:
    expected = str(
        getattr(settings, "GATEWAY_SECRET_TOKEN", "")
        or os.getenv("GATEWAY_SECRET_TOKEN", "")
    ).strip()
    provided = str(request.headers.get("X-Gateway-Token", "")).strip()
    if not expected or not provided:
        return False
    return hmac.compare_digest(provided, expected)


@require_GET
def api_gateway_pending(request):
    """جلب طلبات الرسائل المعلّقة وآخر السجلات لبوابة الـ SMS."""
    if not _is_valid_gateway_request(request):
        return JsonResponse({"error": "Unauthorized"}, status=403)
    data = fetch_gateway_requests()
    return JsonResponse(data, status=200)


@csrf_exempt
@require_POST
def api_gateway_update_status(request):
    """تحديث حالة رسالة SMS من تطبيق البوابة."""
    if not _is_valid_gateway_request(request):
        return JsonResponse({"error": "Unauthorized"}, status=403)
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    req_id = str(payload.get("id") or "").strip()
    status = str(payload.get("status") or "").strip()
    error = payload.get("error")
    sender_sim = str(payload.get("sender_sim") or "").strip()

    if not update_sms_request_status(req_id, status, error=error, sender_sim=sender_sim):
        return JsonResponse({"error": "Invalid request or update failed"}, status=400)
    return JsonResponse({"ok": True}, status=200)


@csrf_exempt
@require_POST
def api_gateway_heartbeat(request):
    """تحديث نبض البوابة وحالة الشريحة."""
    if not _is_valid_gateway_request(request):
        return JsonResponse({"error": "Unauthorized"}, status=403)
    try:
        payload = json.loads(request.body.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"error": "Invalid JSON"}, status=400)

    ok = update_gateway_heartbeat(
        online=bool(payload.get("online", True)),
        sim_number=str(payload.get("sim_number") or "").strip(),
        is_verified=bool(payload.get("is_verified", False)),
        is_active=bool(payload.get("is_active", True)),
        today_sent=int(payload.get("today_sent") or 0),
    )
    if not ok:
        return JsonResponse({"error": "Heartbeat update failed"}, status=500)
    return JsonResponse({"ok": True}, status=200)

