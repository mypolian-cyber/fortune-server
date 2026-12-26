import base64
import hashlib
import hmac
import unittest

from app.services.payment_validation import validate_paid_payment, PaymentValidationError, verify_webhook


class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.data = {
            "id": "fortune-year-full-test", "storeId": "store-test",
            "status": "PAID", "currency": "KRW", "amount": {"total": 1100},
            "channel": {"type": "LIVE"},
        }
        self.options = {"order_id": self.data["id"], "amount": 1100, "store_id": "store-test"}

    def test_correct_payment(self):
        validate_paid_payment(self.data, **self.options)

    def test_wrong_id(self):
        with self.assertRaisesRegex(PaymentValidationError, "ORDER_MISMATCH"):
            validate_paid_payment({**self.data, "id": "other"}, **self.options)

    def test_wrong_store(self):
        with self.assertRaisesRegex(PaymentValidationError, "STORE_MISMATCH"):
            validate_paid_payment({**self.data, "storeId": "other"}, **self.options)

    def test_not_paid(self):
        for status in ("READY", "FAILED", "CANCELLED", "PARTIAL_CANCELLED"):
            with self.subTest(status=status), self.assertRaisesRegex(PaymentValidationError, "NOT_PAID"):
                validate_paid_payment({**self.data, "status": status}, **self.options)

    def test_wrong_currency(self):
        with self.assertRaisesRegex(PaymentValidationError, "CURRENCY_MISMATCH"):
            validate_paid_payment({**self.data, "currency": "USD"}, **self.options)

    def test_wrong_amount(self):
        for amount in (990, 1100.0, True, None):
            with self.subTest(amount=amount), self.assertRaisesRegex(PaymentValidationError, "AMOUNT_MISMATCH"):
                validate_paid_payment({**self.data, "amount": {"total": amount}}, **self.options)

    def test_test_channel_rejected_in_live_mode(self):
        with self.assertRaisesRegex(PaymentValidationError, "CHANNEL_MISMATCH"):
            validate_paid_payment({**self.data, "channel": {"type": "TEST"}}, **self.options)

    def test_test_channel_configurable(self):
        validate_paid_payment({**self.data, "channel": {"type": "TEST"}}, **self.options, channel_type="TEST")

    def test_webhook_valid_and_tampered(self):
        key = b"test-signing-key"
        secret = "whsec_" + base64.b64encode(key).decode()
        body = b'{"type":"Transaction.Paid","data":{}}'
        t = "1700000000"
        message_id = "evt-test"
        signature = base64.b64encode(hmac.new(key, (message_id + "." + t + ".").encode() + body, hashlib.sha256).digest()).decode()
        headers = {"webhook-id": message_id, "webhook-timestamp": t, "webhook-signature": "v2,invalid v1," + signature}
        self.assertTrue(verify_webhook(body, headers, secret, now=int(t)))
        self.assertFalse(verify_webhook(body + b" ", headers, secret, now=int(t)))
        self.assertFalse(verify_webhook(body, headers, secret, now=int(t) + 301))
        self.assertFalse(verify_webhook(body, headers, "invalid-secret", now=int(t)))
        self.assertFalse(verify_webhook(body, {}, secret, now=int(t)))


if __name__ == "__main__":
    unittest.main()
