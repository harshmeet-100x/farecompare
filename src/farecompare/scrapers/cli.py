"""Scrapers CLI: list-sources, run --source X, run --all.

Invokable both as `python -m farecompare.scrapers.cli ...` and via the top-level
`farecompare scrape` Typer command (Phase 5 dispatches to here)."""

from __future__ import annotations

import asyncio

import typer
from rich.console import Console

from farecompare.scrapers import names as registered_names
from farecompare.scrapers.registry import get as get_scraper

app = typer.Typer(help="Run rate-card scrapers.", no_args_is_help=True, add_completion=False)
console = Console()


@app.command("list-sources")
def list_sources() -> None:
    """Print every registered source."""
    for n in registered_names():
        console.print(f"- [bold]{n}[/bold]")


async def _run_one(name: str) -> None:
    scraper_cls = get_scraper(name)
    scraper = scraper_cls()
    summary = await scraper.run()
    console.print(summary.render())


async def _run_all() -> None:
    for n in registered_names():
        console.print(f"\n[bold underline]== {n} ==[/bold underline]")
        try:
            await _run_one(n)
        except Exception as exc:
            console.print(f"[red]{n} aborted:[/red] {exc!r}")


@app.command()
def run(
    source: str | None = typer.Option(None, "--source", help="Single source name."),
    all_: bool = typer.Option(False, "--all", help="Run every registered scraper."),
) -> None:
    """Run one or all scrapers."""
    if not source and not all_:
        console.print("[red]Specify --source <name> or --all[/red]")
        raise typer.Exit(code=2)
    if source:
        asyncio.run(_run_one(source))
    else:
        asyncio.run(_run_all())


if __name__ == "__main__":
    app()
