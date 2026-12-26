"""Mocked PortOne + isolated SQLite database; never reaches live PG or production DB."""
import os
os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///:memory:"

import base64
import hashlib
import hmac
import json
import time
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import FastAPI
from sqlalchemy import select
from app.database import Base, engine, AsyncSessionLocal, Payment
from app.models.unified_payment import UnifiedPayment
from app.routers import payment as routes


class PaymentRouteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
        self.config = patch.multiple(routes, PORTONE_SECRET="test-only", PORTONE_STORE_ID="store-test",
                                     PORTONE_CHANNEL_TYPE="LIVE", PORTONE_WEBHOOK_SECRET="whsec_" + base64.b64encode(b"test-signing-key").decode())
        self.config.start()
        self.addCleanup(self.config.stop)
        app = FastAPI()
        app.include_router(routes.router, prefix="/api/payment")
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")

    async def asyncTearDown(self):
        await self.client.aclose()
        await engine.dispose()

    async def prepare(self, service="year_full", key="test-input"):
        response = await self.client.post("/api/payment/prepare", json={"service_type": service, "cache_key": key})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def gateway(self, order, **overrides):
        return {"id": order["merchant_uid"], "storeId": "store-test", "status": "PAID",
                "currency": "KRW", "amount": {"total": order["amount"]},
                "channel": {"type": "LIVE"}, "method": {"type": "PaymentMethodCard", "card": {"issuer": "TEST", "number": "1234"}},
                **overrides}

    async def records(self):
        async with AsyncSessionLocal() as session:
            return (
                [dict(order_id=x.order_id, key=x.payment_key, status=x.status, amount=x.amount) for x in
                 (await session.execute(select(Payment))).scalars().all()],
                [dict(order_id=x.order_id, key=x.payment_key, amount=x.amount) for x in
                 (await session.execute(select(UnifiedPayment))).scalars().all()],
            )

    async def test_four_services_and_repeat_confirmation(self):
        for service in routes.PRICE_MAP:
            order = await self.prepare(service)
            with patch.object(routes, "_query_portone", AsyncMock(return_value=self.gateway(order))):
                for _ in range(2):
                    r = await self.client.post("/api/payment/confirm", json={"payment_id": order["merchant_uid"], "service_type": service, "cache_key": "test-input"})
                    self.assertEqual(r.status_code, 200, r.text)
                    self.assertEqual(r.json()["service_type"], service)
        prepared, unified = await self.records()
        self.assertEqual(len(prepared), 4)
        self.assertEqual(len(unified), 4)
        self.assertTrue(all(x["status"] == "completed" for x in prepared))
        self.assertEqual({x["order_id"] for x in prepared}, {x["order_id"] for x in unified})

    async def test_uses_original_amount_after_price_change(self):
        order = await self.prepare()
        with patch.dict(routes.PRICE_MAP, {"year_full": order["amount"] + 500}), patch.object(routes, "_query_portone", AsyncMock(return_value=self.gateway(order))):
            r = await self.client.post("/api/payment/confirm", json={"payment_id": order["merchant_uid"]})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["amount"], order["amount"])

    async def test_unprepared_order_does_not_query_gateway(self):
        with patch.object(routes, "_query_portone", AsyncMock()) as query:
            r = await self.client.post("/api/payment/confirm", json={"payment_id": "fortune-fake"})
        self.assertEqual(r.status_code, 404)
        query.assert_not_awaited()

    async def test_wrong_service_and_context_rejected(self):
        order = await self.prepare()
        with patch.object(routes, "_query_portone", AsyncMock()) as query:
            for extra in ({"service_type": "life"}, {"cache_key": "different"}):
                r = await self.client.post("/api/payment/confirm", json={"payment_id": order["merchant_uid"], **extra})
                self.assertEqual(r.status_code, 409)
        query.assert_not_awaited()

    async def test_wrong_amount_and_unpaid_do_not_write(self):
        order = await self.prepare()
        for override in ({"status": "FAILED"}, {"amount": {"total": 1}}, {"storeId": "other"}, {"channel": {"type": "TEST"}}):
            with patch.object(routes, "_query_portone", AsyncMock(return_value=self.gateway(order, **override))):
                r = await self.client.post("/api/payment/confirm", json={"payment_id": order["merchant_uid"]})
                self.assertEqual(r.status_code, 409, r.text)
        prepared, unified = await self.records()
        self.assertEqual(prepared[0]["status"], "pending")
        self.assertEqual(unified, [])

    async def test_missing_configuration_fails_before_prepare(self):
        with patch.object(routes, "PORTONE_SECRET", ""):
            r = await self.client.post("/api/payment/prepare", json={"service_type": "life", "cache_key": "x"})
        self.assertEqual(r.status_code, 503)
        self.assertEqual(await self.records(), ([], []))

    async def test_not_paid_retry_and_recovery_without_client_context(self):
        order = await self.prepare()
        payment_id = order["merchant_uid"]
        with patch.object(routes, "_query_portone", AsyncMock(return_value=self.gateway(order, status="READY"))):
            r = await self.client.post("/api/payment/confirm", json={"payment_id": payment_id})
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["detail"]["payment_status"], "READY")
        with patch.object(routes, "_query_portone", AsyncMock(return_value=self.gateway(order))):
            r = await self.client.post("/api/payment/confirm", json={"payment_id": payment_id})
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("cache_key", r.json())

    async def test_legacy_empty_order_repaired_by_matching_payment_key(self):
        order = await self.prepare()
        async with AsyncSessionLocal() as session:
            session.add(UnifiedPayment(service="huamo", service_type="year_full", order_id="",
                                       payment_key=order["merchant_uid"], amount=order["amount"], status="completed"))
            await session.commit()
        with patch.object(routes, "_query_portone", AsyncMock(return_value=self.gateway(order))):
            r = await self.client.post("/api/payment/confirm", json={"payment_id": order["merchant_uid"]})
        self.assertEqual(r.status_code, 200, r.text)
        _, unified = await self.records()
        self.assertEqual(len(unified), 1)
        self.assertEqual(unified[0]["order_id"], order["merchant_uid"])

    async def test_refunded_record_is_not_resurrected(self):
        order = await self.prepare()
        async with AsyncSessionLocal() as session:
            session.add(UnifiedPayment(service="huamo", service_type="year_full", order_id=order["merchant_uid"],
                                       payment_key=order["merchant_uid"], amount=order["amount"], status="refunded"))
            await session.commit()
        with patch.object(routes, "_query_portone", AsyncMock(return_value=self.gateway(order))):
            r = await self.client.post("/api/payment/confirm", json={"payment_id": order["merchant_uid"]})
        self.assertEqual(r.status_code, 409)
        prepared, _ = await self.records()
        self.assertEqual(prepared[0]["status"], "pending")

    async def test_webhook_authentication_and_repeat(self):
        order = await self.prepare()
        data = {"type": "Transaction.Paid", "data": {"paymentId": order["merchant_uid"], "storeId": "store-test"}}
        body = json.dumps(data).encode()
        now = str(int(time.time()))
        sig = base64.b64encode(hmac.new(b"test-signing-key", f"evt-test.{now}.".encode() + body, hashlib.sha256).digest()).decode()
        headers = {"webhook-id": "evt-test", "webhook-timestamp": now, "webhook-signature": "v1," + sig}
        with patch.object(routes, "_query_portone", AsyncMock(return_value=self.gateway(order))) as query:
            r = await self.client.post("/api/payment/webhook", content=body)
            self.assertEqual(r.status_code, 401)
            query.assert_not_awaited()
            for _ in range(2):
                r = await self.client.post("/api/payment/webhook", content=body, headers=headers)
                self.assertEqual(r.status_code, 200, r.text)
            r = await self.client.post("/api/payment/confirm", json={"payment_id": order["merchant_uid"]})
            self.assertEqual(r.status_code, 200, r.text)
        _, unified = await self.records()
        self.assertEqual(len(unified), 1)


if __name__ == "__main__":
    unittest.main()
