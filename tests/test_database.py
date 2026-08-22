import pytest
from sqlalchemy.exc import IntegrityError

from app import models
from tests.conftest import make_user, make_hotel


def test_duplicate_email_violates_unique_constraint(db_session):
    make_user(db_session, models.UserRole.customer, "unique@example.com")
    dupe = models.User(
        name="Dupe", email="unique@example.com", hashed_password="x", role=models.UserRole.customer,
    )
    db_session.add(dupe)
    with pytest.raises(IntegrityError):
        db_session.commit()


def test_menu_item_price_must_be_positive(db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "priceck_v@example.com")
    hotel = make_hotel(db_session, vendor)
    bad_item = models.MenuItem(hotel_id=hotel.id, name="Free Food", price=0)
    db_session.add(bad_item)
    with pytest.raises(IntegrityError):
        db_session.commit()


def test_review_rating_check_constraint(db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "ratingck_v@example.com")
    hotel = make_hotel(db_session, vendor)
    customer = make_user(db_session, models.UserRole.customer, "ratingck_c@example.com")
    order = models.Order(
        customer_id=customer.id, hotel_id=hotel.id, delivery_address="x",
        status=models.OrderStatus.delivered, subtotal=100, total_amount=100,
    )
    db_session.add(order)
    db_session.commit()

    bad_review = models.Review(user_id=customer.id, hotel_id=hotel.id, order_id=order.id, rating=99)
    db_session.add(bad_review)
    with pytest.raises(IntegrityError):
        db_session.commit()


def test_review_order_id_is_unique_at_db_level(db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "revuniq_v@example.com")
    hotel = make_hotel(db_session, vendor)
    customer = make_user(db_session, models.UserRole.customer, "revuniq_c@example.com")
    order = models.Order(
        customer_id=customer.id, hotel_id=hotel.id, delivery_address="x",
        status=models.OrderStatus.delivered, subtotal=100, total_amount=100,
    )
    db_session.add(order)
    db_session.commit()

    db_session.add(models.Review(user_id=customer.id, hotel_id=hotel.id, order_id=order.id, rating=5))
    db_session.commit()

    db_session.add(models.Review(user_id=customer.id, hotel_id=hotel.id, order_id=order.id, rating=1))
    with pytest.raises(IntegrityError):
        db_session.commit()


def test_order_item_quantity_must_be_positive(db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "oiqty_v@example.com")
    hotel = make_hotel(db_session, vendor)
    customer = make_user(db_session, models.UserRole.customer, "oiqty_c@example.com")
    order = models.Order(customer_id=customer.id, hotel_id=hotel.id, delivery_address="x")
    db_session.add(order)
    db_session.commit()

    bad_line = models.OrderItem(
        order_id=order.id, menu_item_id="does-not-matter", name_snapshot="x",
        price_snapshot=100, quantity=-1,
    )
    db_session.add(bad_line)
    with pytest.raises(IntegrityError):
        db_session.commit()


def test_transaction_rollback_leaves_no_partial_order(db_session, client):
    """If order creation fails partway through (e.g. an invalid item
    partway through the cart), no partial Order row should remain."""
    vendor = make_user(db_session, models.UserRole.vendor, "rollback_v@example.com")
    hotel = make_hotel(db_session, vendor)
    from tests.conftest import make_menu_item, login_headers
    good_item = make_menu_item(db_session, hotel, price="100")
    make_user(db_session, models.UserRole.customer, "rollback_c@example.com")
    headers = login_headers(client, "rollback_c@example.com")

    before_count = db_session.query(models.Order).count()

    resp = client.post("/orders", json={
        "hotel_id": hotel.id,
        "items": [
            {"menu_item_id": good_item.id, "quantity": 1},
            {"menu_item_id": "nonexistent-item-id", "quantity": 1},
        ],
        "delivery_address": "Somewhere",
        "payment_method": "cash_on_delivery",
    }, headers=headers)
    assert resp.status_code == 400

    after_count = db_session.query(models.Order).count()
    assert after_count == before_count
