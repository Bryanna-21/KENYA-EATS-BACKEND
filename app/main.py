import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import settings
from .database import Base, engine, database_is_reachable
from .logging_config import configure_logging, RequestContextMiddleware
from .security_headers import SecurityHeadersMiddleware
from .routers import auth_router, hotels, menu, orders, reviews, ai_router, admin

configure_logging()
logger = logging.getLogger("kenya_eats")

# Local/dev convenience only. Production schema changes go through
# Alembic migrations (see alembic/) -- this call is a no-op against an
# already-migrated database (it only creates missing tables) but is
# never the mechanism relied on in production.
if not settings.is_production:
    Base.metadata.create_all(bind=engine)

app = FastAPI(
    title="Kenya Eats API",
    description=(
        "Multi-vendor food delivery platform backend. Supports an "
        "unbounded number of hotels/restaurants, M-Pesa checkout, "
        "and an AI recommendation + chat-ordering layer."
    ),
    version="1.1.0",
    docs_url="/docs" if not settings.is_production else None,
    redoc_url="/redoc" if not settings.is_production else None,
)

app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RequestContextMiddleware)

cors_origins = settings.CORS_ALLOWED_ORIGINS if settings.is_production else (
    settings.CORS_ALLOWED_ORIGINS or ["http://localhost:5173", "http://localhost:5174", "http://localhost:19006"]
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=False,  # auth uses a Bearer token, not cookies
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------- Safe error handling: never leak internals to clients ----------

@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail}, headers=exc.headers)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    # Pydantic's default error detail is developer-friendly and doesn't
    # expose internals (no stack traces, no DB info) -- safe to return.
    return JSONResponse(status_code=422, content={"detail": exc.errors()})


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    # The full exception is already logged with a stack trace by
    # RequestContextMiddleware; the client gets nothing but a generic
    # message and the request ID to quote back for support.
    from .logging_config import request_id_var
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error", "request_id": request_id_var.get()},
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
    return {"service": "Kenya Eats API", "status": "ok"}


@app.get("/health")
def health():
    """Process-alive check only -- deliberately cheap, no dependency
    calls, so a load balancer can hit it very frequently."""
    return {"status": "ok"}


@app.get("/ready")
def ready():
    """Readiness check: is the database actually reachable. Does not
    leak connection strings, credentials, or driver error details."""
    db_ok = database_is_reachable()
    status_code = 200 if db_ok else 503
    return JSONResponse(status_code=status_code, content={"database": "ok" if db_ok else "unreachable"})
