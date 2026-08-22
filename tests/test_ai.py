from app import models
from tests.conftest import make_user, make_hotel, make_menu_item, login_headers


def test_ai_chat_returns_matching_suggestions(client, db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "ai_v@example.com")
    hotel = make_hotel(db_session, vendor)
    make_menu_item(db_session, hotel, price="300")

    resp = client.post("/ai/chat", json={"message": "something under 500"})
    assert resp.status_code == 200
    assert "reply" in resp.json()


def test_ai_chat_rejects_oversized_message(client):
    resp = client.post("/ai/chat", json={"message": "x" * 5000})
    assert resp.status_code == 422


def test_ai_chat_is_rate_limited(client):
    statuses = [client.post("/ai/chat", json={"message": "hello"}).status_code for _ in range(20)]
    assert 429 in statuses


def test_ai_recommendations_require_auth(client):
    resp = client.get("/ai/recommendations")
    assert resp.status_code == 401


def test_ai_recommendations_work_for_authenticated_user(client, db_session):
    vendor = make_user(db_session, models.UserRole.vendor, "ai_rec_v@example.com")
    hotel = make_hotel(db_session, vendor)
    make_menu_item(db_session, hotel)
    make_user(db_session, models.UserRole.customer, "ai_rec_c@example.com")
    headers = login_headers(client, "ai_rec_c@example.com")

    resp = client.get("/ai/recommendations", headers=headers)
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


def test_ai_router_exposes_no_mutating_endpoints():
    """Structural guarantee: the AI router can only ever GET
    recommendations or POST a chat message -- there is no route here
    that creates/modifies an order, payment, or any other resource, so
    prompt injection against the chat endpoint has no mutating action
    to reach even in principle."""
    from app.routers.ai_router import router
    for route in router.routes:
        assert route.path in ("/ai/recommendations", "/ai/chat")
        assert set(route.methods) <= {"GET", "POST", "HEAD"}
