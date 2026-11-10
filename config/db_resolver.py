"""حلّ عنوان قاعدة البيانات مع تجاوز أعطال DNS المحلية.

بعض الشبكات يكون فيها خادم DNS المحلي (الراوتر) متقطعاً، فيفشل الاتصال بـ Supabase
رغم أن الشبكة تعمل. هذه الوحدة:
1. تجرّب محلّل النظام أولاً (مع مهلة زمنية حتى لا يتعلّق التشغيل).
2. عند الفشل تلجأ إلى DNS العام (Cloudflare / Quad9 / Google) عبر UDP.
3. تخزّن آخر عنوان ناجح في ملف محلي لاستخدامه كحل أخير عند انقطاع DNS تماماً.
"""

import json
import logging
import random
import socket
import struct
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
CACHE_FILE = BASE_DIR / ".db_host_cache.json"
DNS_SERVERS = ("1.1.1.1", "1.0.0.1", "9.9.9.9", "8.8.8.8")


def _is_ip(value: str) -> bool:
    try:
        socket.inet_aton(value)
        return True
    except OSError:
        return False


def _system_resolve(host: str, timeout: float = 4.0) -> list[str]:
    result: dict = {}

    def _worker():
        try:
            infos = socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM)
            result["ips"] = [info[4][0] for info in infos]
        except Exception as exc:  # noqa: BLE001
            result["error"] = exc

    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        return []
    return result.get("ips", [])


def _skip_name(data: bytes, index: int) -> int:
    while index < len(data) and data[index] != 0:
        index += 1 + data[index]
    return index + 1


def _public_dns_resolve(host: str, server: str, timeout: float = 3.0) -> list[str]:
    transaction_id = random.randint(0, 65535)
    header = struct.pack("!HHHHHH", transaction_id, 0x0100, 1, 0, 0, 0)
    qname = b"".join(
        bytes([len(part)]) + part.encode("idna") for part in host.split(".") if part
    ) + b"\x00"
    query = header + qname + struct.pack("!HH", 1, 1)

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        sock.sendto(query, (server, 53))
        data, _ = sock.recvfrom(4096)

    if len(data) < 12 or struct.unpack("!H", data[0:2])[0] != transaction_id:
        return []

    question_count = struct.unpack("!H", data[4:6])[0]
    answer_count = struct.unpack("!H", data[6:8])[0]
    index = 12

    for _ in range(question_count):
        index = _skip_name(data, index) + 4

    ips = []
    for _ in range(answer_count):
        if index >= len(data):
            break
        if data[index] & 0xC0 == 0xC0:
            index += 2
        else:
            index = _skip_name(data, index)

        if index + 10 > len(data):
            break
        rtype, _rclass, _ttl, rdlen = struct.unpack("!HHIH", data[index : index + 10])
        index += 10
        rdata = data[index : index + rdlen]
        index += rdlen

        if rtype == 1 and rdlen == 4:
            ips.append(".".join(str(byte) for byte in rdata))

    return ips


def _load_cached_ip(host: str) -> str | None:
    try:
        payload = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    if payload.get("host") == host and payload.get("ip"):
        return payload["ip"]
    return None


def _save_cached_ip(host: str, ip: str) -> None:
    try:
        CACHE_FILE.write_text(
            json.dumps({"host": host, "ip": ip, "resolved_at": int(time.time())}),
            encoding="utf-8",
        )
    except Exception:  # noqa: BLE001
        pass


def resolve_db_host(host: str) -> str | None:
    """يعيد عنوان IPv4 لقاعدة البيانات أو None إذا تعذّر الحل تماماً."""
    if not host:
        return None
    if _is_ip(host):
        return host

    system_ips = _system_resolve(host)
    if system_ips:
        _save_cached_ip(host, system_ips[0])
        return system_ips[0]

    for server in DNS_SERVERS:
        for _attempt in range(2):
            try:
                ips = _public_dns_resolve(host, server)
            except Exception:  # noqa: BLE001
                continue
            if ips:
                logger.warning("تم حل %s عبر DNS العام %s بعد فشل DNS المحلي.", host, server)
                _save_cached_ip(host, ips[0])
                return ips[0]

    cached_ip = _load_cached_ip(host)
    if cached_ip:
        logger.warning("تم استخدام عنوان مخزّن مؤقتاً لـ %s بسبب تعذّر DNS.", host)
        return cached_ip

    return None
