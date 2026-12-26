"""PortOne V2 verification helpers (no database or network side effects)."""
import base64
import hashlib
import hmac
import time
from typing import Mapping


class PaymentValidationError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def validate_paid_payment(data: dict, *, order_id: str, amount: int,
                          store_id: str, channel_type: str = "LIVE") -> None:
    """Never trust browser amounts, statuses, store IDs or order references."""
    if not isinstance(data, dict) or data.get("id") != order_id:
        raise PaymentValidationError("ORDER_MISMATCH")
    if data.get("storeId") != store_id:
        raise PaymentValidationError("STORE_MISMATCH")
    if data.get("status") != "PAID":
        raise PaymentValidationError("NOT_PAID")
    if data.get("currency") != "KRW":
        raise PaymentValidationError("CURRENCY_MISMATCH")
    amounts = data.get("amount")
    if not isinstance(amounts, dict) or type(amounts.get("total")) is not int or amounts["total"] != amount:
        raise PaymentValidationError("AMOUNT_MISMATCH")
    channel = data.get("channel")
    if not isinstance(channel, dict) or channel.get("type") != channel_type:
        raise PaymentValidationError("CHANNEL_MISMATCH")


def verify_webhook(raw: bytes, headers: Mapping[str, str], secret: str,
                   *, now: float | None = None, tolerance: int = 300) -> bool:
    """Verify Standard Webhooks v1 HMAC-SHA256 over the unmodified request body."""
    try:
        msg_id = headers["webhook-id"]
        timestamp = headers["webhook-timestamp"]
        signatures = headers["webhook-signature"]
        if not msg_id or not timestamp.isdecimal():
            return False
        if abs(int(time.time() if now is None else now) - int(timestamp)) > tolerance:
            return False
        # Standard Webhooks signing secrets are base64, typically prefixed whsec_.
        encoded = secret.removeprefix("whsec_")
        key = base64.b64decode(encoded, validate=True)
        if not key:
            return False
        signed = f"{msg_id}.{timestamp}.".encode() + raw
        expected = hmac.new(key, signed, hashlib.sha256).digest()
        for candidate in signatures.split():
            version, sep, signature = candidate.partition(",")
            if version == "v1" and sep:
                try:
                    actual = base64.b64decode(signature, validate=True)
                except ValueError:
                    continue
                if hmac.compare_digest(expected, actual):
                    return True
        return False
    except (KeyError, TypeError, ValueError, UnicodeError):
        return False
