"""Which way one-time codes go (app.services.otp): simulated on a development machine unless told
otherwise, never simulated by default anywhere else, and a number confirmed in simulation is not
trusted once real codes are on."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from app.core.config import get_settings
from app.services import otp


@pytest.fixture
def settings(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "whatsapp_enabled", False)
    monkeypatch.setattr(s, "whatsapp_provider", "")
    return s


@pytest.mark.parametrize(
    ("environment", "otp_delivery", "whatsapp", "expected"),
    [
        ("development", "", False, "simulated"),
        ("production", "", False, None),
        ("staging", "", False, None),
        ("production", "", True, "whatsapp"),
        ("development", "off", False, None),
        ("development", "whatsapp", False, None),
        ("development", "whatsapp", True, "whatsapp"),
        ("production", "simulated", False, "simulated"),  # refused at start-up by production_guard
        ("development", "sms", False, None),  # not built
    ],
)
def test_channel(settings, monkeypatch, environment, otp_delivery, whatsapp, expected):
    monkeypatch.setattr(settings, "environment", environment)
    monkeypatch.setattr(settings, "otp_delivery", otp_delivery)
    if whatsapp:
        monkeypatch.setattr(settings, "whatsapp_enabled", True)
        monkeypatch.setattr(settings, "whatsapp_provider", "meta_cloud")
    assert otp.channel() == expected


def test_codes_are_six_digits_and_hashed_with_the_number(settings):
    code = otp.new_code()
    assert len(code) == 6 and code.isdigit()
    h = otp.code_hash("+919812345678", code)
    assert code not in h
    assert otp.same_code(h, "+919812345678", f" {code} ")
    assert not otp.same_code(h, "+919812345679", code)  # same code, other number


def _user(via):
    return SimpleNamespace(mobile="+919812345678", mobile_verified_at=datetime.now(UTC), mobile_verified_via=via)


def test_a_number_confirmed_in_simulation_is_trusted_only_while_simulating(settings, monkeypatch):
    monkeypatch.setattr(settings, "environment", "development")
    monkeypatch.setattr(settings, "otp_delivery", "simulated")
    assert otp.trusted_number(_user("simulated")) == "+919812345678"
    monkeypatch.setattr(settings, "otp_delivery", "whatsapp")
    monkeypatch.setattr(settings, "whatsapp_enabled", True)
    monkeypatch.setattr(settings, "whatsapp_provider", "meta_cloud")
    assert otp.trusted_number(_user("simulated")) is None
    assert otp.trusted_number(_user("whatsapp")) == "+919812345678"
    assert otp.trusted_number(SimpleNamespace(mobile="+919812345678", mobile_verified_at=None,
                                              mobile_verified_via=None)) is None


async def test_simulated_delivery_hands_the_code_back(settings, monkeypatch):
    monkeypatch.setattr(settings, "otp_delivery", "simulated")
    d = await otp.deliver("+919812345678", "123456", purpose="sign_in")
    assert (d.channel, d.sent, d.simulated_code) == ("simulated", True, "123456")
    monkeypatch.setattr(settings, "otp_delivery", "off")
    d = await otp.deliver("+919812345678", "123456", purpose="sign_in")
    assert (d.channel, d.sent, d.simulated_code) == (None, False, None)
