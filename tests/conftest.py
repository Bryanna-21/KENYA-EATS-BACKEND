import os

# Must be set BEFORE `app.config` (and therefore `app.main`) is imported
# anywhere, since Settings() validates at import time.
os.environ["ENV"] = "test"
os.environ["JWT_SECRET"] = "test-only-secret-" + "x" * 40
os.environ["DATABASE_URL"] = "sqlite:///./test_kenya_eats.db"
os.environ["CORS_ALLOWED_ORIGINS"] = "http://localhost:5173"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database import Base, get_db
from app.main import app
from app import models
from app.auth import hash_password

engine = create_engine(os.environ["DATABASE_URL"], connect_args={"check_same_thread": False})
TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


@pytest.fixture(scope="function", autouse=True)
def _reset_rate_limiter():
    """The rate limiter in app/rate_limit.py is a module-level
    singleton (by design, for a single process) -- without resetting
    it between tests, hits from one test's requests would leak into
    the next test and cause spurious 429s unrelated to what that test
    is actually checking."""
    from app.rate_limit import limiter
    limiter._buckets.clear()
    yield
    limiter._buckets.clear()


@pytest.fixture(scope="function")
def db_session():
    Base.metadata.create_all(bind=engine)
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture
def client(db_session):
    def override_get_db():
        try:
            yield db_session
        except Exception:
            db_session.rollback()
            raise
        # Deliberately no close() here -- the db_session fixture owns
        # that lifecycle so the test can keep querying the same
        # session after the request completes.

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


DEFAULT_PASSWORD = "TestPass123!"


def make_user(db_session, role, email, password=DEFAULT_PASSWORD, phone=None):
    user = models.User(
        name=f"{role.value.title()} User",
        email=email,
        phone=phone,
        hashed_password=hash_password(password),
        role=role,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


def login_headers(client, email, password=DEFAULT_PASSWORD):
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def make_hotel(db_session, owner, approved=True, delivery_fee="100", min_order="0"):
    hotel = models.Hotel(
        owner_id=owner.id,
        name="Test Hotel",
        cuisine_type="Test Cuisine",
        town="Nairobi",
        status=models.VendorStatus.approved if approved else models.VendorStatus.pending_approval,
        is_open=True,
        delivery_fee=delivery_fee,
        min_order_amount=min_order,
    )
    db_session.add(hotel)
    db_session.commit()
    db_session.refresh(hotel)
    return hotel


def make_menu_item(db_session, hotel, price="500", available=True):
    item = models.MenuItem(
        hotel_id=hotel.id, name="Test Item", price=price, is_available=available,
    )
    db_session.add(item)
    db_session.commit()
    db_session.refresh(item)
    return item
