"""
Thin Salesforce API wrapper so leader.ingester.ingest isn't hard-coded to one
client library.

# TODO: swap in whichever Salesforce client the team prefers - defaults to
# simple-salesforce (`pip install leader[salesforce]`) since it's the most
# common choice for this kind of integration, but nothing outside this file
# needs to know that.
"""

from __future__ import annotations

from typing import Protocol


class SalesforceClient(Protocol):
    def create_lead(self, data: dict) -> str:
        """Create a Lead record; return its new Salesforce ID."""
        ...


class SimpleSalesforceClient:
    """SalesforceClient backed by the `simple-salesforce` package."""

    def __init__(self, username: str, password: str, security_token: str, domain: str = "login"):
        from simple_salesforce import Salesforce  # optional dependency, imported lazily

        self._sf = Salesforce(
            username=username,
            password=password,
            security_token=security_token,
            domain=domain,
        )

    def create_lead(self, data: dict) -> str:
        result = self._sf.Lead.create(data)
        return result["id"]
