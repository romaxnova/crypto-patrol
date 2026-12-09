"""Flask CLI commands: ``flask init-db``, ``flask seed``, ``flask scan``."""

from __future__ import annotations

import json

import click
from flask.cli import with_appcontext

from .data import seed as seeder
from .extensions import db


@click.command("init-db")
@with_appcontext
def init_db_command() -> None:
    """Create any missing tables."""
    db.create_all()
    click.echo("Database tables are up to date.")


@click.command("seed")
@click.option("--demo/--no-demo", default=True, help="Load the synthetic demo fixtures.")
@click.option(
    "--ofac", "ofac_source", default=None, is_flag=False, flag_value="__download__",
    help="Import the OFAC SDN list. Pass a path to a downloaded SDN.CSV, "
         "or use the bare flag to download it from treasury.gov.",
)
@with_appcontext
def seed_command(demo: bool, ofac_source: str | None) -> None:
    """Populate the screening lists."""
    db.create_all()

    if demo:
        click.echo(json.dumps(seeder.seed_demo(), indent=2))

    if ofac_source:
        source = None if ofac_source == "__download__" else ofac_source
        try:
            click.echo(json.dumps(seeder.seed_ofac(source), indent=2))
        except Exception as exc:  # network or parse failure is not fatal
            raise click.ClickException(
                f"OFAC import failed: {exc}\n"
                "If this machine has no access to treasury.gov, download "
                "SDN.CSV elsewhere and run: flask seed --ofac path/to/SDN.CSV"
            ) from exc


@click.command("scan")
@click.argument("address")
@click.option("--json", "as_json", is_flag=True, help="Print the raw report.")
@with_appcontext
def scan_command(address: str, as_json: bool) -> None:
    """Screen ADDRESS from the command line."""
    from .service import scan

    report = scan(address, use_cache=False)
    if as_json:
        click.echo(json.dumps(report, indent=2))
        return

    risk = report["risk"]
    click.echo(f"\n  {report['address']}")
    click.echo(f"  Risk: {risk['rating']} ({risk['score']}/100)")
    if report.get("demo_data"):
        click.echo("  NOTE: demo provider — synthetic chain data.")
    click.echo(f"  Balance: {report['balance_eth']:.4f} ETH")
    click.echo(f"  Transfers analysed: {report['activity']['transfers_analysed']}")

    click.echo("\n  Findings:")
    for finding in report["findings"]:
        click.echo(f"    [{finding['severity'].upper():>8}] {finding['title']}")
        click.echo(f"               {finding['detail']}")

    click.echo("\n  Top counterparties:")
    for cp in report["counterparties"][:10]:
        flag = " [LISTED]" if cp["sanctioned"] else ""
        click.echo(
            f"    {cp['address'][:12]}… {cp['name'][:34]:<36} "
            f"{cp['category']:<18} {cp['exposure_share']:5.1f}%{flag}"
        )
    click.echo("")


def register(app) -> None:
    app.cli.add_command(init_db_command)
    app.cli.add_command(seed_command)
    app.cli.add_command(scan_command)
