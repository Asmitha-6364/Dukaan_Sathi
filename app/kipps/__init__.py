"""Kipps.AI API integration package."""

from app.kipps.client import KippsAPIError, KippsClientProtocol, RealKippsClient, build_kipps_client
from app.kipps.mock_client import MockKippsClient

__all__ = [
    "KippsAPIError",
    "KippsClientProtocol",
    "MockKippsClient",
    "RealKippsClient",
    "build_kipps_client",
]
