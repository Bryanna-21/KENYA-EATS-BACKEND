from app import models
from tests.conftest import make_user, make_hotel, make_menu_item, login_headers


def _place_cod_order(client, headers, hotel, item, quantity=1):
    return client.post("/orders", json={
        "hotel_id": hotel.id,
        "items": [{"menu_item_id": item.id, "quantity": quantity}],
        "delivery_address": "Kilimani, Nairobi",
        "payment_method": "cash_on_delivery",
    }, headers=headers)


def test_create_order_computes_totals_correctly(client, db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "totals_v@example.com")
    hotel = make_hotel(db_session, vendor, delivery_fee="150")
    item = make_menu_item(db_session, hotel, price="250")
    customer = make_user(db_session, models.UserRole.customer, "totals_c@example.com")
    headers = login_headers(client, "totals_c@example.com")

    resp = _place_cod_order(client, headers, hotel, item, quantity=3)
    assert resp.status_code == 201
    body = resp.json()
    assert body["subtotal"] == "750.00"
    assert body["delivery_fee"] == "150.00"
    assert body["total_amount"] == "900.00"


def test_create_order_rejects_unavailable_item(client, db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "unavail_v@example.com")
    hotel = make_hotel(db_session, vendor)
    item = make_menu_item(db_session, hotel, available=False)
    make_user(db_session, models.UserRole.customer, "unavail_c@example.com")
    headers = login_headers(client, "unavail_c@example.com")

    resp = _place_cod_order(client, headers, hotel, item)
    assert resp.status_code == 400


def test_create_order_rejects_below_minimum(client, db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "minorder_v@example.com")
    hotel = make_hotel(db_session, vendor, min_order="1000")
    item = make_menu_item(db_session, hotel, price="200")
    make_user(db_session, models.UserRole.customer, "minorder_c@example.com")
    headers = login_headers(client, "minorder_c@example.com")

    resp = _place_cod_order(client, headers, hotel, item, quantity=1)
    assert resp.status_code == 400


def test_create_order_rejects_closed_hotel(client, db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "closed_v@example.com")
    hotel = make_hotel(db_session, vendor)
    hotel.is_open = False
    db_session.commit()
    item = make_menu_item(db_session, hotel)
    make_user(db_session, models.UserRole.customer, "closed_c@example.com")
    headers = login_headers(client, "closed_c@example.com")

    resp = _place_cod_order(client, headers, hotel, item)
    assert resp.status_code == 400


def test_create_order_rejects_unapproved_hotel(client, db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "unapproved_v@example.com")
    hotel = make_hotel(db_session, vendor, approved=False)
    item = make_menu_item(db_session, hotel)
    make_user(db_session, models.UserRole.customer, "unapproved_c@example.com")
    headers = login_headers(client, "unapproved_c@example.com")

    resp = _place_cod_order(client, headers, hotel, item)
    assert resp.status_code == 400


def test_create_order_rejects_zero_quantity(client, db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "zeroqty_v@example.com")
    hotel = make_hotel(db_session, vendor)
    item = make_menu_item(db_session, hotel)
    make_user(db_session, models.UserRole.customer, "zeroqty_c@example.com")
    headers = login_headers(client, "zeroqty_c@example.com")

    resp = client.post("/orders", json={
        "hotel_id": hotel.id,
        "items": [{"menu_item_id": item.id, "quantity": 0}],
        "delivery_address": "Somewhere",
        "payment_method": "cash_on_delivery",
    }, headers=headers)
    assert resp.status_code == 422  # Pydantic Field(gt=0) rejects this before it hits the DB


def test_mpesa_order_requires_phone(client, db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "nophone_v@example.com")
    hotel = make_hotel(db_session, vendor)
    item = make_menu_item(db_session, hotel)
    make_user(db_session, models.UserRole.customer, "nophone_c@example.com")
    headers = login_headers(client, "nophone_c@example.com")

    resp = client.post("/orders", json={
        "hotel_id": hotel.id,
        "items": [{"menu_item_id": item.id, "quantity": 1}],
        "delivery_address": "Somewhere",
        "payment_method": "mpesa",
    }, headers=headers)
    assert resp.status_code == 400


