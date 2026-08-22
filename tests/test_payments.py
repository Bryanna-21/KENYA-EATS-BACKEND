import pytest

from app.mpesa import normalize_kenyan_phone, InvalidPhoneNumberError


@pytest.mark.parametrize("raw,expected", [
    ("0712345678", "254712345678"),
    ("0112345678", "254112345678"),
    ("254712345678", "254712345678"),
    ("+254712345678", "254712345678"),
    ("254 712 345 678", "254712345678"),
    ("0712-345-678", "254712345678"),
])
def test_normalize_valid_kenyan_numbers(raw, expected):
    assert normalize_kenyan_phone(raw) == expected


@pytest.mark.parametrize("raw", [
    "", "12345", "07123", "+1234567890", "0812345678", "not-a-phone", "254012345678",
])
def test_normalize_rejects_invalid_numbers(raw):
    with pytest.raises(InvalidPhoneNumberError):
        normalize_kenyan_phone(raw)


def test_production_settings_refuse_mock_payments(monkeypatch):
    """Directly exercises the config-level guard: production must
    never fall back to mock M-Pesa mode, even if credentials happen
    to be temporarily unset."""
    import importlib
    from app import config as config_module

    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv("JWT_SECRET", "x" * 48)
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", "https://app.example.com")
    monkeypatch.delenv("MPESA_CONSUMER_KEY", raising=False)
    monkeypatch.delenv("MPESA_CONSUMER_SECRET", raising=False)
    monkeypatch.delenv("MPESA_PASSKEY", raising=False)

    with pytest.raises(config_module.ConfigError):
        importlib.reload(config_module)

    # Restore module state for any tests that run after this one.
    monkeypatch.setenv("ENV", "test")
    importlib.reload(config_module)
