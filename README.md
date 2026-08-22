# Kenya Eats — Backend

FastAPI backend for a multi-vendor food delivery platform, hardened
for production use: real payment reconciliation, an explicit order
state machine, RBAC enforced server-side, and a financial ledger that
doesn't rely on floating-point arithmetic.

## Quick start (development)

```bash
cd backend
python3 -m venv venv && source venv/bin/activate
pip install -r requirements-dev.txt   # includes requirements.txt + test tooling
cp .env.example .env                  # defaults are safe for local dev as-is

alembic upgrade head                  # create schema via migrations
python -m app.seed                    # ~100 demo hotels across 10 towns (dev/test only)
uvicorn app.main:app --reload --port 8000
```

Docs at `http://localhost:8000/docs` (disabled automatically when `ENV=production`).

Demo accounts (seed script, refuses to run when `ENV=production`):

| Role | Email | Password |
|---|---|---|
| Admin | admin@kenyaeats.co.ke | admin123 |
| Customer | customer@kenyaeats.co.ke | customer123 |
| Vendor | vendor0@kenyaeats.co.ke (also vendor1, vendor2, ...) | vendor123 |

## Architecture

```
app/
  config.py             Centralized, validated settings. Production
                         FAILS FAST on missing/weak secrets, missing
                         CORS origins, missing M-Pesa creds.
  database.py            SQLAlchemy engine/session; explicit rollback
                         on exception (not just implicit close-rollback).
  models.py               ORM models. Money is Numeric(12,2) + Decimal
                         everywhere, never float. See PaymentTransaction,
                         LedgerEntry, OrderStatusHistory, RefreshToken,
                         AuditLog for the financial/audit layer.
  money.py                Decimal rounding helper (ROUND_HALF_UP, 2dp).
  order_state_machine.py  Single source of truth for legal order status
                         transitions and which role may perform each.
  auth.py                  Short-lived JWT access tokens + revocable,
                         rotating refresh tokens. Login lockout.
  mpesa.py                 Daraja STK Push integration. Strict Kenyan
                         phone validation. Mock mode only outside
                         production (enforced in two independent places).
  rate_limit.py            In-process sliding-window limiter (see
                         Limitations below).
  security_headers.py     CSP/HSTS/X-Frame-Options/etc.
  logging_config.py       Structured logs with per-request correlation IDs.
  audit.py                 Append-only AuditLog helper.
  routers/                 One file per resource; every mutating
                         endpoint checks ownership/role server-side.
alembic/                   Migrations. See note below.
tests/                      pytest suite (see Testing below).
```

## Payment integrity (M-Pesa)

The core guarantee: **an order is never marked `paid` because a
payment was merely initiated.** The flow is:

1. `POST /orders` with `payment_method: mpesa` creates the order in
   `pending_payment`, creates a `PaymentTransaction` row
   (`status=initiated`), then calls Daraja's STK Push.
2. Safaricom's callback hits `POST /orders/mpesa/callback`.
3. The callback looks up the transaction by `CheckoutRequestID`,
   verifies the **paid amount matches the order total**, and only
   then moves the order to `paid` and writes ledger entries. A
   mismatched amount fails the transaction instead.
4. The callback is idempotent: if Safaricom retries the same callback
   (it does this), the second call is a no-op because the transaction
   is already in a terminal state.

`PaymentTransaction`, not `Order.payment_status`, is the source of
truth for what actually happened with money.

## Financial ledger

Every successful payment produces separate `LedgerEntry` rows:
`customer_payment`, `platform_commission`, `vendor_payout`,
`delivery_fee`. "How much do we owe vendor X" is a query
(`GET /admin/hotels/{id}/ledger`), not a guess derived from order
status. `PLATFORM_COMMISSION_RATE` (default 0.15) is configurable via
env. All amounts are `Decimal`, rounded HALF_UP to 2dp at the point
they're computed (see `app/money.py`) — never float.

## Order lifecycle

