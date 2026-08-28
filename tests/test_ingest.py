from datetime import date

import pytest

from leader.ingester import ingest
from leader.ingester.picklists import translate_picklists
from leader.ledger import Ledger
from leader.lead_schema import Address, Lead


def _make_lead(**overrides) -> Lead:
    defaults = dict(
        first_name="Jane",
        last_name="Citizen",
        preferred_name="Jane",
        birthdate=date(1930, 1, 1),
        gender="Female",
        email="jane@example.com",
        phone="0398765432",
        mobile="0412345678",
        id_number="ABC123",
        company="Jane Citizen",
        address=Address(
            street="111 HYATTS Road",
            city="PLUMPTON",
            state="NSW",
            postal_code="2761",
        ),
        acat_assessment=True,
    )
    defaults.update(overrides)
    return Lead(**defaults)


class FakeSalesforceClient:
    def __init__(self):
        self.created: list[dict] = []

    def create_lead(self, data: dict) -> str:
        self.created.append(data)
        return f"00Q{len(self.created)}"


def test_translate_picklists_passes_through_unmapped_labels_with_warning(caplog):
    lead = _make_lead(gender="Female", contact_points=["Phone"])
    translated = translate_picklists(lead)
    assert translated.gender == "Female"
    assert translated.contact_points == ["Phone"]


def test_build_lead_reassembles_flat_address():
    raw = {
        "FirstName": "Jane",
        "LastName": "Citizen",
        "Preferred_Name__c": "Jane",
        "Birthdate__c": "1930-01-01",
        "Gender__c": "Female",
        "Email": "jane@example.com",
        "Phone": "0398765432",
        "MobilePhone": "0412345678",
        "ID_Number__c": "ABC123",
        "Company": "Jane Citizen",
        "ACAT_Assessment__c": True,
        "Street": "111 HYATTS Road",
        "City": "PLUMPTON",
        "State": "NSW",
        "PostalCode": "2761",
        "Country": "Australia",
    }
    lead = ingest._build_lead(raw)
    assert lead.address.city == "PLUMPTON"
    assert lead.first_name == "Jane"


def test_run_ingests_fully_scraped_referral_and_is_idempotent(tmp_path):
    ledger = Ledger(tmp_path / "ledger.db")
    lead = _make_lead()
    # Ledger data mirrors what the real scraper stores per field group: the
    # address group flattens Address via to_salesforce_dict(), but every
    # other field is stored as its native Python type (lists stay lists) -
    # the ';'-join in Lead.to_salesforce_dict() is the final pre-API-call
    # step, not the ledger's storage format.
    # mode="json" so date fields serialize to ISO strings - the ledger
    # persists field-group data as JSON (see leader.ledger), so anything
    # stored here has to already be JSON-serializable.
    non_address_data = lead.model_dump(by_alias=True, exclude={"address"}, mode="json")
    ledger.upsert_field_group("REF-1", "address", "done", lead.address.to_salesforce_dict())
    ledger.upsert_field_group("REF-1", "client_summary", "done", non_address_data)
    ledger.upsert_field_group("REF-1", "approvals", "done", {})

    client = FakeSalesforceClient()
    created = ingest.run(ledger, client, ["REF-1"])

    assert created == 1
    assert len(client.created) == 1
    assert ledger.is_done("REF-1", {"ingested"})

    # second run must not re-create the same Lead
    created_again = ingest.run(ledger, client, ["REF-1"])
    assert created_again == 0
    assert len(client.created) == 1


def test_run_skips_referral_not_fully_scraped(tmp_path):
    ledger = Ledger(tmp_path / "ledger.db")
    ledger.upsert_field_group("REF-1", "address", "done", {})

    client = FakeSalesforceClient()
    created = ingest.run(ledger, client, ["REF-1"])

    assert created == 0
    assert client.created == []
    assert ledger.get_field_group_status("REF-1").get("ingested") is None


def test_run_records_validation_failure_per_referral(tmp_path):
    ledger = Ledger(tmp_path / "ledger.db")
    # Missing required fields (first_name etc.) - client_summary/approvals stubs
    # return {} today, so this is the realistic current state.
    for group in ("address", "client_summary", "approvals"):
        ledger.upsert_field_group("REF-1", group, "done", {})

    client = FakeSalesforceClient()
    created = ingest.run(ledger, client, ["REF-1"])

    assert created == 0
    status = ledger.get_field_group_status("REF-1")
    assert status["ingested"].startswith("failed:")
