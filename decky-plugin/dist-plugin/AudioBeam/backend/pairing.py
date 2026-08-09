from __future__ import annotations

import secrets
import time

PIN_TTL_SECONDS = 15 * 60


class PairingManager:
    """Generates short-lived pairing PINs and issues bearer tokens once redeemed.

    Kept as pure in-memory logic (no sockets/subprocess) so it's fully unit-testable.
    """

    def __init__(self, pin_ttl_seconds: int = PIN_TTL_SECONDS):
        self._pin_ttl_seconds = pin_ttl_seconds
        self._pin: str | None = None
        self._pin_expires_at: float = 0.0
        self._tokens: dict[str, str] = {}  # token -> client_name

    @property
    def current_pin(self) -> str | None:
        if self._pin and time.time() > self._pin_expires_at:
            self._pin = None
        return self._pin

    def new_pin(self) -> str:
        self._pin = f"{secrets.randbelow(1_000_000):06d}"
        self._pin_expires_at = time.time() + self._pin_ttl_seconds
        return self._pin

    def redeem_pin(self, pin: str, client_name: str) -> str | None:
        """Exchange a valid, unexpired PIN for a bearer token. Consumes the PIN."""
        if not pin or not self.current_pin or pin != self._pin:
            return None
        token = secrets.token_hex(16)
        self._tokens[token] = client_name or "Mac"
        self._pin = None
        return token

    def client_for_token(self, token: str | None) -> str | None:
        if not token:
            return None
        return self._tokens.get(token)

    def revoke_all(self) -> None:
        self._tokens.clear()
        self._pin = None
        self._pin_expires_at = 0.0
