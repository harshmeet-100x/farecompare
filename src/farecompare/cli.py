"""Top-level Typer CLI: `farecompare quote / cities / doctor / scrape / version`.

`quote` is the demo: rich table of every available tier ranked cheapest first
with a per-row confidence dot indicator and a savings line at the bottom.
`cities` and `doctor` are read-only views over the normalized rate cards.
`scrape` delegates to the Phase 2 scrapers CLI."""

from __future__ import annotations

import asyncio
from collections import Counter
from datetime import datetime, timezone
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from farecompare import __version__, paths
from farecompare.fares import FareEstimateResult, FareEstimationError, estimate_fare
from farecompare.fares.estimator import card_age_days
from farecompare.fares.store import load_rate_cards, reset_cache
from farecompare.routing import GeocodeError

app = typer.Typer(
    name="farecompare",
    help="Estimate Uber and Lyft fares across US cities. Internal PoC.",
    no_args_is_help=True,
    add_completion=False,
)
console = Console()


# ---------- formatting helpers ----------


def _confidence_dots(level: str) -> str:
    return {
        "high": "[green]●●●[/green]",
        "medium": "[yellow]●●[/yellow][dim]○[/dim]",
        "low": "[red]●[/red][dim]○○[/dim]",
    }.get(level, "[dim]○○○[/dim]")


def _money(low: float, high: float) -> str:
    return f"${low:.0f}–{high:.0f}"


def _render_quote(result: FareEstimateResult) -> None:
    # Header
    console.print(
        f"\n[bold]Route:[/bold] {result.origin_address} → {result.destination_address}"
    )
    console.print(
        f"[dim]Distance:[/dim] [bold]{result.distance_miles:.1f} mi[/bold] · "
        f"[dim]Duration:[/dim] [bold]{result.duration_minutes:.0f} min[/bold] · "
        f"[dim]City:[/dim] [bold]{result.city_name}[/bold]\n"
    )

    # Table
    table = Table(show_header=True, header_style="bold")
    table.add_column("Service", min_width=20)
    table.add_column("Estimate", justify="right", min_width=10)
    table.add_column("Conf", justify="center", min_width=6)
    table.add_column("Notes")

    cheapest_tier = result.cheapest.tier
    for est in result.estimates:
        notes = []
        if est.tier == cheapest_tier:
            notes.append("[bold yellow]★ Cheapest[/bold yellow]")
        if est.peak_hour_warning:
            notes.append("[orange3]peak hours[/orange3]")
        if est.rate_card_age_days > 180:
            notes.append("[red]stale data[/red]")

        row_style = "bold yellow" if est.tier == cheapest_tier else None
        table.add_row(
            est.tier_display_name,
            _money(est.fare_low, est.fare_high),
            _confidence_dots(est.confidence),
            " · ".join(notes),
            style=row_style,
        )
    console.print(table)

    # Savings line: compare against the cheapest tier from the *other* service.
    # That's the head-to-head "Lyft vs Uber" comparison that's actually useful,
    # not "$X less than the premium tier" which would always look impressive.
    cheapest = result.cheapest
    other_service_estimates = [
        e for e in result.estimates if e.service != cheapest.service
    ]
    if other_service_estimates:
        rival = min(other_service_estimates, key=lambda e: e.point_estimate)
        savings = rival.point_estimate - cheapest.point_estimate
        console.print(
            f"\n[bold]Cheapest:[/bold] {cheapest.tier_display_name} "
            f"({_money(cheapest.fare_low, cheapest.fare_high)}) — saves "
            f"~${savings:.0f} vs {rival.tier_display_name}"
        )
    else:
        console.print(
            f"\n[bold]Cheapest:[/bold] {cheapest.tier_display_name} "
            f"({_money(cheapest.fare_low, cheapest.fare_high)})"
        )

    # Warnings
    for warn in result.warnings:
        console.print(f"[yellow]⚠[/yellow] [dim]{warn}[/dim]")


# ---------- commands ----------


@app.command()
def version() -> None:
    """Print the package version."""
    console.print(f"farecompare [bold]{__version__}[/bold]")


@app.command()
def quote(origin: str, destination: str) -> None:
    """Quote Uber and Lyft fares between two addresses."""
    try:
        result = asyncio.run(estimate_fare(origin, destination))
    except GeocodeError as exc:
        console.print(f"[red]Couldn't resolve address:[/red] {exc}")
        raise typer.Exit(code=2)
    except FareEstimationError as exc:
        console.print(f"[red]No estimate:[/red] {exc}")
        raise typer.Exit(code=2)
    _render_quote(result)


