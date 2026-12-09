"""Chain providers: the demo generator and the Etherscan V2 client."""

from decimal import Decimal

import pytest

from cryptopatrol.addresses import InvalidAddressError
from cryptopatrol.chain import DemoProvider, EtherscanProvider, ProviderError, build_provider
from cryptopatrol.chain.base import KIND_EXTERNAL, KIND_TOKEN
from cryptopatrol.config import TestConfig

ADDRESS = "0x742d35cc6634c0532925a3b844bc454e4438f44e"


# -- demo provider ---------------------------------------------------------

def test_demo_is_deterministic():
    first = DemoProvider().fetch_account(ADDRESS)
    second = DemoProvider().fetch_account(ADDRESS)
    assert [t.tx_hash for t in first.transfers] == [t.tx_hash for t in second.transfers]
    assert first.balance_eth == second.balance_eth


def test_demo_differs_between_addresses():
    a = DemoProvider().fetch_account(ADDRESS)
    b = DemoProvider().fetch_account("0x5aaeb6053f3e94c9b9a09f33669435e7ef1beaed")
    assert [t.tx_hash for t in a.transfers] != [t.tx_hash for t in b.transfers]


def test_demo_covers_tokens_not_just_eth():
    snapshot = DemoProvider().fetch_account(ADDRESS)
    assert {t.asset for t in snapshot.transfers} > {"ETH"}
    assert any(t.kind == KIND_TOKEN for t in snapshot.transfers)


def test_demo_every_transfer_involves_the_subject():
    snapshot = DemoProvider().fetch_account(ADDRESS)
    assert all(ADDRESS in (t.sender, t.recipient) for t in snapshot.transfers)


def test_demo_rejects_a_bad_address():
    with pytest.raises(InvalidAddressError):
        DemoProvider().fetch_account("nope")


# -- etherscan client ------------------------------------------------------

class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


class FakeSession:
    """Records requests and replays queued payloads."""

    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append(params)
        return FakeResponse(self.payloads.pop(0) if self.payloads else
                            {"status": "0", "message": "No transactions found", "result": []})


def make_provider(payloads, **kwargs):
    session = FakeSession(payloads)
    provider = EtherscanProvider(
        api_key="test-key", rate_limit_per_second=0, session=session, **kwargs
    )
    return provider, session


def test_requires_an_api_key():
    with pytest.raises(ProviderError, match="ETHERSCAN_API_KEY"):
        EtherscanProvider(api_key="")


def test_uses_the_v2_endpoint_with_a_chain_id():
    """V1 (api.etherscan.io/api, no chainid) has been retired by Etherscan."""
    provider, session = make_provider([{"status": "1", "result": "0"}])
    provider.fetch_account(ADDRESS)
    assert provider.base_url == "https://api.etherscan.io/v2/api"
    assert session.calls[0]["chainid"] == 1
    assert session.calls[0]["apikey"] == "test-key"


def test_reads_all_three_transfer_endpoints():
    provider, session = make_provider([{"status": "1", "result": "0"}])
    provider.fetch_account(ADDRESS)
    actions = [c["action"] for c in session.calls]
    assert "txlist" in actions and "txlistinternal" in actions and "tokentx" in actions


def test_parses_balance_and_transfers():
    txrow = {
        "hash": "0xdead", "blockNumber": "100", "timeStamp": "1700000000",
        "from": ADDRESS, "to": "0x" + "1" * 40, "value": "1500000000000000000",
        "isError": "0",
    }
    provider, _ = make_provider([
        {"status": "1", "result": "2000000000000000000"},
        {"status": "1", "result": [txrow]},
    ])
    snapshot = provider.fetch_account(ADDRESS)
    assert snapshot.balance_eth == Decimal("2")
    assert snapshot.transfers[0].value == Decimal("1.5")
    assert snapshot.transfers[0].kind == KIND_EXTERNAL


