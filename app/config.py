"""
Centralized environment configuration with fail-fast validation.

This replaces scattered `os.getenv(..., "insecure-default")` calls
throughout the codebase. The rule enforced here: DEVELOPMENT and TEST
may fall back to convenient defaults; PRODUCTION must have every
security-relevant value explicitly and validly set, or the app
refuses to start.
"""
import os
import secrets
import sys


class ConfigError(RuntimeError):
    """Raised when production configuration is missing or unsafe."""


class Settings:
    def __init__(self):
        self.ENV = os.getenv("ENV", "development").lower()  # development | test | staging | production
        self.is_production = self.ENV == "production"
        self.is_test = self.ENV == "test"

        self.DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./kenya_eats.db")

        # ---- JWT ----
        self.JWT_SECRET = os.getenv("JWT_SECRET", "")
        self.JWT_ALGORITHM = "HS256"
        self.ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "30"))
        self.REFRESH_TOKEN_EXPIRE_DAYS = int(os.getenv("REFRESH_TOKEN_EXPIRE_DAYS", "14"))
        self.JWT_ISSUER = os.getenv("JWT_ISSUER", "kenya-eats-api")
        self.JWT_AUDIENCE = os.getenv("JWT_AUDIENCE", "kenya-eats-clients")

        # ---- CORS ----
        # Comma-separated list, e.g. "https://app.kenyaeats.co.ke,https://admin.kenyaeats.co.ke"
        raw_origins = os.getenv("CORS_ALLOWED_ORIGINS", "")
        self.CORS_ALLOWED_ORIGINS = [o.strip() for o in raw_origins.split(",") if o.strip()]

        # ---- M-Pesa ----
        self.MPESA_ENV = os.getenv("MPESA_ENV", "sandbox")
        self.MPESA_CONSUMER_KEY = os.getenv("MPESA_CONSUMER_KEY")
        self.MPESA_CONSUMER_SECRET = os.getenv("MPESA_CONSUMER_SECRET")
        self.MPESA_SHORTCODE = os.getenv("MPESA_SHORTCODE", "174379")
        self.MPESA_PASSKEY = os.getenv("MPESA_PASSKEY")
        self.MPESA_CALLBACK_URL = os.getenv("MPESA_CALLBACK_URL", "")

        # ---- AI ----
        self.ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")

        # ---- Misc ----
        self.ALLOW_SEED_IN_PRODUCTION = os.getenv("ALLOW_SEED_IN_PRODUCTION", "false").lower() == "true"
        self.LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
        self.PLATFORM_COMMISSION_RATE = float(os.getenv("PLATFORM_COMMISSION_RATE", "0.15"))

        self._validate()

    def _validate(self):
        errors = []

        # --- JWT secret ---
        if not self.JWT_SECRET:
            if self.is_production:
                errors.append("JWT_SECRET is not set. Generate one with: python -c \"import secrets; print(secrets.token_urlsafe(48))\"")
            else:
                # Non-production gets a deterministic-per-process, clearly-fake
                # value so nobody mistakes it for something real; it is
                # regenerated every process start so tokens don't persist
                # across restarts, and it is never used if ENV=production.
                self.JWT_SECRET = "dev-only-" + secrets.token_urlsafe(24)
        elif len(self.JWT_SECRET) < 32:
            errors.append(
                f"JWT_SECRET is only {len(self.JWT_SECRET)} characters — production requires at least 32 "
                "characters of real entropy (use secrets.token_urlsafe(48))."
            )
        elif self.JWT_SECRET.startswith("dev-secret") or self.JWT_SECRET in {"changeme", "secret", "password"}:
            errors.append("JWT_SECRET looks like a placeholder value, not a real secret.")

        # --- CORS ---
        if self.is_production and not self.CORS_ALLOWED_ORIGINS:
            errors.append(
                "CORS_ALLOWED_ORIGINS is not set. Production must explicitly list allowed origins "
                "(e.g. 'https://app.kenyaeats.co.ke,https://admin.kenyaeats.co.ke') — wildcard CORS is not permitted."
            )

        # --- M-Pesa ---
        mpesa_configured = bool(self.MPESA_CONSUMER_KEY and self.MPESA_CONSUMER_SECRET and self.MPESA_PASSKEY)
        if self.is_production:
            if not mpesa_configured:
                errors.append(
                    "M-Pesa credentials are not fully set (MPESA_CONSUMER_KEY / MPESA_CONSUMER_SECRET / "
                    "MPESA_PASSKEY). Production must not run with mock payments."
                )
            if not self.MPESA_CALLBACK_URL.startswith("https://"):
                errors.append("MPESA_CALLBACK_URL must be a real HTTPS URL in production.")
            if self.MPESA_ENV != "production":
                errors.append("MPESA_ENV must be 'production' when ENV=production.")

        # --- Seed guard ---
        if self.is_production and self.ALLOW_SEED_IN_PRODUCTION:
            errors.append(
                "ALLOW_SEED_IN_PRODUCTION=true — demo accounts with known passwords must never be seeded "
                "into a production database. Remove this flag."
            )

        if errors:
            message = "Invalid configuration for ENV=%s:\n" % self.ENV + "\n".join(f"  - {e}" for e in errors)
            if self.is_production:
                raise ConfigError(message)
            else:
                # Non-production: warn loudly on stderr but don't block
                # local development.
                print(f"[config warning]\n{message}", file=sys.stderr)

    @property
    def mpesa_mock_mode(self) -> bool:
        configured = bool(self.MPESA_CONSUMER_KEY and self.MPESA_CONSUMER_SECRET and self.MPESA_PASSKEY)
        if self.is_production:
            # _validate() already refuses to start production without real
            # credentials, so this should be unreachable — kept as a second
            # line of defense in case validation is ever bypassed.
            return False
        return not configured


settings = Settings()