@app.command()
def cities(
    sort: str = typer.Option("name", help="name | tier-count | confidence"),
) -> None:
    """List cities with rate-card coverage."""
    reset_cache()
    cards = load_rate_cards()
    if not cards:
        console.print("[red]No rate cards loaded.[/red] Run [bold]make scrape && make normalize[/bold].")
        raise typer.Exit(code=2)

    # Aggregate by city_id
    by_city: dict[str, dict] = {}
    for c in cards:
        agg = by_city.setdefault(
            c.city_id,
            {"name": c.city_name, "state": c.state or "", "tiers": [], "confidence": Counter()},
        )
        agg["tiers"].append(c.tier)
        agg["confidence"][c.confidence] += 1

    rows = []
    for cid, agg in by_city.items():
        most_common_conf = agg["confidence"].most_common(1)[0][0]
        rows.append({
            "city_id": cid,
            "name": agg["name"],
            "state": agg["state"],
            "tiers": len(agg["tiers"]),
            "confidence": most_common_conf,
        })

    sort_key = {
        "name": lambda r: r["name"].lower(),
        "tier-count": lambda r: -r["tiers"],   # descending
        "confidence": lambda r: {"high": 0, "medium": 1, "low": 2}.get(r["confidence"], 3),
    }.get(sort)
    if sort_key is None:
        console.print(f"[red]Unknown sort:[/red] {sort!r}. Choose: name | tier-count | confidence")
        raise typer.Exit(code=2)
    rows.sort(key=sort_key)

    table = Table(show_header=True, header_style="bold")
    table.add_column("City")
    table.add_column("State", style="dim")
    table.add_column("Tiers", justify="right")
    table.add_column("Confidence", justify="center")
    for r in rows:
        table.add_row(r["name"], r["state"], str(r["tiers"]), _confidence_dots(r["confidence"]))
    console.print(table)
    console.print(f"\n[dim]{len(rows)} cities · sorted by {sort}[/dim]")


@app.command()
def doctor() -> None:
    """Health check: rate cards loaded, freshness, scraper readiness."""
    reset_cache()
    cards = load_rate_cards()

    # Rate-card status
    table = Table(show_header=False, box=None, pad_edge=False)
    table.add_column(style="dim")
    table.add_column()

    if not cards:
        table.add_row("Rate cards loaded", "[red]0 — run scrape + normalize[/red]")
    else:
        ages = [card_age_days(c) for c in cards]
        confidences = Counter(c.confidence for c in cards)
        cities_count = len({c.city_id for c in cards})
        table.add_row("Rate cards loaded", f"[bold]{len(cards)}[/bold]")
        table.add_row("Cities covered", str(cities_count))
        table.add_row(
            "Confidence",
            f"high=[green]{confidences['high']}[/green] · "
            f"medium=[yellow]{confidences['medium']}[/yellow] · "
            f"low=[red]{confidences['low']}[/red]",
        )
        if ages:
            table.add_row(
                "Freshness",
                f"oldest={max(ages)}d · newest={min(ages)}d · "
                f"avg={sum(ages)//len(ages)}d",
            )
        stale = sum(1 for c in cards if c.stale)
        table.add_row("Stale cards (>180d)", f"{stale}")

    # Scraper status — listed sources + whether each has any raw data on disk
    from farecompare.scrapers import names as registered_source_names
    from farecompare.scrapers.storage import RawStorage

    scraper_lines: list[str] = []
    for n in registered_source_names():
        storage = RawStorage(n)
        entries = storage.all_entries()
        had_failures = storage.failures_path.exists() and storage.failures_path.stat().st_size > 0
        if entries:
            label = f"[green]ok[/green] ({len(entries)} entries)"
        elif had_failures:
            label = "[red]failures[/red]"
        else:
            label = "[dim]not run[/dim]"
        scraper_lines.append(f"{n}: {label}")
    table.add_row("Scrapers", "  ·  ".join(scraper_lines))

    # Output paths
    table.add_row("Rate cards path", f"[dim]{paths.RATE_CARDS}[/dim]")
    table.add_row("Now (UTC)", datetime.now(timezone.utc).isoformat(timespec="seconds"))

    console.print(table)


@app.command()
def scrape(
    source: Optional[str] = typer.Option(None, "--source", help="Single source name."),
    all_: bool = typer.Option(False, "--all", help="Run every registered scraper."),
) -> None:
    """Trigger scrapers (delegates to farecompare.scrapers.cli)."""
    if not source and not all_:
        console.print("[red]Specify --source <name> or --all[/red]")
        raise typer.Exit(code=2)

    from farecompare.scrapers.cli import _run_all, _run_one

    if source:
        asyncio.run(_run_one(source))
    else:
        asyncio.run(_run_all())


if __name__ == "__main__":
    app()
