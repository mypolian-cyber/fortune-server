# Huamo / PortOne V2 payment recovery

## Deploy gate (important)

The live JavaScript bundle inspected on 2026-12-26 does not match the current GitHub main branch.
Reconcile the actual Lightsail checkout first; do **not** replace the server working tree with this branch.
In particular the live build includes store-related referral/channel state not present in GitHub main.
Preserve current environment, channel, store attribution, prices, and other local modifications.

## Changes

- Validate PortOne REST V2 payment ID, store, status, currency, original order amount and LIVE/TEST channel. Do not trust a browser-supplied amount or service type.
- Confirm and record the prepared order and unified payment in one database transaction, with a PostgreSQL row lock and idempotent duplicate handling. An existing legacy empty order ID is repaired only for the same verified payment key and matching service/amount.
- Signatures on optional PortOne V2 (2024-04-25 JSON) Transaction.Paid webhooks are verified; then the service re-queries PortOne. This is not a webhook registration or a replacement for refund/cancellation reconciliation.
- Persist all four product inputs in the current browser session before opening PortOne. Preserve order ID/context on errors, retry confirmation or result delivery without another charge, accept V2 paymentId and legacy payment_id on redirect. If the browser context truly disappeared, confirm the payment but do not fabricate content; customer support must restore it.
- Same-day repeat access for year_full/life uses a receipt reference revalidated by the server, not a mutable paid flag. The old paid flag does not prove a payment; legacy customers need their receipt/order reconciled.
- Home, result cards and checkout show server prices; current environment prices are not changed. The terms/privacy price and PG references are factual edits only and should be reviewed before publication.

## Configuration checklist (never print secrets)

- `PORTONE_SECRET_KEY`: V2 API secret, configured in the actual systemd environment or protected environment file.
- `PORTONE_STORE_ID`: same store ID as the production card channel.
- `VITE_PORTONE_CHANNEL_KEY_CARD`: production public browser channel key; preserve the current value during rebuild.
- `PORTONE_CHANNEL_TYPE=LIVE` (default). Use TEST only in a separate sandbox with test channel and API credentials.
- Price environment variables `PRICE_YEAR_FULL`, `PRICE_LIFE`, `PRICE_GOONGHAP`, `PRICE_YUKSYO`: preserve the current values.
- Optional `PORTONE_WEBHOOK_SECRET`: the PortOne V2 webhook signing secret, set server-side only. Register `https://fortune.adelante-properties.com/api/payment/webhook` for V2 JSON / 2024-04-25 events **after** deployed endpoint and credentials have been validated with the console. No secret should be committed or placed in frontend assets.
- Confirm the actual reverse proxy serves the SPA from `/payment/redirect` (including query parameters).
- Back up database and code. Check actual production schema and constraints before restarting the service.

## Safe tests

```sh
python -m pip install -r requirements-test.txt
python -m unittest discover -s tests -v
cd frontend
npm ci
node --test tests/*.test.mjs
npm run build
```

Tests use mocked PortOne calls and a disposable in-memory SQLite database; no customer transactions or refunds are executed. PostgreSQL row locking must still be verified in the actual staging DB.

## Production validation before declaring completion

1. Compare deployed source and working tree to this branch; port changes without overwriting local production functionality.
2. Confirm configuration presence (not values), price API for all four products, server health and matching store/channel.
3. Run sandbox/TEST-channel payment, redirect (PC, Android, iOS), cancel, retry, and callback/webhook duplication. Verify a single completed payment and one unified record, and delivery of all four results.
4. Verify there are no duplicate records for a payment ID and no completed PG payments missing from local DB. Compare masked identifiers/status/amounts without exposing customer data.
5. Reconcile old inconsistent records only after authoritative PortOne lookup. Do not blindly mark pending records complete, automatically charge or refund. Notify support for any paid-but-undelivered order.
6. Confirm the separate paid-content authorization issue: calculation endpoints in the GitHub base do not enforce server-side entitlement. The recovery patch does not alter the existing multi-channel calculation APIs. Harden with actual production route and client compatibility review before relying on them as a paywall.

No real payment or refund should be initiated by these tests.
