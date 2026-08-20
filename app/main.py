from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .database import Base, engine
from .routers import auth_router, hotels, menu, orders, reviews, ai_router, admin

Base.metadata.create_all(bind=engine)

app = FastAPI(
    title="Kenya Eats API",
    description=(
        "Multi-vendor food delivery platform backend. Supports an "
        "unbounded number of hotels/restaurants, M-Pesa checkout, "
        "and an AI recommendation + chat-ordering layer."
    ),
    version="1.0.0",
)

# In production, restrict allow_origins to your real frontend/admin domains.
# allow_credentials is False because auth uses a Bearer token in the
# Authorization header, not cookies — combining a wildcard origin with
# allow_credentials=True is both unnecessary here and rejected by some
# browsers/servers as an invalid CORS configuration.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router.router)
app.include_router(hotels.router)
app.include_router(menu.router)
app.include_router(orders.router)
app.include_router(reviews.router)
app.include_router(ai_router.router)
app.include_router(admin.router)


@app.get("/")
def root():
    return {
        "service": "Kenya Eats API",
        "docs": "/docs",
        "status": "ok",
    }


@app.get("/health")
def health():
    return {"status": "ok"}
