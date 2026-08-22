"""
Safaricom M-Pesa Daraja API integration.

Hard rule enforced here: MOCK_MODE is only ever True outside
production (see config.py's Settings.mpesa_mock_mode, which is
hard-wired to False whenever ENV=production, and production startup
already refuses to boot without real Daraja credentials -- this
module's own check is a second, independent line of defense).

Setup instructions:
  1. Create an app at https://developer.safaricom.co.ke and get your
     Consumer Key / Consumer Secret (sandbox first, then production).
  2. Set MPESA_CONSUMER_KEY, MPESA_CONSUMER_SECRET, MPESA_SHORTCODE,
     MPESA_PASSKEY, MPESA_CALLBACK_URL, MPESA_ENV as environment
     variables (see .env.example).
"""
import base64
import logging
import re
from datetime import datetime

import requests

from .config import settings

logger = logging.getLogger("kenya_eats.mpesa")

BASE_URL = (
    "https://sandbox.safaricom.co.ke"
    if settings.MPESA_ENV == "sandbox"
    else "https://api.safaricom.co.ke"
)

_PHONE_RE = re.compile(r"^(?:254|0)?(7\d{8}|1\d{8})$")


class InvalidPhoneNumberError(ValueError):
    pass


class MpesaProductionMisconfigured(RuntimeError):
    pass


def normalize_kenyan_phone(raw: str) -> str:
    """
    Accepts 07XXXXXXXX, 01XXXXXXXX, 254XXXXXXXXX, +254XXXXXXXXX and
    returns the canonical 2547XXXXXXXX / 2541XXXXXXXX form Daraja
    expects. Raises InvalidPhoneNumberError for anything else --
    silently accepting a malformed number would mean sending an STK
    push that can never be completed, or worse, to the wrong person.
    """
    if not raw:
        raise InvalidPhoneNumberError("Phone number is required")
    cleaned = raw.strip().replace(" ", "").replace("-", "")
    if cleaned.startswith("+"):
        cleaned = cleaned[1:]

    match = _PHONE_RE.match(cleaned)
    if not match:
        raise InvalidPhoneNumberError(
            f"'{raw}' is not a valid Kenyan phone number (expected 07XXXXXXXX, 01XXXXXXXX, or 254XXXXXXXXX)"
        )
    return "254" + match.group(1)


def _get_access_token() -> str:
    resp = requests.get(
        f"{BASE_URL}/oauth/v1/generate?grant_type=client_credentials",
        auth=(settings.MPESA_CONSUMER_KEY, settings.MPESA_CONSUMER_SECRET),
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


def _password_and_timestamp():
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    raw = f"{settings.MPESA_SHORTCODE}{settings.MPESA_PASSKEY}{timestamp}"
    password = base64.b64encode(raw.encode()).decode()
    return password, timestamp


def initiate_stk_push(phone: str, amount, order_id: str, account_ref: str = "KenyaEats") -> dict:
    """
    Trigger an STK push prompt on the customer's phone.
    Returns {"checkout_request_id": str, "merchant_request_id": str|None, "status": "pending"|"mock"}

    IMPORTANT: this function only *initiates* payment. It must never be
    interpreted by callers as payment success -- that only happens when
    the callback (or a verified status query) confirms it. See
    app/routers/orders.py.
    """
    normalized_phone = normalize_kenyan_phone(phone)

    if settings.mpesa_mock_mode:
        logger.warning("mpesa_mock_mode order_id=%s amount=%s", order_id, amount)
        return {
            "checkout_request_id": f"mock-{order_id}",
            "merchant_request_id": f"mock-merchant-{order_id}",
            "status": "mock",
            "message": (
                "M-Pesa credentials not configured -- running in mock mode. "
                "This is only permitted outside production."
            ),
        }

    if settings.is_production and not (
        settings.MPESA_CONSUMER_KEY and settings.MPESA_CONSUMER_SECRET and settings.MPESA_PASSKEY
    ):
        # Should be unreachable (startup validation already blocks this),
        # kept as defense in depth.
        raise MpesaProductionMisconfigured("Refusing to process a real payment without M-Pesa credentials")

    token = _get_access_token()
    password, timestamp = _password_and_timestamp()

    payload = {
        "BusinessShortCode": settings.MPESA_SHORTCODE,
        "Password": password,
        "Timestamp": timestamp,
        "TransactionType": "CustomerPayBillOnline",
        "Amount": int(round(float(amount))),
        "PartyA": normalized_phone,
        "PartyB": settings.MPESA_SHORTCODE,
        "PhoneNumber": normalized_phone,
        "CallBackURL": settings.MPESA_CALLBACK_URL,
        "AccountReference": account_ref,
        "TransactionDesc": f"Order {order_id}",
    }
    headers = {"Authorization": f"Bearer {token}"}

    logger.info("mpesa_stk_push_initiated order_id=%s amount=%s", order_id, amount)  # never log token/payload

    resp = requests.post(
        f"{BASE_URL}/mpesa/stkpush/v1/processrequest",
        json=payload,
        headers=headers,
        timeout=15,
    )
    resp.raise_for_status()
    data = resp.json()
    return {
        "checkout_request_id": data.get("CheckoutRequestID"),
        "merchant_request_id": data.get("MerchantRequestID"),
        "status": "pending",
    }