def test_token_decimals_are_honoured():
    """USDT has 6 decimals; dividing by 1e18 would under-report it by 10^12."""
    provider, _ = make_provider([
        {"status": "1", "result": "0"},
        {"status": "0", "message": "No transactions found", "result": []},
        {"status": "0", "message": "No transactions found", "result": []},
        {"status": "1", "result": [{
            "hash": "0x1", "blockNumber": "1", "timeStamp": "1",
            "from": ADDRESS, "to": "0x" + "2" * 40,
            "value": "5000000", "tokenSymbol": "USDT", "tokenDecimal": "6",
        }]},
    ])
    transfer = provider.fetch_account(ADDRESS).transfers[0]
    assert transfer.asset == "USDT"
    assert transfer.value == Decimal("5")


def test_reverted_transactions_are_marked():
    provider, _ = make_provider([
        {"status": "1", "result": "0"},
        {"status": "1", "result": [{
            "hash": "0x1", "blockNumber": "1", "timeStamp": "1",
            "from": ADDRESS, "to": "0x" + "2" * 40, "value": "1", "isError": "1",
        }]},
    ])
    assert provider.fetch_account(ADDRESS).transfers[0].is_error


def test_contract_creation_rows_are_dropped():
    """An empty 'to' used to become a graph node with a blank address."""
    provider, _ = make_provider([
        {"status": "1", "result": "0"},
        {"status": "1", "result": [{
            "hash": "0x1", "blockNumber": "1", "timeStamp": "1",
            "from": ADDRESS, "to": "", "value": "0", "isError": "0",
        }]},
    ])
    assert provider.fetch_account(ADDRESS).transfers == []


def test_no_transactions_found_is_an_empty_result_not_an_error():
    provider, _ = make_provider([
        {"status": "1", "result": "0"},
        {"status": "0", "message": "No transactions found", "result": []},
    ])
    assert provider.fetch_account(ADDRESS).transfers == []


def test_api_level_rejection_raises_rather_than_returning_garbage():
    """int('Invalid address format') used to crash with a ValueError 500."""
    provider, _ = make_provider([
        {"status": "0", "message": "NOTOK", "result": "Invalid address format"}
    ])
    with pytest.raises(ProviderError, match="Invalid address format"):
        provider.fetch_account(ADDRESS)


def test_pagination_is_bounded():
    """The old client looped `while True`, so a whale wallet ran forever."""
    full_page = [{
        "hash": f"0x{i}", "blockNumber": "1", "timeStamp": "1",
        "from": ADDRESS, "to": "0x" + "2" * 40, "value": "1", "isError": "0",
    } for i in range(100)]
    provider, session = make_provider(
        [{"status": "1", "result": "0"}] + [{"status": "1", "result": full_page}] * 200,
        max_pages=3, max_transactions=3000,
    )
    snapshot = provider.fetch_account(ADDRESS)
    # 1 balance call + at most max_pages per endpoint across three endpoints.
    assert len(session.calls) <= 1 + 3 * 3
    assert snapshot.truncated


def test_transaction_budget_is_respected():
    full_page = [{
        "hash": f"0x{i}", "blockNumber": "1", "timeStamp": "1",
        "from": ADDRESS, "to": "0x" + "2" * 40, "value": "1", "isError": "0",
    } for i in range(100)]
    provider, _ = make_provider(
        [{"status": "1", "result": "0"}] + [{"status": "1", "result": full_page}] * 50,
        max_pages=10, max_transactions=300,
    )
    assert len(provider.fetch_account(ADDRESS).transfers) <= 300


# -- factory ---------------------------------------------------------------

def test_build_provider_defaults_to_demo():
    assert build_provider(TestConfig).name == "demo"


def test_build_provider_rejects_an_unknown_name():
    class Bad(TestConfig):
        CHAIN_PROVIDER = "bitcoin-magic"

    with pytest.raises(ProviderError, match="Unknown CHAIN_PROVIDER"):
        build_provider(Bad)
