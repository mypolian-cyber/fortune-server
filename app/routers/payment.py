from datetime import datetime, timezone
import json
import logging
import os
import uuid
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import or_, select
import httpx

from app.database import get_db, Payment
from app.engines.annual_calendar import ANNUAL_FORTUNE_YEAR
from app.models.unified_payment import UnifiedPayment
from app.services.payment_validation import PaymentValidationError, validate_paid_payment, verify_webhook

router = APIRouter()
logger = logging.getLogger(__name__)

PORTONE_SECRET = os.getenv("PORTONE_SECRET_KEY", "")
PORTONE_STORE_ID = os.getenv("PORTONE_STORE_ID", "")
PORTONE_CHANNEL_TYPE = os.getenv("PORTONE_CHANNEL_TYPE", "LIVE").upper()
PORTONE_WEBHOOK_SECRET = os.getenv("PORTONE_WEBHOOK_SECRET", "")

# Preserve existing defaults and environment overrides. The UI queries these prices.
PRICE_MAP = {
    "year_full": int(os.getenv("PRICE_YEAR_FULL", 990)),
    "life":      int(os.getenv("PRICE_LIFE",      3900)),
    "goonghap":  int(os.getenv("PRICE_GOONGHAP",  1990)),
    "yukim":     int(os.getenv("PRICE_YUKSYO",    990)),
}
SERVICE_NAMES = {
    "year_full": f"{ANNUAL_FORTUNE_YEAR}년 운세 FULL",
    "life":      "평생 기운",
    "goonghap":  "우리 궁합",
    "yukim":     "지금 이 질문",
}


class PaymentRequest(BaseModel):
    service_type: str
    cache_key: str = Field(max_length=100)


class PaymentConfirm(BaseModel):
    payment_id: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")
    service_type: str | None = None
    cache_key: str | None = Field(default=None, max_length=100)


def _configuration() -> None:
    if not PORTONE_SECRET or not PORTONE_STORE_ID or PORTONE_CHANNEL_TYPE not in {"LIVE", "TEST"}:
        logger.error("PortOne payment configuration incomplete (values not logged)")
        raise HTTPException(503, detail={"code": "PAYMENT_CONFIGURATION", "message": "결제 설정을 확인 중입니다. 결제를 진행하지 않았습니다."})


def _error(status_code: int, code: str, message: str, **fields):
    return HTTPException(status_code, detail={"code": code, "message": message, **fields})


@router.get("/price/{service_type}")
async def get_price(service_type: str):
    if service_type not in PRICE_MAP:
        raise HTTPException(404, detail="서비스 없음")
    return {"service_type": service_type, "service_name": SERVICE_NAMES[service_type], "amount": PRICE_MAP[service_type]}


@router.post("/prepare")
async def prepare_payment(req: PaymentRequest, db: AsyncSession = Depends(get_db)):
    _configuration()
    if req.service_type not in PRICE_MAP or PRICE_MAP[req.service_type] <= 0:
        raise HTTPException(400, detail="잘못된 서비스 유형")
    amount = PRICE_MAP[req.service_type]
    order_id = f"fortune-{req.service_type.replace('_', '-')}-{uuid.uuid4().hex}"
    db.add(Payment(order_id=order_id, payment_key=None, service_type=req.service_type,
                   amount=amount, status="pending", cache_key=req.cache_key))
    await db.commit()
    return {"merchant_uid": order_id, "order_name": SERVICE_NAMES[req.service_type],
            "amount": amount, "store_id": PORTONE_STORE_ID}


