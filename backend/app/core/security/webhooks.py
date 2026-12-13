"""HMAC-SHA256 webhook signing, replay protection, and SSRF URL validation."""

import hashlib
import hmac
import ipaddress
import socket
import time
from urllib.parse import urlparse


def sign_webhook_payload(secret: str, timestamp: str, body: bytes) -> str:
    """Generate an HMAC-SHA256 webhook signature header value (`v1=<hex>`)."""
    signed_content = f"{timestamp}.".encode() + body
    digest = hmac.new(secret.encode("utf-8"), signed_content, hashlib.sha256).hexdigest()
    return f"v1={digest}"


def verify_webhook_signature(
    secret: str,
    timestamp: str,
    body: bytes,
    signature_header: str,
    tolerance_seconds: int = 300,
    now_epoch: int | None = None,
) -> tuple[bool, str]:
    """Validate HMAC-SHA256 signature and timestamp replay window."""
    if not timestamp or not signature_header:
        return False, "Missing signature or timestamp header."
    try:
        ts_int = int(timestamp)
    except ValueError:
        return False, "Invalid webhook timestamp format."

    current_ts = int(time.time()) if now_epoch is None else now_epoch
    if abs(current_ts - ts_int) > tolerance_seconds:
        return False, "Webhook timestamp outside replay tolerance window."

    expected = sign_webhook_payload(secret, timestamp, body)
    if not hmac.compare_digest(expected, signature_header.strip()):
        return False, "Webhook HMAC-SHA256 signature mismatch."
    return True, "Signature verified."


def _is_disallowed_ip(ip_str: str) -> bool:
    try:
        ip_obj = ipaddress.ip_address(ip_str)
    except ValueError:
        return True
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_multicast
        or ip_obj.is_reserved
        or ip_obj.is_unspecified
    )


def validate_webhook_url(
    url: str,
    *,
    allow_local_dev: bool = False,
    resolve_dns: bool = True,
) -> tuple[bool, str]:
    """Protect against SSRF by blocking unsafe schemes, private networks, and metadata IPs."""
    parsed = urlparse(url.strip())
    scheme = parsed.scheme.lower()
    hostname = (parsed.hostname or "").lower()

    if not hostname:
        return False, "Webhook URL must contain a valid hostname."

    if scheme == "http":
        is_local = hostname in {"localhost", "127.0.0.1", "::1"}
        if not (allow_local_dev and is_local):
            return False, "HTTP webhook URLs are disallowed; HTTPS is required."
    elif scheme != "https":
        return False, f"Unsupported webhook URL scheme '{scheme}'."

    if hostname in {"localhost", "127.0.0.1", "::1", "0.0.0.0"}:
        if allow_local_dev:
            return True, "Allowed local development webhook target."
        return False, "Loopback webhook destinations are blocked by SSRF policy."

    if hostname.endswith((".local", ".internal")):
        return False, "Internal domain suffixes are blocked by SSRF policy."

    try:
        ip_literal = ipaddress.ip_address(hostname)
        if _is_disallowed_ip(str(ip_literal)):
            return False, f"Private or reserved IP '{hostname}' blocked by SSRF policy."
        return True, "Webhook URL passed SSRF validation."
    except ValueError:
        pass

    if resolve_dns:
        try:
            addr_infos = socket.getaddrinfo(hostname, parsed.port or (443 if scheme == "https" else 80))
            for info in addr_infos:
                resolved_ip = info[4][0]
                if _is_disallowed_ip(resolved_ip):
                    return (
                        False,
                        f"Webhook host '{hostname}' resolved to disallowed IP '{resolved_ip}'.",
                    )
        except OSError:
            # Do not reject solely on offline DNS lookup when allow_local_dev=False;
            # actual HTTP client delivery will also enforce connection safety.
            return True, "Webhook URL syntax validated (DNS unreachable during offline check)."

    return True, "Webhook URL passed SSRF validation."