def test_mpesa_order_stays_pending_payment_until_callback(client, db_session):
    """The core payment-integrity fix: initiating STK push must NOT
    mark the order paid."""
    vendor = make_user(db_session, models.UserRole.vendor, "mpesa_v@example.com")
    hotel = make_hotel(db_session, vendor)
    item = make_menu_item(db_session, hotel)
    make_user(db_session, models.UserRole.customer, "mpesa_c@example.com")
    headers = login_headers(client, "mpesa_c@example.com")

    resp = client.post("/orders", json={
        "hotel_id": hotel.id,
        "items": [{"menu_item_id": item.id, "quantity": 1}],
        "delivery_address": "Somewhere",
        "payment_method": "mpesa",
        "mpesa_phone": "0712345678",
    }, headers=headers)
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "pending_payment"
    assert body["payment_status"] == "pending"


def test_mpesa_callback_marks_order_paid_and_creates_ledger(client, db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "cb_v@example.com")
    hotel = make_hotel(db_session, vendor, delivery_fee="100")
    item = make_menu_item(db_session, hotel, price="500")
    make_user(db_session, models.UserRole.customer, "cb_c@example.com")
    headers = login_headers(client, "cb_c@example.com")

    order_resp = client.post("/orders", json={
        "hotel_id": hotel.id,
        "items": [{"menu_item_id": item.id, "quantity": 1}],
        "delivery_address": "Somewhere",
        "payment_method": "mpesa",
        "mpesa_phone": "0712345678",
    }, headers=headers)
    order_id = order_resp.json()["id"]

    tx = db_session.query(models.PaymentTransaction).filter_by(order_id=order_id).first()
    assert tx is not None
    checkout_id = tx.checkout_request_id  # "mock-<order_id>" in mock mode

    callback_payload = {
        "Body": {
            "stkCallback": {
                "CheckoutRequestID": checkout_id,
                "ResultCode": 0,
                "ResultDesc": "The service request is processed successfully.",
                "CallbackMetadata": {"Item": [
                    {"Name": "Amount", "Value": 600},
                    {"Name": "MpesaReceiptNumber", "Value": "TEST12345"},
                ]},
            }
        }
    }
    cb_resp = client.post("/orders/mpesa/callback", json=callback_payload)
    assert cb_resp.status_code == 200

    order_after = client.get(f"/orders/{order_id}", headers=headers).json()
    assert order_after["status"] == "paid"
    assert order_after["payment_status"] == "paid"

    ledger_rows = db_session.query(models.LedgerEntry).filter_by(order_id=order_id).all()
    entry_types = {r.entry_type.value for r in ledger_rows}
    assert "customer_payment" in entry_types
    assert "platform_commission" in entry_types
    assert "vendor_payout" in entry_types


def test_mpesa_callback_amount_mismatch_does_not_mark_paid(client, db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "mismatch_v@example.com")
    hotel = make_hotel(db_session, vendor, delivery_fee="100")
    item = make_menu_item(db_session, hotel, price="500")
    make_user(db_session, models.UserRole.customer, "mismatch_c@example.com")
    headers = login_headers(client, "mismatch_c@example.com")

    order_resp = client.post("/orders", json={
        "hotel_id": hotel.id,
        "items": [{"menu_item_id": item.id, "quantity": 1}],
        "delivery_address": "Somewhere",
        "payment_method": "mpesa",
        "mpesa_phone": "0712345678",
    }, headers=headers)
    order_id = order_resp.json()["id"]
    tx = db_session.query(models.PaymentTransaction).filter_by(order_id=order_id).first()

    callback_payload = {
        "Body": {"stkCallback": {
            "CheckoutRequestID": tx.checkout_request_id, "ResultCode": 0, "ResultDesc": "ok",
            "CallbackMetadata": {"Item": [{"Name": "Amount", "Value": 1}]},  # wrong amount
        }}
    }
    client.post("/orders/mpesa/callback", json=callback_payload)

    order_after = client.get(f"/orders/{order_id}", headers=headers).json()
    assert order_after["status"] == "pending_payment"  # NOT paid


