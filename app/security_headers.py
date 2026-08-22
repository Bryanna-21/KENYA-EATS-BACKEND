from starlette.middleware.base import BaseHTTPMiddleware

from .config import settings


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        # This is a JSON API, not a page renderer -- lock CSP down hard
        # rather than tuning it for scripts/styles that are never served.
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        if settings.is_production:
            response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains; preload"
        # Auth/payment endpoints return data that must never be cached
        # by intermediate proxies or the browser.
        if request.url.path.startswith(("/auth", "/orders", "/admin")):
            response.headers["Cache-Control"] = "no-store"
        return response
