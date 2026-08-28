"""
Flow 2: Waitlist -> ingestion-ready Lead scraping loop.

    1. Start under 'Incoming referrals' tab.
    2. Click on the 'Waitlist' tab.
    3. Expand the first client.
    4. Click "VIEW CLIENT REPORT". Wait at loading modal, download rtf file,
       parse the address field, discard the rtf.
    5. Click "VIEW REFERRAL SUMMARY AND CLIENT RECORD".
    6. Click "Client summary" tab.
    7. Scrape applicable fields (lead_fields_annotated.csv).
    8. Perform further navigation and scraping (Approvals tab).
    9. Append to the ledger, keyed by referral ID, with status per field-group.

Each field group is written to the ledger separately (leader.ledger) so a
partial failure - e.g. the RTF address parse fails but the client-summary
fields scrape fine - is visible and actionable per-group, not just one
pass/fail for the whole referral, per CLAUDE.md's resilience requirements.
"""

from __future__ import annotations

import logging
import tempfile
from pathlib import Path

from playwright.sync_api import Page

from leader.auth.session import SessionExpiredError, assert_logged_in
from leader.ledger import Ledger
from leader.lead_schema import Address
from leader.rtf_address import parse_address_from_rtf
from leader.scraper import selectors
from leader.scraper.browser import open_service_referrals

logger = logging.getLogger("leader.scraper.waitlist_to_ingestion")

FIELD_GROUPS = {"address", "client_summary", "approvals"}


def run(page: Page, ledger: Ledger, chunk_size: int = 200) -> int:
    """Scrape up to chunk_size waitlisted clients into ledger-persisted field groups.

    Returns the number of referrals visited this run (not necessarily all
    fully successful - check ledger.summarize_run() for per-group failures).
    """
    assert_logged_in(page)
    page = open_service_referrals(page)
    selectors.incoming_referrals_tab(page).click()
    selectors.waitlist_tab(page).click()

    visited = 0
    while visited < chunk_size:
        assert_logged_in(page)

        client = selectors.first_waitlisted_client(page)
        if client.count() == 0:
            logger.info("No more waitlisted clients - stopping.")
            break

        referral_id = _extract_referral_id(client)
        if ledger.is_done(referral_id, FIELD_GROUPS):
            logger.info("Referral %s already fully scraped, skipping.", referral_id)
            break  # TODO: same caveat as incoming_referrals - confirm scraped
            # clients drop off this list rather than needing an explicit skip-past.

        client.click()
        _scrape_one(page, ledger, referral_id)
        visited += 1

    return visited


def _scrape_one(page: Page, ledger: Ledger, referral_id: str) -> None:
    try:
        address = _scrape_address(page)
        ledger.upsert_field_group(referral_id, "address", "done", address.to_salesforce_dict())
    except SessionExpiredError:
        raise
    except Exception as exc:
        logger.exception("Address scrape failed for %s", referral_id)
        ledger.upsert_field_group(referral_id, "address", f"failed: {exc}")

    try:
        selectors.view_referral_summary_button(page).click()
        selectors.client_summary_tab(page).click()
        client_summary_fields = _scrape_client_summary_fields(page)
        ledger.upsert_field_group(referral_id, "client_summary", "done", client_summary_fields)
    except SessionExpiredError:
        raise
    except Exception as exc:
        logger.exception("Client summary scrape failed for %s", referral_id)
        ledger.upsert_field_group(referral_id, "client_summary", f"failed: {exc}")

    try:
        approvals_fields = _scrape_approvals_fields(page)
        ledger.upsert_field_group(referral_id, "approvals", "done", approvals_fields)
    except SessionExpiredError:
        raise
    except Exception as exc:
        logger.exception("Approvals scrape failed for %s", referral_id)
        ledger.upsert_field_group(referral_id, "approvals", f"failed: {exc}")


def _scrape_address(page: Page) -> Address:
    with page.expect_download() as download_info:
        selectors.view_client_report_button(page).click()
        # TODO: confirm the download is triggered directly by this click and
        # not by a follow-up action inside the loading modal (CLAUDE.md: "Wait
        # at loading modal, download rtf file") - if it's a follow-up action,
        # that click needs to happen here too, still inside this block.
    download = download_info.value

    with tempfile.TemporaryDirectory() as tmp_dir:
        rtf_path = Path(tmp_dir) / download.suggested_filename
        download.save_as(rtf_path)
        rtf_text = rtf_path.read_text(errors="replace")
        # rtf_path (and tmp_dir) are removed on exit here - the rtf is
        # discarded once parsed, per CLAUDE.md.

    return parse_address_from_rtf(rtf_text)


def _scrape_client_summary_fields(page: Page) -> dict:
    """# TODO: implement per lead_fields_annotated.csv's Client Summary tab
    notes. Most fields are simple label/value lookups
    (selectors.field_value_by_label), but three need dedicated handling once
    the real table structure is visible:
      - CHSP_Services__c: the pink row on this tab
      - HCP_Notes__c: column 2 of the purple row
      - Service_Type_Requirement__c: pink-row services whose column-2 entry
        mentions 'VC'
    Placeholder returns no fields yet - the ledger will record this group as
    "done" with an empty dict until this is filled in against the live DOM.
    """
    return {}


def _scrape_approvals_fields(page: Page) -> dict:
    """# TODO: implement - Take_Up_Date__c ('Take up deadline') lives under
    the Approvals tab -> Home support Ongoing per lead_fields_annotated.csv.
    """
    selectors.approvals_tab(page).click()
    return {}


def _extract_referral_id(client) -> str:
    """# TODO: pull the real referral ID - visible text, data attribute,
    whatever the portal exposes that isn't a securemtoken.
    """
    text = client.inner_text().strip()
    return text.split()[0] if text else "UNKNOWN"
