"""
Picklist label -> Salesforce API value translation.

Per lead_schema.py's own warning: picklist fields on a scraped Lead hold raw
portal labels, not validated Salesforce values, until this translation table
is populated from the real picklist configs (CLAUDE.md TODO - blocked on
access to those configs). Every field below defaults to an identity mapping
(label used as its own "translated" value) so the ingester runs end-to-end
today, but every write is unverified until the real values are filled in.

# TODO: replace every table below with the real Salesforce picklist API
# values once the configs are available. Do not treat any of these as
# correct - they are placeholders that happen to be introspectable so a
# missing translation is obvious (see translate_picklists' log warning).
"""

from __future__ import annotations

import logging

from leader.lead_schema import Lead

logger = logging.getLogger("leader.ingester.picklists")

# model_copy(update=...) sets attributes by Python field name, not by alias,
# so every lookup below has to translate the Salesforce alias back to it.
_ALIAS_TO_FIELD_NAME: dict[str, str] = {
    (field.alias or name): name for name, field in Lead.model_fields.items()
}

# Salesforce field name (alias) -> {scraped label: Salesforce API value}.
# Single-select picklist fields.
SINGLE_SELECT_PICKLISTS: dict[str, dict[str, str]] = {
    "Gender__c": {},
    "Level_Approved__c": {},
    "Account_Type__c": {},
    "Expected_Time__c": {},
    "Funding_Scheme__c": {},
    "Status": {},
    "MAC_ID_NDIS_ID__c": {},
    "Referral_Source__c": {},
    "HCP_Status__c": {},
}

# Multi-select picklist fields (list[str] on the model).
MULTI_SELECT_PICKLISTS: set[str] = {
    "Contact_Points__c",
    "Service_Type_Requirement__c",
}


def _translate_value(field: str, label: str) -> str:
    table = SINGLE_SELECT_PICKLISTS.get(field, {})
    if label not in table:
        logger.warning(
            "No real picklist mapping yet for %s=%r - using scraped label as-is.",
            field,
            label,
        )
        return label
    return table[label]


def translate_picklists(lead: Lead) -> Lead:
    """Return a copy of lead with picklist fields translated to Salesforce API values.

    Safe to call even before real picklist configs exist - untranslated
    values pass through unchanged (with a warning) rather than raising, so
    this doesn't block the rest of the ingest pipeline from being built and
    tested.
    """
    updates: dict = {}
    data = lead.model_dump(by_alias=True)

    for field in SINGLE_SELECT_PICKLISTS:
        value = data.get(field)
        if value:
            updates[_ALIAS_TO_FIELD_NAME[field]] = _translate_value(field, value)

    for field in MULTI_SELECT_PICKLISTS:
        values = data.get(field) or []
        if values:
            updates[_ALIAS_TO_FIELD_NAME[field]] = [_translate_value(field, v) for v in values]

    return lead.model_copy(update=updates)
