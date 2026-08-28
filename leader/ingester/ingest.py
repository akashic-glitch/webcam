"""
Reads fully-scraped ledger rows, fills the INGEST-only fields, translates
picklists, and calls the Salesforce API to create each Lead.

# TODO: the real INGEST-field business logic (Account_Type__c,
# Funding_Scheme__c, First_Entered__c, etc.) isn't specified yet -
# _fill_ingest_fields below is a placeholder. Likewise, client_summary and
# approvals scraping in leader.scraper.waitlist_to_ingestion are still
# stubs, so a Lead built from real ledger data today will typically fail
# Lead's required-field validation until that scraping is filled in - that's
# expected, and reported per-referral rather than crashing the batch.
"""

from __future__ import annotations

import logging
from datetime import date

from pydantic import ValidationError

from leader.ingester.picklists import translate_picklists
from leader.ingester.salesforce_client import SalesforceClient
from leader.ledger import Ledger
from leader.lead_schema import Address, Lead

logger = logging.getLogger("leader.ingester.ingest")

SCRAPE_FIELD_GROUPS = {"address", "client_summary", "approvals"}
INGEST_FIELD_GROUP = "ingested"


def run(ledger: Ledger, client: SalesforceClient, referral_ids: list[str]) -> int:
    """Ingest every referral_id that's fully scraped and not yet ingested.

    Idempotent: a referral_id already marked "ingested" in the ledger is
    skipped, so a resumed run never double-creates a Salesforce Lead.
    Returns the number of Leads successfully created this run.
    """
    pending = ledger.get_pending(referral_ids, {INGEST_FIELD_GROUP})
    created = 0

    for referral_id in pending:
        if not ledger.is_done(referral_id, SCRAPE_FIELD_GROUPS):
            logger.info("Referral %s not fully scraped yet, skipping ingest.", referral_id)
            continue

        try:
            lead = _build_lead(ledger.get_lead_data(referral_id))
            lead = _fill_ingest_fields(lead)
            lead = translate_picklists(lead)
            salesforce_id = client.create_lead(lead.to_salesforce_dict())
            ledger.upsert_field_group(
                referral_id, INGEST_FIELD_GROUP, "done", {"salesforce_id": salesforce_id}
            )
            created += 1
        except ValidationError as exc:
            logger.error("Referral %s failed Lead validation: %s", referral_id, exc)
            ledger.upsert_field_group(referral_id, INGEST_FIELD_GROUP, f"failed: {exc}")
        except Exception as exc:
            logger.exception("Referral %s failed to ingest", referral_id)
            ledger.upsert_field_group(referral_id, INGEST_FIELD_GROUP, f"failed: {exc}")

    return created


def _build_lead(raw: dict) -> Lead:
    """Reassemble a Lead from the flat dict the ledger accumulated across field
    groups - Address is stored flat (Street/City/State/PostalCode/Country,
    from Address.to_salesforce_dict()) since the ledger only knows about flat
    Salesforce-shaped data, so it has to be nested back before Lead(**raw)
    will accept it.
    """
    raw = dict(raw)
    address = Address(
        street=raw.pop("Street", None),
        city=raw.pop("City", None),
        state=raw.pop("State", None),
        postal_code=raw.pop("PostalCode", None),
        country=raw.pop("Country", "Australia"),
    )
    return Lead(address=address, **raw)


def _fill_ingest_fields(lead: Lead) -> Lead:
    """# TODO: real business logic for every INGEST-only field belongs here -
    Account_Type__c, Expected_Time__c, Funding_Scheme__c, MAC_ID_NDIS_ID__c,
    Referral_Source__c, HCP_Status__c. Placeholder only sets Status and
    First_Entered__c so to_salesforce_dict(include_unset_ingest_fields=True)
    has something concrete to check rather than everything being None.
    """
    return lead.model_copy(
        update={"lead_status": "New", "first_entered_as_sah_lead": date.today()}
    )
