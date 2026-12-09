"""OFAC parsing, seeding, and the database lookups."""

import pytest

from cryptopatrol import repository
from cryptopatrol.data import demo_fixture, ofac, seed
from cryptopatrol.extensions import db
from cryptopatrol.models import SanctionedAddress

SAMPLE_ROW = (
    '12345,"EXAMPLE ENTITY LLC","-0-","CYBER2","-0-","-0-","-0-","-0-","-0-","-0-","-0-",'
    '"Digital Currency Address - XBT 1HQ3Go3ggs8pFnXuHVHRytPCq5fGG8Hbhx; '
    "Digital Currency Address - ETH 0x7F367cC41522cE07553e823bf3be79A889DEbe1B; alt. "
    'Digital Currency Address - ETH 0x7Db418b5D567A4e0E8c59Ad71BE1FcE48f3E6107."\n'
    '99999,"CLEAN ENTITY","individual","SDGT","-0-","-0-","-0-","-0-","-0-","-0-","-0-",'
    '"No digital currency here."\n'
)


def test_extracts_every_address_from_one_remark():
    records = ofac.parse_sdn_csv(SAMPLE_ROW)
    assert len(records) == 3
    assert {r.asset for r in records} == {"XBT", "ETH"}


def test_trailing_sentence_punctuation_is_stripped():
    """A captured '0x….' fails validation and would be dropped silently — a
    false negative, the one error a screener must not make."""
    records = ofac.parse_sdn_csv(SAMPLE_ROW)
    eth = [r for r in records if r.asset == "ETH"]
    assert len(eth) == 2
    assert all(r.is_evm for r in eth)
    assert not any(r.address.endswith(".") for r in eth)


@pytest.mark.parametrize("suffix", [".", ";", ",", ")", '"', ""])
def test_punctuation_variants(suffix):
    remark = f"Digital Currency Address - ETH 0x7Db418b5D567A4e0E8c59Ad71BE1FcE48f3E6107{suffix}"
    (asset, address), = ofac.extract_addresses(remark)
    assert asset == "ETH"
    assert ofac._EVM_ADDRESS_RE.match(address)


def test_rows_without_crypto_are_skipped():
    records = ofac.parse_sdn_csv(SAMPLE_ROW)
    assert not any(r.entity_name == "CLEAN ENTITY" for r in records)


def test_evm_addresses_are_lowercased_for_matching():
    rows = ofac.to_rows(ofac.parse_sdn_csv(SAMPLE_ROW))
    assert rows
    assert all(r["address"] == r["address"].lower() for r in rows)
    assert all(r["source_list"] == "OFAC_SDN" for r in rows)


def test_non_evm_addresses_are_excluded_from_evm_screening():
    rows = ofac.to_rows(ofac.parse_sdn_csv(SAMPLE_ROW), evm_only=True)
    assert not any(r["address"].startswith("1HQ3") for r in rows)


def test_empty_ofac_fields_are_normalised():
    assert ofac._clean("-0-") == ""
    assert ofac._clean("  CYBER2 ") == "CYBER2"


# -- demo fixtures ---------------------------------------------------------

def test_demo_addresses_are_recognisably_fake_and_valid():
    from cryptopatrol.addresses import normalize

    for row in demo_fixture.watchlist_rows():
        assert row["address"].startswith("0xdead")
        assert normalize(row["address"]) == row["address"]


def test_demo_rows_are_labelled_as_fixtures():
    assert all(r["source_list"] == "DEMO_FIXTURE" for r in demo_fixture.watchlist_rows())


# -- seeding and lookups ---------------------------------------------------

def test_seeding_is_idempotent(app):
    first = seed.seed_demo()
    second = seed.seed_demo()
    assert second["sanctions_created"] == 0
    assert second["sanctions_updated"] == first["sanctions_created"] + first["sanctions_updated"]


def test_ofac_import_coexists_with_demo_data(app):
    records = ofac.parse_sdn_csv(SAMPLE_ROW)
    seed._upsert_sanctions(ofac.to_rows(records))
    stats = repository.watchlist_stats()
    assert set(stats["by_source_list"]) == {"DEMO_FIXTURE", "OFAC_SDN"}
    assert stats["demo_only"] is False


def test_lookup_handles_many_addresses(app):
    """The old raw-SQL 'IN :addresses' raised on every multi-address call."""
    known = [r["address"] for r in demo_fixture.watchlist_rows()]
    probe = known + [f"0x{i:040x}" for i in range(1200)]
    hits = repository.find_sanctions(probe)
    assert set(hits) == set(known)


def test_lookup_matches_regardless_of_input_casing(app):
    listed = demo_fixture.watchlist_rows()[0]["address"]
    from cryptopatrol.addresses import to_checksum

    hits = repository.find_sanctions([to_checksum(listed)])
    assert listed in hits


def test_labels_are_keyed_lowercase(app):
    labels = repository.find_labels([r["address"].upper().replace("0X", "0x")
                                     for r in demo_fixture.label_rows()[:3]])
    assert labels
    assert all(k == k.lower() for k in labels)


def test_lookup_of_nothing_returns_nothing(app):
    assert repository.find_sanctions([]) == {}
    assert repository.find_labels([None, ""]) == {}


def test_one_address_on_two_lists_returns_both(app):
    shared = "0x" + "9" * 40
    for source in ("LIST_A", "LIST_B"):
        db.session.add(SanctionedAddress(
            address=shared, entity_name="Shared", source_list=source, category="sanctions",
        ))
    db.session.commit()
    assert len(repository.find_sanctions([shared])[shared]) == 2
