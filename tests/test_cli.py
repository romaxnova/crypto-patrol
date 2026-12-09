"""CLI commands and API failure paths."""

import json
from unittest.mock import patch

from cryptopatrol.chain import ProviderError, RateLimitedError

ADDRESS = "0x742d35Cc6634C0532925a3b844Bc454e4438f44e"


def test_init_db(app):
    result = app.test_cli_runner().invoke(args=["init-db"])
    assert result.exit_code == 0
    assert "up to date" in result.output


def test_seed_loads_the_demo_watchlist(app):
    result = app.test_cli_runner().invoke(args=["seed"])
    assert result.exit_code == 0
    assert json.loads(result.output)["source"] == "DEMO_FIXTURE"


def test_seed_can_import_a_local_ofac_file(app, tmp_path):
    csv = tmp_path / "SDN.CSV"
    csv.write_text(
        '12345,"EXAMPLE","-0-","CYBER2","-0-","-0-","-0-","-0-","-0-","-0-","-0-",'
        '"Digital Currency Address - ETH 0x7F367cC41522cE07553e823bf3be79A889DEbe1B."\n'
    )
    result = app.test_cli_runner().invoke(args=["seed", "--no-demo", "--ofac", str(csv)])
    assert result.exit_code == 0
    assert json.loads(result.output)["evm_addresses"] == 1


def test_seed_reports_an_unreachable_ofac_source_clearly(app, tmp_path):
    result = app.test_cli_runner().invoke(
        args=["seed", "--no-demo", "--ofac", str(tmp_path / "missing.csv")]
    )
    assert result.exit_code != 0
    assert "OFAC import failed" in result.output


def test_scan_command_prints_a_readable_report(app):
    result = app.test_cli_runner().invoke(args=["scan", ADDRESS])
    assert result.exit_code == 0
    assert "Risk:" in result.output
    assert "Findings:" in result.output
    assert "Top counterparties:" in result.output


def test_scan_command_json_output(app):
    result = app.test_cli_runner().invoke(args=["scan", ADDRESS, "--json"])
    assert result.exit_code == 0
    assert json.loads(result.output)["address"] == ADDRESS.lower()


def test_scan_command_rejects_a_bad_address(app):
    result = app.test_cli_runner().invoke(args=["scan", "not-an-address"])
    assert result.exit_code != 0


# -- API failure paths -----------------------------------------------------

def test_provider_failure_returns_502_not_500(client):
    with patch("cryptopatrol.service.scan", side_effect=ProviderError("upstream down")):
        response = client.post("/api/scan", json={"address": ADDRESS})
    assert response.status_code == 502
    assert "upstream down" in response.get_json()["error"]


def test_upstream_rate_limit_returns_503(client):
    with patch("cryptopatrol.service.scan", side_effect=RateLimitedError("slow down")):
        response = client.post("/api/scan", json={"address": ADDRESS})
    assert response.status_code == 503
    assert "rate limiting" in response.get_json()["error"]


def test_unexpected_error_is_not_leaked_to_the_client(client):
    with patch("cryptopatrol.service.scan", side_effect=RuntimeError("secret internal detail")):
        response = client.post("/api/scan", json={"address": ADDRESS})
    assert response.status_code == 500
    assert "secret internal detail" not in response.get_data(as_text=True)


def test_graph_endpoint_reports_provider_failure(client):
    with patch("cryptopatrol.service.scan", side_effect=ProviderError("nope")):
        assert client.post("/api/graph", json={"address": ADDRESS}).status_code == 502


def test_graph_endpoint_requires_an_address(client):
    assert client.post("/api/graph", json={}).status_code == 400