async def _query_portone(payment_id: str) -> dict:
    _configuration()
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(
                f"https://api.portone.io/payments/{quote(payment_id, safe='')}",
                headers={"Authorization": f"PortOne {PORTONE_SECRET}"},
                params={"storeId": PORTONE_STORE_ID},
            )
    except httpx.RequestError:
        logger.warning("PortOne lookup unavailable: order=%s", payment_id)
        raise _error(502, "GATEWAY_UNAVAILABLE", "결제 확인이 지연되고 있습니다. 다시 결제하지 말고 결제 상태를 확인해 주세요.")
    if response.status_code == 404:
        raise _error(409, "NOT_PAID", "아직 결제 내역을 확인할 수 없습니다.", payment_status="NOT_FOUND")
    if response.status_code != 200:
        logger.warning("PortOne lookup failed: order=%s http=%s", payment_id, response.status_code)
        raise _error(502, "GATEWAY_UNAVAILABLE", "결제 확인이 지연되고 있습니다. 다시 결제하지 말고 결제 상태를 확인해 주세요.")
    try:
        data = response.json()
    except ValueError:
        raise _error(502, "GATEWAY_UNAVAILABLE", "결제 확인이 지연되고 있습니다.")
    if not isinstance(data, dict):
        raise _error(502, "GATEWAY_UNAVAILABLE", "결제 확인이 지연되고 있습니다.")
    return data


def _card_metadata(data: dict) -> tuple[str, str, str]:
    method = data.get("method")
    if not isinstance(method, dict):
        return "UNKNOWN", "", ""
    kind = method.get("type", "UNKNOWN")
    card = method.get("card")
    if isinstance(card, dict):
        issuer = card.get("issuer")
        company = issuer.get("name", "") if isinstance(issuer, dict) else (issuer or "")
        number = card.get("number")
        return "CARD", str(company)[:30], str(number)[-4:] if number else ""
    if kind in {"PaymentMethodEasyPay", "EASY_PAY", "EASYPAY"}:
        return str(method.get("provider") or "EASYPAY")[:20], "", ""
    return str(kind)[:20], "", ""


def _paid_at(data: dict) -> datetime:
    # Only the timestamp from the gateway is used, if provided.
    try:
        value = datetime.fromisoformat(data["paidAt"].replace("Z", "+00:00"))
        if value.tzinfo:
            return value.astimezone(timezone.utc).replace(tzinfo=None)
    except (KeyError, TypeError, ValueError, AttributeError):
        pass
    return datetime.now(timezone.utc).replace(tzinfo=None)


async def _confirm_order(payment_id: str, db: AsyncSession,
                         service_type: str | None = None, cache_key: str | None = None):
    # Never create a completed order merely because a client supplied a valid PG ID.
    # Row lock serializes browser callbacks, reloads and concurrent webhooks.
    payment = (await db.execute(
        select(Payment).where(Payment.order_id == payment_id).with_for_update()
    )).scalar_one_or_none()
    if payment is None:
        raise _error(404, "ORDER_NOT_FOUND", "준비된 주문을 찾을 수 없습니다.")
    if service_type is not None and payment.service_type != service_type:
        raise _error(409, "ORDER_MISMATCH", "주문 상품이 일치하지 않습니다.")
    # Optional legacy clients may omit cache_key. Never overwrite the original order's value.
    if cache_key is not None and payment.cache_key != cache_key:
        raise _error(409, "ORDER_MISMATCH", "주문 정보가 일치하지 않습니다.")
    if payment.status not in {"pending", "completed"} or payment.payment_key not in {None, payment_id}:
        raise _error(409, "ORDER_MISMATCH", "주문 상태를 확인해 주세요.")

    data = await _query_portone(payment_id)
    try:
        validate_paid_payment(data, order_id=payment.order_id, amount=payment.amount,
                              store_id=PORTONE_STORE_ID, channel_type=PORTONE_CHANNEL_TYPE)
    except PaymentValidationError as exc:
        logger.warning("Payment verification refused: order=%s code=%s", payment_id, exc.code)
        if exc.code == "NOT_PAID":
            status = data.get("status")
            status = status if status in {"READY", "PENDING", "FAILED", "CANCELLED", "PARTIAL_CANCELLED", "VIRTUAL_ACCOUNT_ISSUED"} else "UNKNOWN"
            raise _error(409, "NOT_PAID", "결제가 완료되지 않았습니다. 결제 상태를 확인해 주세요.", payment_status=status)
        raise _error(409, exc.code, "결제 정보가 주문과 일치하지 않습니다. 고객센터에 문의해 주세요.")

    # Check both unique order ID and legacy records saved under an empty order ID.
    # Repair a legacy row only when its actual payment ID, service and amount match.
    rows = (await db.execute(
        select(UnifiedPayment).where(or_(UnifiedPayment.order_id == payment_id,
                                         UnifiedPayment.payment_key == payment_id)).with_for_update()
    )).scalars().all()
    if len(rows) > 1:
        raise _error(409, "RECONCILIATION_REQUIRED", "결제 내역 대사가 필요합니다. 고객센터에 문의해 주세요.")
    if rows:
        unified = rows[0]
        if (unified.service != "huamo" or unified.service_type != payment.service_type
                or unified.payment_key != payment_id or unified.order_id not in (None, "", payment_id)
                or unified.amount != payment.amount or unified.status != "completed"):
            raise _error(409, "RECONCILIATION_REQUIRED", "결제 내역 대사가 필요합니다. 고객센터에 문의해 주세요.")
        unified.order_id = payment_id
    else:
        pay_method, card_company, card_last4 = _card_metadata(data)
        db.add(UnifiedPayment(
            service="huamo", service_type=payment.service_type,
            order_id=payment_id, payment_key=payment_id, amount=payment.amount,
            pay_method=pay_method, card_company=card_company, card_last4=card_last4,
            status="completed", paid_at=_paid_at(data),
        ))

    payment.payment_key = payment_id
    payment.status = "completed"
    # Both tables are committed together; duplicate callback cannot insert another row.
    await db.commit()
    return {"success": True, "payment_key": payment_id, "order_id": payment_id,
            "amount": payment.amount, "service_type": payment.service_type}


