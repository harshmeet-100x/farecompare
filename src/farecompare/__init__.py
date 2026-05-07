"""FareCompare PoC — estimate Uber and Lyft fares from public rate-card data."""

from farecompare.log import configure_logging, get_logger

__all__ = ["configure_logging", "get_logger"]
__version__ = "0.1.0"

configure_logging()
