"""Webhook signatures: HMAC-SHA256 over the raw request body."""

import hashlib
import hmac


def sign(secret: str, body: bytes) -> str:
    """Return the value GitHub sends in `X-Hub-Signature-256`."""
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def is_valid(secret: str, body: bytes, signature: str | None) -> bool:
    """Compare in constant time, so timing does not reveal how much of a guess matched."""
    if signature is None:
        return False
    return hmac.compare_digest(sign(secret, body).encode(), signature.encode())
