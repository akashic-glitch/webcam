"""
Lead schema — shared between the portal scraper and the Salesforce ingester.

Field provenance (matches the reviewed field list):
  - HTML   : scraped directly from the client profile pages on the portal
  - RTF    : parsed out of the downloaded .rtf client summary document
  - INGEST : not scraped at all — filled in by the ingestion step's own
             business logic before the Salesforce API call. Left as None
             by the scraper; the ingester is responsible for setting these
             before calling Lead.create()/update().

Salesforce API quirks this model accounts for:
  - Picklist (Multi-Select) fields are modelled as list[str] here, but the
    Salesforce API expects a single ';'-joined string on write. Handled in
    to_salesforce_dict().
  - Picklist values must match the *exact* API value configured in
    Salesforce (case-sensitive). Scraped portal text is stored here as
    "raw scraped label", not "validated Salesforce value" — a translation
    step belongs in the ingester once you have the real picklist configs.
  - Address is not a single writable field on Lead — Salesforce expects
    discrete Street / City / State / PostalCode / Country fields. Modelled
    here as a nested Address so the RTF parser only fills in components,
    never assembles a single blob that Salesforce would reject.
"""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, ConfigDict, Field

import re


class Address(BaseModel):
    """Parsed out of the downloaded RTF client summary — the one field not on the HTML profile."""

    street: str | None = None
    city: str | None = None  # "Suburb" on the portal
    state: str | None = None
    postal_code: str | None = None
    country: str = "Australia"

    def to_salesforce_dict(self) -> dict:
        return {
            "Street": self.street,
            "City": self.city,
            "State": self.state,
            "PostalCode": self.postal_code,
            "Country": self.country,
        }

    def format(self):
        if self.street:
            self.street = re.match(r"^[^\d]*(\d.*)$", self.street).group(1)
            self.street = self.street.replace(", ", "/")
            self.street = " ".join([w.capitalize() for w in self.street.split(" ")])
        if self.city:
            self.city = " ".join([w.capitalize() for w in self.city.split(" ")])

class Lead(BaseModel):
    """
    One accepted referral, shaped for Salesforce's Lead object. Populated in
    two passes:

      1. The scraper fills every HTML/RTF field at the point the referral is
         accepted and its profile is read. INGEST fields are left as None.
      2. The ingester fills the INGEST fields, translates picklist labels to
         validated Salesforce values, then calls the Lead API.
    """

    model_config = ConfigDict(populate_by_name=True)

    # --- Identity / contact (HTML) ---
    first_name: str = Field(..., alias="FirstName")
    last_name: str = Field(..., alias="LastName")
    middle_name: str | None = Field(None, alias="MiddleName")
    suffix: str | None = Field(None, alias="Suffix") # not used atm
    preferred_name: str = Field(
        ...,
        alias="Preferred_Name__c",
        description="Bracketed portion of the full name if present, else First Name.",
    )
    birthdate: date = Field(..., alias="Birthdate__c")
    gender: str = Field(..., alias="Gender__c")

    email: str = Field(..., alias="Email")
    phone: str = Field(..., alias="Phone")
    mobile: str = Field(..., alias="MobilePhone")
    alt_phone: str | None = Field(None, alias="Alt_Phone__c")
    alt_contact_description: str | None = Field(None, alias="Alt_Contact_Description__c")
    contact_description: str | None = Field(None, alias="Contact_Description__c")
    contact_points: list[str] = Field(default_factory=list, alias="Contact_Points__c")

    id_number: str = Field(..., alias="ID_Number__c")
    primary_language: str | None = Field(None, alias="Primary_Language__c")
    interpreter_details: str | None = Field(None, alias="Interpreter_Details__c")
    mac_summary: str | None = Field(None, alias="MAC_Summary__c")

    # --- Address (RTF) ---
    address: Address

    # --- Assessment / care detail (HTML) ---
    acat_assessment: bool = Field(..., alias="ACAT_Assessment__c")
    acat_assessment_date: date | None = Field(None, alias="ACAT_Assessment_Date__c")
    level_approved: str | None = Field(None, alias="Level_Approved__c")
    chsp_services: str | None = Field(None, alias="CHSP_Services__c")
    description: str | None = Field(None, alias="Description") # not required
    sah_notes: str | None = Field(None, alias="HCP_Notes__c")
    service_type_requirement: str | None = Field(None, alias="Service_Type_Requirement__c")
    external_sign_up_date: date | None = Field(None, alias="External_Sign_Up_Date__c")
    take_up_date: date | None = Field(None, alias="Take_Up_Date__c")

    # --- INGEST: filled by the ingester's business logic, never scraped ---
    account_type: str | None = Field(None, alias="Account_Type__c")
    expected_time: str | None = Field(None, alias="Expected_Time__c")
    first_entered_as_sah_lead: date | None = Field(None, alias="First_Entered__c")
    last_wait_time_update: date | None = Field(None, alias="Last_Wait_Time_Update__c")
    funding_scheme: str | None = Field(None, alias="Funding_Scheme__c")
    lead_status: str | None = Field(None, alias="Status")
    mac_id_ndis_id: str | None = Field(None, alias="MAC_ID_NDIS_ID__c")
    referral_source: str | None = Field(None, alias="Referral_Source__c")
    sah_status: str | None = Field(None, alias="HCP_Status__c")
    region: str | None = Field(None, alias="Region__c")

    def to_salesforce_dict(self, include_unset_ingest_fields: bool = False) -> dict:
        """
        Shape this record for Lead.create()/update():
          - multi-select picklists joined with ';'
          - dates as ISO 'YYYY-MM-DD' strings
          - Address expanded into its own top-level API fields
          - fields still None (not yet set by ingestion) dropped, unless
            include_unset_ingest_fields=True — handy for asserting nothing
            required got missed before you actually call the API.
        """
        data = self.model_dump(by_alias=True, exclude={"address"})
        out: dict = {}
        for key, value in data.items():
            if value is None:
                if not include_unset_ingest_fields:
                    continue
            elif isinstance(value, list):
                value = ";".join(value)
            elif isinstance(value, date):
                value = value.isoformat()
            out[key] = value
        out.update(self.address.to_salesforce_dict())
        return out
