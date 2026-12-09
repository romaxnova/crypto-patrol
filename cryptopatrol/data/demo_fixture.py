"""Synthetic watchlist and attribution data for offline demo mode.

None of this is real. Every address here is generated deterministically from a
label and forced to begin with ``0xdead`` so it is recognisable on sight as
fixture data, and every row is imported under the ``DEMO_FIXTURE`` source list
so the UI can label it as such.

Real screening data comes from :mod:`cryptopatrol.data.ofac`, which parses the
published OFAC SDN list. Demo mode exists so the application is fully usable
immediately after cloning, with no API key, no network and no database server —
not as a substitute for a sanctions list.
"""

from __future__ import annotations

from ..keccak import keccak256

#: Marks every row this module produces.
DEMO_SOURCE_LIST = "DEMO_FIXTURE"


def demo_address(label: str) -> str:
    """Deterministically derive a recognisably-fake address from ``label``."""
    digest = keccak256(f"cryptopatrol-demo:{label}".encode()).hex()
    return "0xdead" + digest[:36]


# (label, entity name, category, programme)
_WATCHLIST = [
    ("mixer-alpha", "EXAMPLE MIXER ALPHA (fictional)", "mixer", "DEMO-CYBER"),
    ("mixer-beta", "EXAMPLE TUMBLER BETA (fictional)", "mixer", "DEMO-CYBER"),
    ("ransomware-gamma", "EXAMPLE RANSOMWARE CREW (fictional)", "ransomware", "DEMO-CYBER"),
    ("darknet-delta", "EXAMPLE DARKNET MARKET (fictional)", "darknet_market", "DEMO-NARC"),
    ("stolen-epsilon", "EXAMPLE BRIDGE EXPLOIT WALLET (fictional)", "stolen_funds", "DEMO-CYBER"),
    ("sanctioned-zeta", "EXAMPLE DESIGNATED EXCHANGE (fictional)", "sanctions", "DEMO-SDN"),
    ("terror-eta", "EXAMPLE TF FUNDRAISING WALLET (fictional)", "terrorist_financing", "DEMO-SDGT"),
    ("scam-theta", "EXAMPLE INVESTMENT SCAM WALLET (fictional)", "scam", "DEMO-FRAUD"),
]

# (label, entity name, category, entity type)
_LABELS = [
    ("exchange-major", "Example Exchange (fictional)", "exchange", "centralised_exchange"),
    ("exchange-second", "Example Trading Venue (fictional)", "exchange", "centralised_exchange"),
    ("exchange-offshore", "Example Offshore Exchange (fictional)", "high_risk_exchange", "centralised_exchange"),
    ("dex-router", "Example DEX Router (fictional)", "defi", "smart_contract"),
    ("lending-pool", "Example Lending Pool (fictional)", "defi", "smart_contract"),
    ("bridge-main", "Example Cross-Chain Bridge (fictional)", "bridge", "smart_contract"),
    ("gambling-site", "Example Casino (fictional)", "gambling", "service"),
    ("payment-processor", "Example Payment Processor (fictional)", "exchange", "service"),
    ("retail-wallet-1", "Example Retail Wallet (fictional)", "unknown", "personal_wallet"),
    ("retail-wallet-2", "Example Retail Wallet 2 (fictional)", "unknown", "personal_wallet"),
]


def watchlist_rows() -> list[dict]:
    """Fixture rows for :class:`~cryptopatrol.models.SanctionedAddress`."""
    return [
        {
            "address": demo_address(label),
            "asset": "ETH",
            "entity_name": name,
            "program": program,
            "source_list": DEMO_SOURCE_LIST,
            "source_ref": f"demo-{index:03d}",
            "category": category,
            "notes": "Synthetic fixture data for offline demonstration. Not a real designation.",
        }
        for index, (label, name, category, program) in enumerate(_WATCHLIST, start=1)
    ]


def label_rows() -> list[dict]:
    """Fixture rows for :class:`~cryptopatrol.models.AddressLabel`."""
    rows = [
        {
            "address": demo_address(label),
            "name": name,
            "category": category,
            "entity_type": entity_type,
            "source": DEMO_SOURCE_LIST,
        }
        for label, name, category, entity_type in _LABELS
    ]
    # Watchlist entities are also attributable, so they get labels too.
    rows.extend(
        {
            "address": demo_address(label),
            "name": name,
            "category": category,
            "entity_type": "illicit_actor",
            "source": DEMO_SOURCE_LIST,
        }
        for label, name, category, _ in _WATCHLIST
    )
    return rows


def all_demo_addresses() -> list[str]:
    """Every fixture address, for the demo chain generator to draw from."""
    return [demo_address(label) for label, *_ in _LABELS] + [
        demo_address(label) for label, *_ in _WATCHLIST
    ]
