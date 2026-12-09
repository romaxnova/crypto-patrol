import pytest

from cryptopatrol.addresses import (
    InvalidAddressError,
    has_valid_checksum,
    is_well_formed,
    normalize,
    shorten,
    to_checksum,
)
from cryptopatrol.keccak import keccak256

# Test vectors from the Keccak reference and EIP-55 respectively.
KECCAK_VECTORS = [
    (b"", "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470"),
    (b"abc", "4e03657aea45a94fc7d47ba826c8d667c0d1e6e33a64a036ec44f58fa12d6c45"),
    (b"testing", "5f16f4c7f149ac4f9510d9cf8cf384038ad348b3bcdc01915f95de12df9d1b02"),
]

EIP55_ADDRESSES = [
    "0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed",
    "0xfB6916095ca1df60bB79Ce92cE3Ea74c37c5d359",
    "0xdbF03B407c01E7cD3CBea99509d93f8DDDC8C6FB",
    "0xD1220A0cf47c7B9Be7A2E6BA89F429762e7b9aDb",
]


@pytest.mark.parametrize("message,expected", KECCAK_VECTORS)
def test_keccak256_matches_reference_vectors(message, expected):
    """hashlib.sha3_256 would fail these; Ethereum needs original Keccak padding."""
    assert keccak256(message).hex() == expected


@pytest.mark.parametrize("checksummed", EIP55_ADDRESSES)
def test_checksum_round_trip(checksummed):
    assert to_checksum(checksummed.lower()) == checksummed
    assert has_valid_checksum(checksummed)


@pytest.mark.parametrize("checksummed", EIP55_ADDRESSES)
def test_normalize_lowercases_checksummed_input(checksummed):
    assert normalize(checksummed) == checksummed.lower()


def test_all_lowercase_is_accepted_because_it_carries_no_checksum():
    assert normalize("0x5aaeb6053f3e94c9b9a09f33669435e7ef1beaed")


def test_single_mistyped_character_is_caught():
    # Final 'd' flipped to 'D' — well-formed, but the checksum no longer matches.
    with pytest.raises(InvalidAddressError, match="EIP-55"):
        normalize("0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAeD")


@pytest.mark.parametrize("bad", ["", "   ", "notanaddress", "0x123", "0x" + "z" * 40, None, 42])
def test_malformed_input_is_rejected(bad):
    with pytest.raises(InvalidAddressError):
        normalize(bad)


def test_markup_in_the_address_field_never_validates():
    with pytest.raises(InvalidAddressError):
        normalize('0x"><script>alert(1)</script>')


def test_is_well_formed_ignores_casing():
    assert is_well_formed("0x" + "A" * 40)
    assert not is_well_formed("0x" + "A" * 39)


def test_shorten():
    assert shorten("0x5aaeb6053f3e94c9b9a09f33669435e7ef1beaed") == "0x5aae…eaed"
    assert shorten("short") == "short"
