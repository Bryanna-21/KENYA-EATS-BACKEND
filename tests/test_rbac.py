from app import models
from tests.conftest import make_user, make_hotel, login_headers


def test_customer_cannot_create_hotel(client, db_session):
    make_user(db_session, models.UserRole.customer, "cust1@example.com")
    headers = login_headers(client, "cust1@example.com")
    resp = client.post("/hotels", json={"name": "Sneaky Hotel", "town": "Nairobi"}, headers=headers)
    assert resp.status_code == 403


def test_vendor_created_hotel_starts_pending_not_public(client, db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "v1@example.com")
    headers = login_headers(client, "v1@example.com")
    resp = client.post("/hotels", json={"name": "New Spot", "town": "Nairobi"}, headers=headers)
    assert resp.status_code == 201
    assert resp.json()["is_approved"] is False

    public_list = client.get("/hotels").json()
    assert not any(h["name"] == "New Spot" for h in public_list)


def test_vendor_cannot_edit_another_vendors_hotel(client, db_session):
    vendor_a = make_user(db_session, models.UserRole.vendor, "va@example.com")
    vendor_b = make_user(db_session, models.UserRole.vendor, "vb@example.com")
    hotel = make_hotel(db_session, vendor_a)

    headers_b = login_headers(client, "vb@example.com")
    resp = client.patch(f"/hotels/{hotel.id}", json={"name": "Hijacked"}, headers=headers_b)
    assert resp.status_code == 403


def test_vendor_cannot_approve_own_hotel(client, db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "selfapprove@example.com")
    hotel = make_hotel(db_session, vendor, approved=False)
    headers = login_headers(client, "selfapprove@example.com")
    # The general PATCH endpoint no longer accepts a status field at all --
    # approval only happens via the dedicated admin-only endpoint.
    resp = client.post(
        f"/hotels/{hotel.id}/status", json={"status": "approved"}, headers=headers
    )
    assert resp.status_code == 403


def test_admin_can_approve_hotel(client, db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "toapprove@example.com")
    make_user(db_session, models.UserRole.admin, "admin1@example.com")
    hotel = make_hotel(db_session, vendor, approved=False)

    admin_headers = login_headers(client, "admin1@example.com")
    resp = client.post(f"/hotels/{hotel.id}/status", json={"status": "approved"}, headers=admin_headers)
    assert resp.status_code == 200
    assert resp.json()["is_approved"] is True


def test_vendor_cannot_add_menu_item_to_other_vendors_hotel(client, db_session):
    vendor_a = make_user(db_session, models.UserRole.vendor, "menu_va@example.com")
    vendor_b = make_user(db_session, models.UserRole.vendor, "menu_vb@example.com")
    hotel = make_hotel(db_session, vendor_a)

    headers_b = login_headers(client, "menu_vb@example.com")
    resp = client.post(
        f"/hotels/{hotel.id}/menu",
        json={"name": "Stolen Dish", "price": 100},
        headers=headers_b,
    )
    assert resp.status_code == 403


def test_customer_cannot_view_another_customers_order(client, db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "orderowner_v@example.com")
    hotel = make_hotel(db_session, vendor)
    from tests.conftest import make_menu_item
    item = make_menu_item(db_session, hotel)

    customer_a = make_user(db_session, models.UserRole.customer, "orderowner_a@example.com")
    customer_b = make_user(db_session, models.UserRole.customer, "orderowner_b@example.com")

    headers_a = login_headers(client, "orderowner_a@example.com")
    create_resp = client.post("/orders", json={
        "hotel_id": hotel.id,
        "items": [{"menu_item_id": item.id, "quantity": 1}],
        "delivery_address": "Somewhere, Nairobi",
        "payment_method": "cash_on_delivery",
    }, headers=headers_a)
    assert create_resp.status_code == 201
    order_id = create_resp.json()["id"]

    headers_b = login_headers(client, "orderowner_b@example.com")
    resp = client.get(f"/orders/{order_id}", headers=headers_b)
    assert resp.status_code == 403


def test_rider_cannot_view_unassigned_order(client, db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "riderv@example.com")
    hotel = make_hotel(db_session, vendor)
    from tests.conftest import make_menu_item
    item = make_menu_item(db_session, hotel)
    customer = make_user(db_session, models.UserRole.customer, "ridercust@example.com")
    make_user(db_session, models.UserRole.rider, "unassignedrider@example.com")

    headers_cust = login_headers(client, "ridercust@example.com")
    create_resp = client.post("/orders", json={
        "hotel_id": hotel.id,
        "items": [{"menu_item_id": item.id, "quantity": 1}],
        "delivery_address": "Somewhere, Nairobi",
        "payment_method": "cash_on_delivery",
    }, headers=headers_cust)
    order_id = create_resp.json()["id"]

    rider_headers = login_headers(client, "unassignedrider@example.com")
    resp = client.get(f"/orders/{order_id}", headers=rider_headers)
    assert resp.status_code == 403


def test_non_admin_cannot_access_admin_stats(client, db_session):
    make_user(db_session, models.UserRole.customer, "notadmin@example.com")
    headers = login_headers(client, "notadmin@example.com")
    resp = client.get("/admin/stats", headers=headers)
    assert resp.status_code == 403


def test_vendor_cannot_access_admin_stats(client, db_session):
    make_user(db_session, models.UserRole.vendor, "vendornotadmin@example.com")
    headers = login_headers(client, "vendornotadmin@example.com")
    resp = client.get("/admin/stats", headers=headers)
    assert resp.status_code == 403
