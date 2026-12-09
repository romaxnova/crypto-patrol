"""Routes, API contract, and the security regressions."""

import pytest

from cryptopatrol.web import limiter

PAGES = ["/", "/scan", "/services", "/about", "/contact", "/scanwallet", "/graphwallet"]


@pytest.mark.parametrize("path", PAGES)
def test_every_page_renders(client, path):
    """/about and /contact used to 500 because their templates did not exist."""
    assert client.get(path).status_code == 200


def test_scan_page_actually_contains_the_tool(client):
    """The original base.html declared no blocks, so scanwallet.html's entire
    {% block content %} — form, graph container, scripts — was discarded and
    /scanwallet served the marketing homepage instead."""
    body = client.get("/scan").get_data(as_text=True)
    for fragment in ['id="scan-form"', 'id="address"', 'id="cy"', "scan.js", "Counterparties"]:
        assert fragment in body

    home = client.get("/").get_data(as_text=True)
    assert body != home


def test_navigation_links_to_the_screener(client):
    """Nothing in the original linked to the tool; the nav was all '#' anchors."""
    assert 'href="/scan"' in client.get("/").get_data(as_text=True)


def test_health_and_status(client):
    assert client.get("/api/health").get_json() == {"status": "ok"}
    status = client.get("/api/status").get_json()
    assert status["provider"] == "demo"
    assert status["watchlist"]["sanctioned_addresses"] > 0


def test_scan_returns_a_full_report(client, address):
    report = client.post("/api/scan", json={"address": address}).get_json()
    assert report["address"] == address.lower()
    assert report["risk"]["rating"] in {"CRITICAL", "HIGH", "MEDIUM", "LOW", "MINIMAL"}
    assert 0 <= report["risk"]["score"] <= 100
    assert report["findings"]
    assert report["graph"]
    assert report["demo_data"] is True


def test_scan_accepts_form_and_query_input_too(client, address):
    assert client.post("/api/scan", data={"address": address}).status_code == 200
    assert client.get("/api/scan", query_string={"address": address}).status_code == 200


def test_checksummed_and_lowercase_input_agree(client, address):
    upper = client.post("/api/scan", json={"address": address}).get_json()
    lower = client.post("/api/scan", json={"address": address.lower()}).get_json()
    assert upper["address"] == lower["address"]
    assert upper["risk"]["score"] == lower["risk"]["score"]


@pytest.mark.parametrize("payload,expected", [
    ({}, 400),
    ({"address": ""}, 400),
    ({"address": "nope"}, 400),
    ({"address": "0x123"}, 400),
    ({"address": 12345}, 400),
])
def test_bad_input_is_rejected_with_400_not_500(client, payload, expected):
    response = client.post("/api/scan", json=payload)
    assert response.status_code == expected
    assert "error" in response.get_json()


def test_script_payload_in_the_address_field_is_rejected(client):
    """The old /get_summary interpolated the address into an HTML fragment that
    jQuery's .append() then executed."""
    response = client.post(
        "/api/scan", json={"address": '0x"><script>alert(1)</script>'}
    )
    assert response.status_code == 400
    assert response.content_type.startswith("application/json")
    assert "<script>" not in response.get_data(as_text=True)


def test_responses_are_json_not_html_fragments(client, address):
    response = client.post("/api/scan", json={"address": address})
    assert response.content_type.startswith("application/json")
    body = response.get_data(as_text=True)
    assert "<div" not in body and "<h3" not in body


@pytest.mark.parametrize("header,expected", [
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "strict-origin-when-cross-origin"),
])
def test_security_headers_present(client, header, expected):
    assert client.get("/").headers[header] == expected


def test_csp_blocks_inline_script(client):
    csp = client.get("/").headers["Content-Security-Policy"]
    assert "script-src 'self' https://cdnjs.cloudflare.com" in csp
    assert "'unsafe-inline'" not in csp.split("style-src")[0]
    assert "frame-ancestors 'none'" in csp


def test_unknown_page_returns_a_rendered_404(client):
    response = client.get("/definitely-not-a-page")
    assert response.status_code == 404
    assert "does not exist" in response.get_data(as_text=True)


def test_unknown_api_path_returns_json_404(client):
    response = client.get("/api/nope")
    assert response.status_code == 404
    assert response.get_json()["error"] == "Not found."


def test_rate_limiting_kicks_in(app, address):
    app.config["RATE_LIMIT_REQUESTS"] = 3
    limiter.reset()
    client = app.test_client()
    codes = [
        client.post("/api/scan", json={"address": address}).status_code
        for _ in range(5)
    ]
    assert codes.count(429) >= 1
    limiter.reset()


def test_graph_endpoint(client, address):
    body = client.post("/api/graph", json={"address": address}).get_json()
    assert body["address"] == address.lower()
    node_ids = {e["data"]["id"] for e in body["elements"] if "source" not in e["data"]}
    for edge in (e["data"] for e in body["elements"] if "source" in e["data"]):
        assert edge["source"] in node_ids and edge["target"] in node_ids