def test_mpesa_callback_is_idempotent_against_duplicates(client, db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "idem_v@example.com")
    hotel = make_hotel(db_session, vendor, delivery_fee="0")
    item = make_menu_item(db_session, hotel, price="500")
    make_user(db_session, models.UserRole.customer, "idem_c@example.com")
    headers = login_headers(client, "idem_c@example.com")

    order_resp = client.post("/orders", json={
        "hotel_id": hotel.id,
        "items": [{"menu_item_id": item.id, "quantity": 1}],
        "delivery_address": "Somewhere",
        "payment_method": "mpesa",
        "mpesa_phone": "0712345678",
    }, headers=headers)
    order_id = order_resp.json()["id"]
    tx = db_session.query(models.PaymentTransaction).filter_by(order_id=order_id).first()

    callback_payload = {
        "Body": {"stkCallback": {
            "CheckoutRequestID": tx.checkout_request_id, "ResultCode": 0, "ResultDesc": "ok",
            "CallbackMetadata": {"Item": [
                {"Name": "Amount", "Value": 500}, {"Name": "MpesaReceiptNumber", "Value": "DUP123"},
            ]},
        }}
    }
    client.post("/orders/mpesa/callback", json=callback_payload)
    client.post("/orders/mpesa/callback", json=callback_payload)  # fired twice, as Safaricom sometimes does

    ledger_rows = db_session.query(models.LedgerEntry).filter_by(
        order_id=order_id, entry_type=models.LedgerEntryType.customer_payment
    ).all()
    assert len(ledger_rows) == 1  # NOT double-recorded


def test_unknown_checkout_request_id_does_not_crash(client):
    resp = client.post("/orders/mpesa/callback", json={
        "Body": {"stkCallback": {"CheckoutRequestID": "not-a-real-id", "ResultCode": 0, "ResultDesc": "ok"}}
    })
    assert resp.status_code == 200


def test_malformed_callback_returns_400(client):
    resp = client.post("/orders/mpesa/callback", json={"garbage": True})
    assert resp.status_code == 400


def test_illegal_status_transition_rejected(client, db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "illegal_v@example.com")
    hotel = make_hotel(db_session, vendor)
    item = make_menu_item(db_session, hotel)
    make_user(db_session, models.UserRole.customer, "illegal_c@example.com")
    cust_headers = login_headers(client, "illegal_c@example.com")
    vendor_headers = login_headers(client, "illegal_v@example.com")

    order_resp = _place_cod_order(client, cust_headers, hotel, item)
    order_id = order_resp.json()["id"]

    # pending_payment -> delivered is not a legal direct transition.
    resp = client.patch(f"/orders/{order_id}/status", json={"status": "delivered"}, headers=vendor_headers)
    assert resp.status_code == 409


def test_customer_cannot_mark_order_delivered(client, db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "custdeliver_v@example.com")
    hotel = make_hotel(db_session, vendor)
    item = make_menu_item(db_session, hotel)
    make_user(db_session, models.UserRole.customer, "custdeliver_c@example.com")
    cust_headers = login_headers(client, "custdeliver_c@example.com")
    vendor_headers = login_headers(client, "custdeliver_v@example.com")

    order_resp = _place_cod_order(client, cust_headers, hotel, item)
    order_id = order_resp.json()["id"]

    # Move it legitimately to a state closer to delivery via the vendor...
    client.patch(f"/orders/{order_id}/status", json={"status": "accepted"}, headers=vendor_headers)
    # ...then the CUSTOMER tries to jump straight to delivered themselves.
    resp = client.patch(f"/orders/{order_id}/status", json={"status": "delivered"}, headers=cust_headers)
    assert resp.status_code in (403, 409)


def test_cod_order_vendor_can_accept_directly(client, db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "codaccept_v@example.com")
    hotel = make_hotel(db_session, vendor)
    item = make_menu_item(db_session, hotel)
    make_user(db_session, models.UserRole.customer, "codaccept_c@example.com")
    cust_headers = login_headers(client, "codaccept_c@example.com")
    vendor_headers = login_headers(client, "codaccept_v@example.com")

    order_resp = _place_cod_order(client, cust_headers, hotel, item)
    order_id = order_resp.json()["id"]

    resp = client.patch(f"/orders/{order_id}/status", json={"status": "accepted"}, headers=vendor_headers)
    assert resp.status_code == 200
    assert resp.json()["status"] == "accepted"


def test_order_creation_is_rate_limited(client, db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "ratelimit_v@example.com")
    hotel = make_hotel(db_session, vendor)
    item = make_menu_item(db_session, hotel)
    make_user(db_session, models.UserRole.customer, "ratelimit_c@example.com")
    headers = login_headers(client, "ratelimit_c@example.com")

    statuses = [_place_cod_order(client, headers, hotel, item).status_code for _ in range(12)]
    assert 429 in statuses  # limit is 10/60s in ai_router/orders rate_limit config
