from app import models
from tests.conftest import make_user, make_hotel, make_menu_item, login_headers


def _deliver_an_order(client, db_session, cust_email, vendor_email):
    vendor = make_user(db_session, models.UserRole.vendor, vendor_email)
    hotel = make_hotel(db_session, vendor)
    item = make_menu_item(db_session, hotel)
    make_user(db_session, models.UserRole.customer, cust_email)
    cust_headers = login_headers(client, cust_email)
    vendor_headers = login_headers(client, vendor_email)

    order_resp = client.post("/orders", json={
        "hotel_id": hotel.id,
        "items": [{"menu_item_id": item.id, "quantity": 1}],
        "delivery_address": "Somewhere",
        "payment_method": "cash_on_delivery",
    }, headers=cust_headers)
    order_id = order_resp.json()["id"]

    for status in ["accepted", "preparing", "ready_for_pickup"]:
        client.patch(f"/orders/{order_id}/status", json={"status": status}, headers=vendor_headers)

    make_user(db_session, models.UserRole.rider, f"rider_{cust_email}")
    rider_headers = login_headers(client, f"rider_{cust_email}")
    rider = db_session.query(models.User).filter_by(email=f"rider_{cust_email}").first()
    client.post(f"/orders/{order_id}/assign-rider", json={"rider_id": rider.id}, headers=vendor_headers)
    for status in ["picked_up", "in_transit", "delivered"]:
        client.patch(f"/orders/{order_id}/status", json={"status": status}, headers=rider_headers)

    return order_id, hotel, cust_headers


def test_cannot_review_undelivered_order(client, db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "undel_v@example.com")
    hotel = make_hotel(db_session, vendor)
    item = make_menu_item(db_session, hotel)
    make_user(db_session, models.UserRole.customer, "undel_c@example.com")
    headers = login_headers(client, "undel_c@example.com")

    order_resp = client.post("/orders", json={
        "hotel_id": hotel.id,
        "items": [{"menu_item_id": item.id, "quantity": 1}],
        "delivery_address": "Somewhere",
        "payment_method": "cash_on_delivery",
    }, headers=headers)
    order_id = order_resp.json()["id"]

    resp = client.post("/reviews", json={"order_id": order_id, "rating": 5}, headers=headers)
    assert resp.status_code == 400


def test_cannot_review_someone_elses_order(client, db_session):
    order_id, hotel, owner_headers = _deliver_an_order(client, db_session, "revowner@example.com", "revvendor@example.com")
    make_user(db_session, models.UserRole.customer, "revintruder@example.com")
    intruder_headers = login_headers(client, "revintruder@example.com")

    resp = client.post("/reviews", json={"order_id": order_id, "rating": 1, "comment": "not mine"}, headers=intruder_headers)
    assert resp.status_code == 403


def test_can_review_own_delivered_order(client, db_session):
    order_id, hotel, headers = _deliver_an_order(client, db_session, "gooddeliv@example.com", "gooddelivv@example.com")
    resp = client.post("/reviews", json={"order_id": order_id, "rating": 5, "comment": "Great!"}, headers=headers)
    assert resp.status_code == 201


def test_cannot_review_same_order_twice(client, db_session):
    order_id, hotel, headers = _deliver_an_order(client, db_session, "twicedeliv@example.com", "twicedelivv@example.com")
    first = client.post("/reviews", json={"order_id": order_id, "rating": 4}, headers=headers)
    assert first.status_code == 201
    second = client.post("/reviews", json={"order_id": order_id, "rating": 2}, headers=headers)
    assert second.status_code == 409


def test_review_rating_out_of_range_rejected(client, db_session):
    order_id, hotel, headers = _deliver_an_order(client, db_session, "badrating@example.com", "badratingv@example.com")
    resp = client.post("/reviews", json={"order_id": order_id, "rating": 7}, headers=headers)
    assert resp.status_code == 422
