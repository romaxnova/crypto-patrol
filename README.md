# CryptoPatrol

Screen an Ethereum address against sanctions and risk lists, map every counterparty it
has moved value with, and get an explainable risk rating.

It grew out of my work sourcing AML and crypto-investigation tools for the compliance
teams of one of the world's largest banks: I wanted to understand from the inside how such
tools reach a verdict.

![A wallet screening in demo mode: a risk score of 49, three listed counterparties flagged, and the counterparty table with exposure per address](docs/screenshot-scan.png)

*Demo mode: synthetic chain data and a fictional watchlist, labelled as such in the UI.*

```mermaid
flowchart LR
    A(["Ethereum address"]) --> V["Validate<br/>EIP-55 checksum"]
    V --> P["Fetch transfers<br/>demo generator or Etherscan"]
    P --> C["Group by counterparty<br/>reverted transactions excluded"]
    L[("Watchlists<br/>OFAC SDN, risk labels")] --> S
    C --> S["Screen and score<br/>exposure per asset"]
    S --> R(["Report<br/>rating, findings, counterparties, graph"])
```

```bash
git clone https://github.com/romaxnova/crypto-patrol && cd crypto-patrol
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
export FLASK_APP=wsgi.py
flask seed          # loads the demo watchlist
flask run           # http://127.0.0.1:5000
```

That works with no API key, no network access and no database server. Out of the box the
app runs on **synthetic chain data** and a **fictional watchlist**, both labelled as such in
the UI, so you can see the whole product working before wiring anything up.

---

## Going live

Two independent switches. Either can be flipped on its own.

**1. Real chain data** — a free key from [etherscan.io/apis](https://etherscan.io/apis):

```bash
export CHAIN_PROVIDER=etherscan
export ETHERSCAN_API_KEY=your_key_here
```

**2. A real sanctions list** — imports OFAC's published SDN list:

```bash
flask seed --ofac                 # download from treasury.gov
flask seed --ofac path/SDN.CSV    # or import a file you already have
```

The demo banner disappears once both are in place. Copy `.env.example` to `.env` for the
full set of options.

## Using it

**Web** — `/scan` takes an address and renders the rating, findings, counterparty table and
transfer graph.

**CLI**

```bash
flask scan 0x742d35Cc6634C0532925a3b844Bc454e4438f44e
flask scan 0x742d... --json
```

**HTTP API**

```bash
curl -X POST localhost:5000/api/scan \
     -H 'Content-Type: application/json' \
     -d '{"address":"0x742d35Cc6634C0532925a3b844Bc454e4438f44e"}'
```

| Endpoint | Purpose |
| --- | --- |
| `POST /api/scan` | Full report: risk, findings, counterparties, graph |
| `POST /api/graph` | Cytoscape elements only |
| `GET /api/status` | Provider, loaded lists, configured limits |
| `GET /api/health` | Liveness probe |

## How the risk score works

1. If the wallet is **itself** on a list, the score is 100 and nothing else matters.
2. Otherwise risk comes from **counterparty exposure**: how much value moved to or from
   listed or risk-labelled addresses.
3. Exposure is a share of volume **within each asset**, worst asset taken. Summing ETH and
   USDT into one figure would be meaningless without prices, and inventing a price is worse
   than admitting there isn't one.
4. Contributions combine as `1 − Π(1 − wᵢ)`, so several moderate exposures accumulate
   without any single one saturating the scale.

Ratings: `CRITICAL ≥80`, `HIGH ≥60`, `MEDIUM ≥35`, `LOW ≥10`, else `MINIMAL`.

Every point traces back to a named counterparty, its category, and the list it was found
on — a rating you cannot explain is a rating you cannot defend.

### Deliberate limits

- **One hop.** The wallet and its direct counterparties. Indirect exposure through
  intermediaries is not computed.
- **No fiat valuation.** No price feed is configured, so no USD totals are shown.
- **Reverted transactions are excluded.** They appear in Etherscan's `txlist` but moved no
  value; counting them inflates exposure.
- **Coverage equals the lists you load.** With only the demo fixture loaded, nothing real is
  being screened. The footer always shows what is loaded.
- Results are informational and are not legal advice or a compliance determination.

## Architecture

```
cryptopatrol/
  addresses.py        EIP-55 validation; one canonical lowercase form
  keccak.py           Keccak-256 (hashlib's SHA-3 uses different padding)
  config.py           environment-driven settings
  models.py           SanctionedAddress, AddressLabel, ScanCache
  repository.py       watchlist and label lookups
  service.py          scan orchestration and caching
  chain/              provider interface + Etherscan V2 client + demo generator
  screening/engine.py risk scoring and counterparty analysis
  data/               OFAC SDN parser, seeding, demo fixtures
  web/                pages, JSON API, rate limiter
```

Swapping `CHAIN_PROVIDER` swaps the whole data source; screening talks only to the
provider interface.

## Development

```bash
pip install -r requirements-dev.txt
pytest                      # 118 tests
pytest --cov=cryptopatrol
ruff check .
```

## Deployment

```bash
gunicorn wsgi:app --bind 0.0.0.0:$PORT --workers 2 --threads 4
```

The `Procfile` does this already. Set `SECRET_KEY` and `DATABASE_URL` (Postgres) in
production. The rate limiter is in-process, so it counts per worker — put a shared limiter
in front if you run several.

---

## Upgrading from v1

v1 could not work. `templates/base.html` declared no Jinja blocks, so every page that
extended it had its entire `{% block content %}` silently discarded — `/scanwallet`
returned the marketing homepage with no form, no graph container and no JavaScript, at
HTTP 200 with nothing in the logs. Nothing linked to the tool either.

Also fixed in this rewrite:

| Area | Was | Now |
| --- | --- | --- |
| Etherscan API | Retired V1 endpoint | V2 with `chainid`, retries, throttling |
| Coverage | Native ETH only | ETH + internal + ERC-20 |
| Sanctions screening | Never implemented | OFAC SDN ingestion and matching |
| Credentials | API key and Postgres password in source | Environment only |
| XSS | Address interpolated into HTML, `.append()`ed | JSON API, `textContent`, CSP |
| SQL `IN` | Raw tuple — raised on every scan | ORM `.in_()`, chunked |
| Address casing | Checksummed input missed every lookup | Normalised at the boundary |
| Pagination | Unbounded `while True` | Bounded pages and transaction budget |
| `/about`, `/contact` | HTTP 500, templates absent | Real pages |
| Failed transactions | Counted as value moved | Excluded |
| Tests / CI | None | 118 tests, GitHub Actions |

**If you ever deployed v1, rotate its credentials.** The Etherscan key and the Neon
Postgres password are still in this repository's git history; removing them from the
working tree does not revoke them.

## Licence

MIT — see [LICENSE](LICENSE).
