"""Parse OFAC's SDN list into screenable wallet addresses.

OFAC publishes digital-currency addresses inside the free-text ``Remarks``
column of ``SDN.CSV``, in the form::

    Digital Currency Address - XBT 1HQ3Go3ggs8pFnXuHVHRytPCq5fGG8Hbhx;
    Digital Currency Address - ETH 0x7f367cc41522ce07553e823bf3be79a889debe1b

A single designated entity routinely carries dozens of addresses across several
assets, so one CSV row expands into many screening rows.

The original ``reservoir/`` script filtered rows whose remarks merely *contained*
the words "Digital Currency" and inserted the whole remark blob, never pulling
the addresses out — so nothing it imported could ever be matched against a
wallet. This module extracts the addresses themselves.
"""

from __future__ import annotations

import csv
import io
import logging
import re
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

SDN_CSV_URL = "https://sanctionslistservice.ofac.treas.gov/api/PublicationPreview/exports/SDN.CSV"

#: Column order of SDN.CSV, which ships without a header row.
SDN_COLUMNS = [
    "ent_num", "sdn_name", "sdn_type", "program", "title", "call_sign",
    "vess_type", "tonnage", "grt", "vess_flag", "vess_owner", "remarks",
]

#: OFAC writes this literal where a field is empty.
_EMPTY = "-0-"

_ADDRESS_RE = re.compile(
    r"Digital\s+Currency\s+Address\s*-\s*([A-Za-z0-9]{2,12})\s+([A-Za-z0-9:._-]{16,120})",
    re.IGNORECASE,
)

#: Remarks are prose, so a captured address often carries the sentence's
#: punctuation. Leaving it attached made the address fail validation and be
#: dropped silently -- a false negative, the one error a screener must not make.
_TRAILING_PUNCTUATION = ".,;:)]}\'\""

#: Assets whose addresses are 0x-prefixed 20-byte EVM addresses.
EVM_ASSETS = {"ETH", "ETC", "ARB", "BSC", "USDT", "USDC", "XDC"}

_EVM_ADDRESS_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")


@dataclass(frozen=True)
class SanctionRecord:
    """One (entity, asset, address) triple extracted from the list."""

    address: str
    asset: str
    entity_name: str
    program: str
    source_ref: str
    remarks: str

    @property
    def is_evm(self) -> bool:
        return bool(_EVM_ADDRESS_RE.match(self.address))


def _clean(value: str | None) -> str:
    value = (value or "").strip()
    return "" if value == _EMPTY else value


def extract_addresses(remarks: str) -> list[tuple[str, str]]:
    """Return ``(asset, address)`` pairs found in a remarks blob."""
    if not remarks:
        return []
    found: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for asset, address in _ADDRESS_RE.findall(remarks):
        address = address.strip().rstrip(_TRAILING_PUNCTUATION)
        if not address:
            continue
        key = (asset.upper(), address)
        if key not in seen:
            seen.add(key)
            found.append(key)
    return found


def parse_sdn_csv(text: str) -> list[SanctionRecord]:
    """Parse the raw SDN.CSV body into individual address records."""
    records: list[SanctionRecord] = []
    reader = csv.reader(io.StringIO(text))

    for row in reader:
        if not row:
            continue
        # OFAC terminates the file with a sentinel row.
        if row[0].strip().lower().startswith("-0-") and len(row) < 3:
            continue
        padded = row + [""] * (len(SDN_COLUMNS) - len(row))
        # padded may be longer than SDN_COLUMNS if OFAC adds a column;
        # zip stops at the shorter, which is the behaviour we want.
        entry = dict(zip(SDN_COLUMNS, padded, strict=False))

        remarks = _clean(entry["remarks"])
        if "digital currency address" not in remarks.lower():
            continue

        name = _clean(entry["sdn_name"]) or "Unnamed SDN entry"
        program = _clean(entry["program"])
        ent_num = _clean(entry["ent_num"])

        for asset, address in extract_addresses(remarks):
            records.append(
                SanctionRecord(
                    address=address.lower() if asset.upper() in EVM_ASSETS else address,
                    asset=asset,
                    entity_name=name,
                    program=program,
                    source_ref=ent_num,
                    remarks=remarks[:2000],
                )
            )
    return records


def load_sdn(source: str | Path | None = None, *, timeout: int = 60) -> list[SanctionRecord]:
    """Load the SDN list from a local path or, by default, from OFAC.

    Args:
        source: a filesystem path to a previously downloaded ``SDN.CSV``. When
            omitted the published list is fetched over HTTPS, which requires
            outbound network access to ``treas.gov``.
    """
    if source is not None:
        path = Path(source)
        log.info("Loading OFAC SDN list from %s", path)
        return parse_sdn_csv(path.read_text(encoding="utf-8", errors="replace"))

    import requests  # imported lazily so offline use needs no network stack

    log.info("Downloading OFAC SDN list from %s", SDN_CSV_URL)
    response = requests.get(SDN_CSV_URL, timeout=timeout)
    response.raise_for_status()
    return parse_sdn_csv(response.text)


def to_rows(records: list[SanctionRecord], *, evm_only: bool = True) -> list[dict]:
    """Convert records into ``SanctionedAddress`` row dicts.

    Args:
        evm_only: keep only Ethereum-style addresses, since this build screens
            EVM chains. Bitcoin and other entries are counted but skipped.
    """
    rows: list[dict] = []
    for record in records:
        if evm_only and not record.is_evm:
            continue
        rows.append({
            "address": record.address,
            "asset": record.asset,
            "entity_name": record.entity_name,
            "program": record.program,
            "source_list": "OFAC_SDN",
            "source_ref": record.source_ref,
            "category": "sanctions",
            "notes": record.remarks,
        })
    return rows
