"""Routing module: address → coordinates → driving distance/duration.

Public API:
    from farecompare.routing import geocode, route, Coordinates, RouteResult
"""

from farecompare.routing.models import (
    Coordinates,
    GeocodeError,
    RouteResult,
    RoutingError,
)
from farecompare.routing.nominatim import geocode
from farecompare.routing.osrm import route

__all__ = [
    "geocode",
    "route",
    "Coordinates",
    "RouteResult",
    "GeocodeError",
    "RoutingError",
]
