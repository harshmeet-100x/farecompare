"""Top-level Typer CLI. Phase 5 fills these out; Phase 0 ships them as stubs so
`farecompare --help` works end-to-end after `uv sync`."""

from __future__ import annotations

import typer
from rich.console import Console

from farecompare import __version__

app = typer.Typer(
    name="farecompare",
    help="Estimate Uber and Lyft fares across US cities. Internal PoC.",
    no_args_is_help=True,
    add_completion=False,
)
console = Console()


def _stub(phase: str) -> None:
    console.print(f"[yellow]Not implemented yet — {phase} will fill this in.[/yellow]")
    raise typer.Exit(code=2)


@app.command()
def version() -> None:
    """Print the package version."""
    console.print(f"farecompare [bold]{__version__}[/bold]")


@app.command()
def quote(origin: str, destination: str) -> None:
    """Quote Uber and Lyft fares for a route. (Phase 5)"""
    _stub("Phase 5 (CLI quote)")


@app.command()
def cities(sort: str = typer.Option("name", help="name | tier-count | confidence")) -> None:
    """List cities with rate-card coverage. (Phase 5)"""
    _stub("Phase 5 (cities)")


@app.command()
def doctor() -> None:
    """Health check across rate cards and scrapers. (Phase 5)"""
    _stub("Phase 5 (doctor)")


@app.command()
def scrape(
    source: str | None = typer.Option(None, help="Single source name."),
    all_: bool = typer.Option(False, "--all", help="Run every scraper."),
) -> None:
    """Trigger scraping. (Phase 2)"""
    _stub("Phase 2 (scrape)")


if __name__ == "__main__":
    app()
