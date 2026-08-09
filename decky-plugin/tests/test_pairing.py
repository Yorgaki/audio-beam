import time

from backend.pairing import PairingManager


def test_new_pin_is_six_digits():
    pairing = PairingManager()
    pin = pairing.new_pin()
    assert len(pin) == 6
    assert pin.isdigit()
    assert pairing.current_pin == pin


def test_redeem_pin_correct_code_issues_token_and_consumes_pin():
    pairing = PairingManager()
    pin = pairing.new_pin()
    token = pairing.redeem_pin(pin, "George's Mac")
    assert token is not None
    assert len(token) == 32  # secrets.token_hex(16)
    assert pairing.current_pin is None  # PIN is single-use
    assert pairing.client_for_token(token) == "George's Mac"


def test_redeem_pin_rejects_wrong_pin_and_keeps_pin_valid():
    pairing = PairingManager()
    pin = pairing.new_pin()
    wrong = "000000" if pin != "000000" else "111111"
    assert pairing.redeem_pin(wrong, "Mac") is None
    assert pairing.current_pin == pin  # untouched by failed attempt


def test_pin_expires_after_ttl():
    pairing = PairingManager(pin_ttl_seconds=0.01)
    pin = pairing.new_pin()
    assert pairing.current_pin == pin
    time.sleep(0.05)
    assert pairing.current_pin is None
    assert pairing.redeem_pin(pin, "Mac") is None


def test_client_for_token_unknown_returns_none():
    pairing = PairingManager()
    assert pairing.client_for_token("not-a-real-token") is None
    assert pairing.client_for_token(None) is None
    assert pairing.client_for_token("") is None


def test_revoke_all_clears_tokens_and_pin():
    pairing = PairingManager()
    pin = pairing.new_pin()
    token = pairing.redeem_pin(pin, "Mac")
    pairing.revoke_all()
    assert pairing.current_pin is None
    assert pairing.client_for_token(token) is None
