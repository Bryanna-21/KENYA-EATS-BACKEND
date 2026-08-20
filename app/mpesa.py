"""
Safaricom M-Pesa Daraja API integration.

This wraps the STK Push ("Lipa na M-Pesa Online") flow that prompts a
customer's phone for their M-Pesa PIN at checkout.

To go live:
  1. Create an app at https://developer.safaricom.co.ke and get your
     Consumer Key / Consumer Secret (sandbox first, then production).
  2. Set these environment variables:
       MPESA_CONSUMER_KEY
       MPESA_CONSUMER_SECRET
       MPESA_SHORTCODE          (paybill/till number, sandbox default: 174379)
       MPESA_PASSKEY            (from the Daraja portal)
       MPESA_CALLBACK_URL       (a public HTTPS URL Safaricom can reach —
                                  e.g. https://api.yourapp.co.ke/payments/mpesa/callback)
       MPESA_ENV                "sandbox" or "production"
  3. Point the frontend's checkout button at POST /orders, which
     internally calls initiate_stk_push() below.

Without real credentials set, this module runs in MOCK MODE: it
simulates a successful STK push so the rest of the app (order flow,
admin dashboards, AI layer) can be built and demoed end-to-end
without a Safaricom account.
"""
import base64
import os
from datetime import datetime
from typing import Optional

import requests

MPESA_ENV = os.getenv("MPESA_ENV", "sandbox")
CONSUMER_KEY = os.getenv("MPESA_CONSUMER_KEY")
CONSUMER_SECRET = os.getenv("MPESA_CONSUMER_SECRET")
SHORTCODE = os.getenv("MPESA_SHORTCODE", "174379")
PASSKEY = os.getenv("MPESA_PASSKEY")
CALLBACK_URL = os.getenv("MPESA_CALLBACK_URL", "https://example.com/payments/mpesa/callback")

BASE_URL = (
    "https://sandbox.safaricom.co.ke"
    if MPESA_ENV == "sandbox"
    else "https://api.safaricom.co.ke"
)

MOCK_MODE = not (CONSUMER_KEY and CONSUMER_SECRET and PASSKEY)


def _get_access_token() -> str:
    resp = requests.get(
        f"{BASE_URL}/oauth/v1/generate?grant_type=client_credentials",
        auth=(CONSUMER_KEY, CONSUMER_SECRET),
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


def _password_and_timestamp():
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    raw = f"{SHORTCODE}{PASSKEY}{timestamp}"
    password = base64.b64encode(raw.encode()).decode()
    return password, timestamp


def initiate_stk_push(phone: str, amount: float, order_id: str, account_ref: str = "KenyaEats") -> dict:
    """
    Trigger an STK push prompt on the customer's phone.
    Returns a dict with at least: {"checkout_request_id": str, "status": "pending"|"mock"}
    """
    if MOCK_MODE:
        # Simulated success so the order flow can proceed in dev/demo.
        return {
            "checkout_request_id": f"mock-{order_id}",
            "status": "mock",
            "message": (
                "M-Pesa credentials not configured — running in mock mode. "
                "Set MPESA_CONSUMER_KEY / MPESA_CONSUMER_SECRET / MPESA_PASSKEY "
                "to enable real STK push payments."
            ),
        }

    token = _get_access_token()
    password, timestamp = _password_and_timestamp()

    # Normalize phone to 2547XXXXXXXX format expected by Daraja.
    normalized = phone.strip().replace("+", "")
    if normalized.startswith("0"):
        normalized = "254" + normalized[1:]

    payload = {
        "BusinessShortCode": SHORTCODE,
        "Password": password,
        "Timestamp": timestamp,
        "TransactionType": "CustomerPayBillOnline",
        "Amount": int(round(amount)),
        "PartyA": normalized,
        "PartyB": SHORTCODE,
        "PhoneNumber": normalized,
        "CallBackURL": CALLBACK_URL,
        "AccountReference": account_ref,
        "TransactionDesc": f"Order {order_id}",
    }
    headers = {"Authorization": f"Bearer {token}"}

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
        "status": "pending",
        "raw": data,
    }
