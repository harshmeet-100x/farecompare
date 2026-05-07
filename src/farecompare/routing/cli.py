"""Smoke-test CLI: `python -m farecompare.routing.cli "Novato, CA" "San Francisco, CA"`."""

from __future__ import annotations

import asyncio
import sys

from rich.console import Console
from rich.table import Table

from farecompare.routing import geocode, route

console = Console()


async def _run(origin_addr: str, destination_addr: str) -> int:
    origin = await geocode(origin_addr)
    destination = await geocode(destination_addr)
    result = await route(origin, destination)

    table = Table(title="Route", show_header=False, box=None)
    table.add_column(style="dim")
    table.add_column()
    table.add_row("Origin", f"{origin.display_name}\n[dim]{origin.lat:.4f}, {origin.lon:.4f}[/dim]")
    table.add_row(
        "Destination",
        f"{destination.display_name}\n[dim]{destination.lat:.4f}, {destination.lon:.4f}[/dim]",
    )
    table.add_row("Distance", f"{result.distance_miles:.1f} mi  ({result.distance_meters/1000:.1f} km)")
    table.add_row("Duration", f"{result.duration_minutes:.0f} min")
    console.print(table)
    return 0


def main() -> int:
    if len(sys.argv) != 3:
        console.print("[red]Usage:[/red] python -m farecompare.routing.cli <from> <to>")
        return 2
    return asyncio.run(_run(sys.argv[1], sys.argv[2]))


if __name__ == "__main__":
    raise SystemExit(main())
