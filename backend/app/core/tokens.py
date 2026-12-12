"""Random one-time tokens and how they are stored.

A token is handed to its holder once (in a cookie, an email link) and only its
SHA-256 hash is kept, so a copy of the database cannot be used to sign in,
reset a password or verify an address. The tokens carry 256 bits of
randomness, so a fast hash is enough: there is nothing to guess.
"""
import hashlib
import secrets


def new_token() -> str:
    """A fresh URL-safe token (32 random bytes)."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    """The stored form of ``token``: its SHA-256 as 64 hex characters."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


__all__ = ["new_token", "hash_token"]