@router.post("/confirm")
async def confirm_payment(req: PaymentConfirm, db: AsyncSession = Depends(get_db)):
    return await _confirm_order(req.payment_id, db, req.service_type, req.cache_key)


@router.post("/webhook")
async def payment_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    # Optional at deployment: configure a PortOne V2 2024-04-25 JSON webhook and its secret.
    if not PORTONE_WEBHOOK_SECRET:
        raise _error(503, "WEBHOOK_NOT_CONFIGURED", "웹훅 설정이 필요합니다.")
    raw = await request.body()
    if len(raw) > 65536 or not verify_webhook(raw, request.headers, PORTONE_WEBHOOK_SECRET):
        raise HTTPException(401, detail="Invalid webhook signature")
    try:
        event = json.loads(raw)
    except (ValueError, UnicodeError):
        raise HTTPException(400, detail="Invalid webhook body")
    if not isinstance(event, dict) or event.get("type") != "Transaction.Paid":
        return {"received": True, "ignored": True}
    data = event.get("data")
    if not isinstance(data, dict):
        raise HTTPException(400, detail="Invalid webhook body")
    payment_id = data.get("paymentId")
    if data.get("storeId") != PORTONE_STORE_ID or not isinstance(payment_id, str) or len(payment_id) > 100:
        return {"received": True, "ignored": True}
    if not payment_id.startswith("fortune-"):
        return {"received": True, "ignored": True}
    try:
        await _confirm_order(payment_id, db)
    except HTTPException as exc:
        if exc.status_code == 404:
            logger.warning("Paid webhook for unrecognized order: %s", payment_id)
            # Unknown orders need manual reconciliation, never create one from a webhook.
            raise
        raise
    return {"received": True}


@router.get("/status/{payment_key}")
async def payment_status(payment_key: str, db: AsyncSession = Depends(get_db)):
    payment = (await db.execute(
        select(Payment).where(or_(Payment.payment_key == payment_key, Payment.order_id == payment_key))
    )).scalar_one_or_none()
    if not payment:
        raise HTTPException(404, detail="결제 내역 없음")
    return {"status": payment.status, "service_type": payment.service_type, "amount": payment.amount}


@router.get("/verify/{cache_key}/{service_type}")
async def verify_payment(cache_key: str, service_type: str, db: AsyncSession = Depends(get_db)):
    # Existing compatibility endpoint; avoid MultipleResultsFound on repeat purchases.
    payment = (await db.execute(
        select(Payment.id).where(
            Payment.cache_key == cache_key, Payment.service_type == service_type,
            Payment.status == "completed"
        ).limit(1)
    )).scalar_one_or_none()
    return {"paid": payment is not None}
