"""Pydantic models and error types shared by geocoding and routing."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class GeocodeError(Exception):
    """Raised when an address cannot be resolved to coordinates."""


class RoutingError(Exception):
    """Raised when OSRM fails to produce a route."""


class _ServerError(Exception):
    """Internal: HTTP 5xx — retried by tenacity. Not part of the public API."""


class Coordinates(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    display_name: str

    def as_pair(self) -> tuple[float, float]:
        return (self.lat, self.lon)


class RouteResult(BaseModel):
    distance_meters: float = Field(ge=0)
    duration_seconds: float = Field(ge=0)
    geometry: dict[str, Any]

    @property
    def distance_miles(self) -> float:
        return self.distance_meters * 0.000621371

    @property
    def duration_minutes(self) -> float:
        return self.duration_seconds / 60.0
