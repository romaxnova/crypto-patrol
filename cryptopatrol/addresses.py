"""Ethereum address validation and normalisation.

Every address entering the system is funnelled through :func:`normalize` so that
lookups, dict keys and graph node ids all agree on one canonical form
(lowercase hex, ``0x``-prefixed). Mixed-case input previously produced silent
cache and label misses, so the rule is: normalise at the boundary, never inside.
"""

from __future__ import annotations

import re

from .keccak import keccak256

_ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")

#: The all-zero address, used as the burn/mint sentinel on Ethereum.
ZERO_ADDRESS = "0x" + "0" * 40


class InvalidAddressError(ValueError):
    """Raised when a string is not a usable Ethereum address."""


def is_well_formed(value: str) -> bool:
    """True when ``value`` looks like an address, ignoring checksum casing."""
    return bool(value) and bool(_ADDRESS_RE.match(value.strip()))


def to_checksum(address: str) -> str:
    """Return the EIP-55 mixed-case form of ``address``."""
    body = address.strip().lower().removeprefix("0x")
    digest = keccak256(body.encode("ascii")).hex()
    return "0x" + "".join(
        char.upper() if int(digest[i], 16) >= 8 else char
        for i, char in enumerate(body)
    )


def has_valid_checksum(address: str) -> bool:
    """True when ``address`` is all one case, or its EIP-55 checksum matches.

    An all-lowercase (or all-uppercase) address carries no checksum information,
    so it cannot be *invalid* — only unverified.
    """
    body = address.strip().removeprefix("0x")
    if body == body.lower() or body == body.upper():
        return True
    return to_checksum(address) == address.strip()


def normalize(address: str) -> str:
    """Validate ``address`` and return its canonical lowercase form.

    Raises:
        InvalidAddressError: if the address is malformed or its EIP-55 checksum
            fails, which usually means the user mistyped or truncated a
            character while copying.
    """
    if not isinstance(address, str):
        raise InvalidAddressError("Address must be a string.")
    candidate = address.strip()
    if not candidate:
        raise InvalidAddressError("Address is required.")
    if not _ADDRESS_RE.match(candidate):
        raise InvalidAddressError(
            "Not a valid Ethereum address: expected 42 characters starting with '0x'."
        )
    if not has_valid_checksum(candidate):
        raise InvalidAddressError(
            "Address failed its EIP-55 checksum — a character is likely mistyped."
        )
    return candidate.lower()


def shorten(address: str, lead: int = 6, tail: int = 4) -> str:
    """Render ``0x1234…cdef`` for display in tight UI space."""
    if not address or len(address) <= lead + tail + 1:
        return address
    return f"{address[:lead]}…{address[-tail:]}"