`app/order_state_machine.py` defines every legal transition and which
role may perform it. `PATCH /orders/{id}/status` and all other status
changes go through one function (`_apply_transition` in
`routers/orders.py`) that validates the move and records it in
`OrderStatusHistory` before applying it. Illegal transitions return
409; unauthorized ones return 403. Cash-on-delivery orders skip the
`paid` step (there's no online payment event) and go straight from
`pending_payment` to `accepted` on vendor action.

## Migrations

```bash
alembic upgrade head          # apply
alembic revision --autogenerate -m "description"   # after changing models.py
```

**Disclosure:** the initial migration (`alembic/versions/0001_initial_schema.py`)
was hand-written from `models.py` because the environment this was
built in had no network access to install SQLAlchemy/Alembic and run
real autogenerate. Before trusting it in a real deployment, run
`alembic revision --autogenerate` against a throwaway Postgres
database and confirm it reports no additional changes — if it doesn't,
apply the diff it generates instead of trusting the hand-written file.

## Testing

```bash
pip install -r requirements-dev.txt
pytest -v
pytest --cov=app --cov-report=term-missing
```

**Disclosure:** this test suite (`tests/`) was written but **could not
be executed** in the sandbox this was built in — no network access to
install `fastapi`/`pytest`/`sqlalchemy`. Every test was written against
the actual endpoint behavior in the router code, and one real bug was
found and fixed in the process of writing them (`get_db()` didn't
explicitly roll back on exception — see `app/database.py`), but "I
wrote correct-looking tests" is not the same claim as "these tests
pass." Run them before deploying anything this covers.

Covered: registration/login/lockout, refresh token rotation and reuse
detection, RBAC/IDOR across all four roles, order creation validation,
the full M-Pesa callback flow (success, amount mismatch,
duplicate/idempotency, malformed payload, unknown transaction),
illegal state transitions, review eligibility, AI endpoint rate
limiting and input caps, and database-level constraint enforcement.

## Rate limiting — known limitation

`app/rate_limit.py` is an in-process sliding-window limiter with no
external dependency, so local dev never needs Redis running. **This
is single-instance-safe only.** Run `uvicorn --workers 4` (as the
provided `Dockerfile` does) or scale horizontally, and each worker/
instance has independent counters — effective limits multiply by
worker count. For real multi-instance production traffic, swap the
`_buckets` dict in `RateLimiter` for Redis (`INCR` + `EXPIRE`) behind
the same `check()` interface; nothing above that module needs to change.

## Environment variables

See `.env.example` for the full list with descriptions. Production
(`ENV=production`) fails fast at startup if `JWT_SECRET` is missing/
weak, `CORS_ALLOWED_ORIGINS` is unset, M-Pesa credentials are missing,
`MPESA_CALLBACK_URL` isn't HTTPS, or `ALLOW_SEED_IN_PRODUCTION=true`.

## Deployment

```bash
docker build -t kenya-eats-backend .
docker run -p 8000:8000 --env-file .env kenya-eats-backend
```

The `Dockerfile` runs Alembic migrations before starting Uvicorn with
4 workers (no `--reload`), as a non-root user, with a `/health`
container healthcheck. `.github/workflows/ci.yml` lints, tests, and
does a dependency vulnerability scan on every PR/push touching `backend/`.

## Known remaining risks

- **Rate limiter is per-process** (see above) — needs Redis before
  horizontal scaling.
- **No automated security-scanning tests** (IDOR fuzzing, JWT
  tampering beyond the basic case, SQLi attempts) beyond what's in
  `tests/test_rbac.py` and `tests/test_auth.py` — the brief's
  "Phase 13" security test suite was not built out to full depth.
- **Test suite is unexecuted** in this environment — treat as
  "written, not verified" until you run it.
- **Hand-written initial migration** — verify against real
  autogenerate before production use (see Migrations above).
- **No refund endpoint** — `LedgerEntryType.refund` and
  `OrderStatus.refunded` exist in the model/state machine, but there's
  no API route that actually triggers a refund via the M-Pesa
  reversal API. Would need Daraja's B2C/reversal integration.
- **No admin-initiated password reset / forgot-password flow** —
  registration and login are hardened, but there's no
  `POST /auth/forgot-password` endpoint yet.
