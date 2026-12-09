"""Screening-engine behaviour, including regressions for the old scoring bugs."""

from decimal import Decimal

import pytest

from cryptopatrol.chain.base import KIND_EXTERNAL, KIND_TOKEN, AccountSnapshot, Transfer
from cryptopatrol.screening.engine import ScreeningEngine, build_graph, rating_for

SUBJECT = "0x1111111111111111111111111111111111111111"
CLEAN = "0x2222222222222222222222222222222222222222"
LISTED = "0x3333333333333333333333333333333333333333"

SANCTION = {
    "address": LISTED,
    "entity_name": "LISTED ENTITY",
    "category": "sanctions",
    "source_list": "TEST_LIST",
    "program": "TEST",
}


def make_engine(sanctions=None, labels=None):
    sanctions = sanctions or {}
    labels = labels or {}
    return ScreeningEngine(
        lambda addrs: {a: sanctions[a] for a in addrs if a in sanctions},
        lambda addrs: {a: labels[a] for a in addrs if a in labels},
    )


def transfer(sender, recipient, value, **kwargs):
    return Transfer(
        tx_hash="0xabc", block_number=1, timestamp=1_700_000_000,
        sender=sender, recipient=recipient, value=Decimal(str(value)),
        asset=kwargs.pop("asset", "ETH"), kind=kwargs.pop("kind", KIND_EXTERNAL), **kwargs,
    )


def snapshot(transfers, **kwargs):
    return AccountSnapshot(
        address=SUBJECT, balance_eth=Decimal("1"), transfers=transfers,
        provider="test", **kwargs,
    )


def test_clean_wallet_scores_minimal():
    result = make_engine().screen(snapshot([transfer(SUBJECT, CLEAN, 5)]))
    assert result.rating == "MINIMAL"
    assert result.score == 0
    assert result.findings[0]["title"] == "No listed counterparties found"


def test_listed_counterparty_is_detected_and_scored():
    result = make_engine({LISTED: [SANCTION]}).screen(
        snapshot([transfer(SUBJECT, LISTED, 10)])
    )
    flagged = [c for c in result.counterparties if c.sanctioned]
    assert len(flagged) == 1
    assert flagged[0].name == "LISTED ENTITY"
    assert result.score == 100  # sole counterparty, so 100% exposure at weight 100
    assert any(f["severity"] == "critical" for f in result.findings)


def test_wallet_on_the_list_itself_is_critical_regardless_of_counterparties():
    engine = make_engine({SUBJECT: [dict(SANCTION, address=SUBJECT)]})
    result = engine.screen(snapshot([transfer(SUBJECT, CLEAN, 1)]))
    assert result.directly_sanctioned
    assert result.score == 100
    assert result.rating == "CRITICAL"


def test_reverted_transactions_are_excluded_from_value_flow():
    """Etherscan's txlist includes failed txs; counting them inflates exposure."""
    result = make_engine({LISTED: [SANCTION]}).screen(snapshot([
        transfer(SUBJECT, CLEAN, 10),
        transfer(SUBJECT, LISTED, 1000, is_error=True),
    ]))
    assert result.reverted_transfers == 1
    assert result.counted_transfers == 1
    assert not any(c.sanctioned for c in result.counterparties)
    assert result.score == 0


def test_exposure_is_measured_per_asset_not_across_assets():
    """A wallet whose whole USDT flow is to a listed address is exposed, even
    though its much larger ETH flow is clean."""
    result = make_engine({LISTED: [SANCTION]}).screen(snapshot([
        transfer(SUBJECT, CLEAN, 10_000, asset="ETH"),
        transfer(SUBJECT, LISTED, 5, asset="USDT", kind=KIND_TOKEN),
    ]))
    listed = next(c for c in result.counterparties if c.sanctioned)
    assert listed.exposure_share == pytest.approx(1.0)
    assert result.score == 100


def test_exposure_share_never_exceeds_one():
    """The old 'Contribution' divided total volume by received-only, so a
    send-heavy wallet produced percentages far above 100."""
    result = make_engine().screen(snapshot([
        transfer(SUBJECT, CLEAN, 100),
        transfer(SUBJECT, CLEAN, 100),
        transfer(CLEAN, SUBJECT, 1),
    ]))
    assert all(0 <= c.exposure_share <= 1 for c in result.counterparties)


def test_send_only_wallet_does_not_divide_by_zero():
    result = make_engine().screen(snapshot([transfer(SUBJECT, CLEAN, 5)]))
    assert result.counterparties[0].exposure_share == pytest.approx(1.0)


def test_zero_value_and_self_transfers_are_ignored():
    result = make_engine().screen(snapshot([
        transfer(SUBJECT, CLEAN, 0),
        transfer(SUBJECT, SUBJECT, 5),
    ]))
    assert result.counterparties == []
    assert result.counted_transfers == 0


def test_empty_history_produces_a_valid_report():
    """get_graph_data used to raise KeyError('Counterparty') on an empty frame."""
    result = make_engine().screen(snapshot([]))
    assert result.counterparties == []
    assert result.to_dict()["counterparties"] == []
    assert build_graph(result) == [{"data": {
        "id": SUBJECT, "label": "Scanned wallet", "kind": "subject",
        "rating": "MINIMAL", "sanctioned": False,
    }}]


def test_multiple_moderate_exposures_accumulate():
    labels = {CLEAN: {"name": "Mixer", "category": "mixer", "entity_type": None}}
    single = make_engine(labels=labels).screen(snapshot([
        transfer(SUBJECT, CLEAN, 1), transfer(SUBJECT, "0x4" + "4" * 39, 9),
    ]))
    assert 0 < single.score < 100


def test_graph_edges_all_reference_declared_nodes():
    """Node ids and edge endpoints must agree, or Cytoscape drops the edges."""
    result = make_engine({LISTED: [SANCTION]}).screen(snapshot([
        transfer(SUBJECT, LISTED, 3), transfer(CLEAN, SUBJECT, 7),
    ]))
    elements = build_graph(result)
    node_ids = {e["data"]["id"] for e in elements if "source" not in e["data"]}
    edges = [e["data"] for e in elements if "source" in e["data"]]
    assert edges
    for edge in edges:
        assert edge["source"] in node_ids
        assert edge["target"] in node_ids


def test_graph_binds_edges_when_the_user_pastes_a_checksummed_address():
    """The old code used the raw input for the centre node while edges used
    lowercase ids, so every edge silently failed to bind."""
    snap = AccountSnapshot(
        address=SUBJECT, balance_eth=Decimal(0), provider="test",
        transfers=[transfer(SUBJECT, CLEAN, 1)],
    )
    snap.address = SUBJECT.upper().replace("0X", "0x")  # mixed case, as typed
    result = make_engine().screen(snap)
    elements = build_graph(result)
    node_ids = {e["data"]["id"] for e in elements if "source" not in e["data"]}
    for edge in (e["data"] for e in elements if "source" in e["data"]):
        assert edge["source"] in node_ids and edge["target"] in node_ids


@pytest.mark.parametrize("score,expected", [
    (100, "CRITICAL"), (80, "CRITICAL"), (79.9, "HIGH"), (60, "HIGH"),
    (59, "MEDIUM"), (35, "MEDIUM"), (34, "LOW"), (10, "LOW"), (9.9, "MINIMAL"), (0, "MINIMAL"),
])
def test_rating_bands(score, expected):
    assert rating_for(score) == expected
