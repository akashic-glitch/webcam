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
pass/fail for the whole referral.md's resilience requirements.
"""

from __future__ import annotations

import logging
import tempfile
import csv
import re
from pathlib import Path

from playwright.sync_api import Locator, Page

from leader.auth.session import SessionExpiredError, assert_logged_in
from leader.ledger import Ledger
from leader.lead_schema import Address
from leader.rtf_address import parse_client_from_rtf
from leader.scraper import selectors
from leader.ingester.salesforce_client import SalesforceClient

logger = logging.getLogger("leader.scraper.waitlist_to_ingestion")

FIELD_GROUPS = {
    "address",
    "contact",
    "client_summary",
    "client_details",
    "approvals",
    "plans",
}
IS_KNOWN_GROUP = "already_known"
IS_BAD_GROUP = "bad"


def run(
    page: Page,
    ledger: Ledger,
    id_csv: str,
    start_page: int = 1,
    batch_size: int = 200,
    update_ingested: bool = False) -> int:
    """Scrape up to batch_size waitlisted clients into ledger-persisted field groups.

    Returns the number of referrals visited this run (not necessarily all
    fully successful - check ledger.summarize_run() for per-group failures).
    """

    # Load the requested referral ids if a csv file was given
    if id_csv:
        with open(id_csv, newline='', encoding='utf-8') as f:
            reader = csv.reader(f)
            next(reader)
            referral_ids = [line[0] for line in reader]

    sf = SalesforceClient()

    _do_login_to_waitlist(page)

    visited = 0
    row_index = 0
    page_index = 1
    prev_index = 0
    target_index = start_page

    while visited < batch_size:
        page.wait_for_load_state()
        page_index = selectors.get_page_index(page)

        if page_index == prev_index:
            # site is refusing to advance pages, we must start again
            _to_first_waitlist_page(page)
            logger.info("Back to page 1")
            prev_index = 0
            continue
        elif target_index != page_index:
            # navigate to the target using the footer links
            available_indexes = selectors.available_page_indexes(page)
            next_page_index = _find_next_index(target_index, available_indexes)
            logger.info(f"Jumping to page {next_page_index}")
            selectors.get_waitlist_page_btn(page, next_page_index).click()
            continue

        rows = selectors.all_waitlisted_rows(page)

        if len(rows) == 0:
            logger.info("Waitlist empty - stopping.")
            break

        # Progress to the next page if necessary
        if row_index == len(rows):
            next_page = selectors.next_waitlist_page_btn(page)
            if next_page.count():
                next_page.click()
                page.wait_for_load_state()
                prev_index = page_index
                target_index += 1
                row_index = 0
                logger.info(f"### FINISHED PAGE {page_index} ###")
                continue
            else:
                logger.info("No more pages - stopping")
                break

        row = rows[row_index]
        referral_id = _extract_referral_id(row)

        if id_csv:
            do_row = referral_id in referral_ids
        else:
            if ledger.is_done(referral_id, FIELD_GROUPS):
                do_row = False
            elif not ledger.all_groups_false(referral_id, {IS_KNOWN_GROUP, IS_BAD_GROUP}):
                do_row = False
            elif sf.check_already_known(referral_id):
                logger.info("Referral %s is already in Salesforce.", referral_id)
                ledger.upsert_field_group(referral_id, IS_KNOWN_GROUP, True, None)
                do_row = False
            else:
                do_row = True

        if do_row:
            logger.info(f"Doing row {row_index + 1}/{len(rows)} of page {page_index}")
            if _scrape_one(row, ledger, referral_id):
                visited += 1
                logger.info(f"Scraped {referral_id} [{visited}/{batch_size}]")

        row_index += 1

    logger.info(f"Scraped {visited}/{batch_size} profiles.")
    return visited


def _scrape_one(row: Locator, ledger: Ledger, referral_id: str) -> bool:
    selectors.expand_referral_row(row).click()
    page = row.page

    # First name
    first_name = row.locator(".firstname .value").inner_text()
    ledger.upsert_field_group(referral_id, "first_name", "done", {'first_name': first_name})

    # Preferred contact number
    rowtext = row.locator(".popupdata").inner_text()
    match = re.search(r"Preferred contact number\s+([\w ]+)\n", rowtext)
    if match:
        ledger.upsert_field_group(
            referral_id, "preferred_phone", "done", {'preferred_phone': match.group(1)}
        )

    # Address, phone, mobile and email
    try:
        section, address, phone, mobile, email = _scrape_address_phone_email(row)
        ledger.upsert_field_group(referral_id, "address", "done", address.to_salesforce_dict())
        ledger.upsert_field_group(referral_id, "contact", "done", {'contact': {'phone': phone, 'mobile': mobile, 'email': email}})
        ledger.upsert_field_group(referral_id, "attachment", "done", {'attachment': section})
    except SessionExpiredError:
        raise
    except Exception as exc:
        logger.exception("Address scrape failed for %s", referral_id)
        ledger.upsert_field_group(referral_id, "address", f"failed: {exc}")
        ledger.upsert_field_group(referral_id, IS_BAD_GROUP, "yes")
        _attempt_restart(page)
        return False

    # Client summary tab
    try:
        selectors.view_referral_summary_button(row).click()
        client_summary_fields = _scrape_client_summary_fields(page)
        if not client_summary_fields:
            ledger.upsert_field_group(referral_id, IS_BAD_GROUP, "yes")
            logger.exception(f"{referral_id}: summary tab unavailable, returning to list.")
            selectors.service_referrals_nav(page).click()
            return False

        ledger.upsert_field_group(referral_id, "client_summary", "done", client_summary_fields)
    except SessionExpiredError:
        raise
    except Exception as exc:
        logger.exception("Client summary scrape failed for %s", referral_id)
        ledger.upsert_field_group(referral_id, "client_summary", f"failed: {exc}")
        ledger.upsert_field_group(referral_id, IS_BAD_GROUP, "yes")
        _attempt_restart(page)
        return False

    # Client details tab
    try:
        details_fields = _scrape_client_details_fields(page)
        if not details_fields:
            ledger.upsert_field_group(referral_id, IS_BAD_GROUP, "yes")
            logger.exception(f"{referral_id}: details tab unavailable, returning to list.")
            selectors.service_referrals_nav(page).click()
            return False
        ledger.upsert_field_group(referral_id, "client_details", "done", details_fields)
    except SessionExpiredError:
        raise
    except Exception as exc:
        logger.exception("Client details scrape failed for %s", referral_id)
        ledger.upsert_field_group(referral_id, "client_details", f"failed: {exc}")
        ledger.upsert_field_group(referral_id, IS_BAD_GROUP, "yes")
        _attempt_restart(page)
        return False

    # Approvals tab
    try:
        approvals_fields = _scrape_approvals_fields(page)
        if not approvals_fields:
            ledger.upsert_field_group(referral_id, IS_BAD_GROUP, "yes")
            logger.exception(f"{referral_id}: approvals tab unavailable, returning to list.")
            selectors.service_referrals_nav(page).click()
            return False
        ledger.upsert_field_group(referral_id, "approvals", "done", approvals_fields)
    except SessionExpiredError:
        raise
    except Exception as exc:
        logger.exception("Approvals scrape failed for %s", referral_id)
        ledger.upsert_field_group(referral_id, "approvals", f"failed: {exc}")
        ledger.upsert_field_group(referral_id, IS_BAD_GROUP, "yes")
        _attempt_restart(page)
        return False

    # Plans tab
    try:
        plans_fields = _scrape_plans_fields(page)
        if not plans_fields:
            ledger.upsert_field_group(referral_id, IS_BAD_GROUP, "yes")
            logger.exception(f"{referral_id}: plans tab unavailable, returning to list.")
            selectors.service_referrals_nav(page).click()
            return False
        ledger.upsert_field_group(referral_id, "plans", "done", plans_fields)
    except SessionExpiredError:
        raise
    except Exception as exc:
        logger.exception("Plans scrape failed for %s", referral_id)
        ledger.upsert_field_group(referral_id, "plans", f"failed: {exc}")
        ledger.upsert_field_group(referral_id, IS_BAD_GROUP, "yes")
        _attempt_restart(page)
        return False


    # Navigate back to the waitlist
    selectors.service_referrals_nav(page).click()
    return True
    #page.wait_for_load_state()

def _do_login_to_waitlist(page: Page):
    assert_logged_in(page)
    selectors.service_referrals_button(page).click()
    page.wait_for_load_state()
    selectors.waitlist_tab(page).click()

def _to_first_waitlist_page(page: Page):
    selectors.incoming_referrals_tab(page).click()
    selectors.waitlist_tab(page).click()

def _scrape_address_phone_email(row: Locator) -> tuple[str, Address, str, str, str]:
    with row.page.expect_download() as download_info:
        selectors.view_client_report_button(row).click()
    download = download_info.value

    with tempfile.TemporaryDirectory() as tmp_dir:
        rtf_path = Path(tmp_dir) / download.suggested_filename
        download.save_as(rtf_path)
        rtf_text = rtf_path.read_text(errors="replace")

    return parse_client_from_rtf(rtf_text)

def _scrape_client_details_fields(page: Page) -> dict:
    tab = selectors.client_details_tab(page)
    if not tab.count(): return {}
    else: tab.click()

    h3 = page.get_by_role("heading", name="Personal information")
    personal_info = page.locator(".edit-group").filter(has=h3)

    h3 = page.get_by_role("heading", name="Primary Contact")
    primary_contact = page.locator(".edit-group").filter(has=h3)

    h3 = page.get_by_role("heading", name="Communication requirements")
    communication_reqs = page.locator(".edit-group").filter(has=h3)

    return {
        'personal_info_dump': personal_info.all_inner_texts(),
        'primary_contact_dump': primary_contact.all_inner_texts(),
        'communication_dump': communication_reqs.all_inner_texts(),
    }

def _scrape_client_summary_fields(page: Page) -> dict:
    tab = selectors.client_summary_tab(page)
    if not tab.count(): return {}
    else: tab.click()

    header = page.locator("div.line-break.tabbed-view-header")
    assessments_row = page.locator(".panel.list-panel").first.locator(".row")
    chsp_row = page.locator(".chsp").locator(".col-sm-10") # PINK
    sah_row = page.locator(".sah.row").locator(".col-sm-6").all() # PURPLE

    return {
        'header_dump': header.all_inner_texts(),
        'assessments_dump': assessments_row.all_inner_texts(),
        'chsp_dump': chsp_row.all_inner_texts(),
        'sah_dump': sah_row[1].all_inner_texts() if len(sah_row) > 1 else [],
    }


def _scrape_approvals_fields(page: Page) -> dict:
    """ Take_Up_Date__c ('Take up deadline') lives under
    the Approvals tab -> Home support Ongoing.
    """
    tab = selectors.client_approvals_tab(page)
    if not tab.count(): return {}
    else: tab.click()

    home_support = page.locator("#CurrentHomesupport_0")

    return {
        'home_support_dump': home_support.all_inner_texts(),
    }

def _scrape_plans_fields(page: Page) -> dict:
    tab = selectors.client_plans_tab(page)
    if not tab.count(): return {}
    else: tab.click()

    page.get_by_role("button", name="Expand assessment summary").click()
    summary = page.locator("div[id='summary'] div[class='detailsummary'] div")

    return {
        'summary': summary.all_inner_texts(),
    }

def _extract_referral_id(row) -> str:
    matches = re.findall(r"AC\d{8}", row.inner_text())

    return matches[0] if len(matches) else "UNKNOWN"

def _attempt_restart(page: Page):
    logger.info("Attempting retry link back to start")
    link = selectors.get_retry_link(page)
    if link.count():
        link.click()
        _do_login_to_waitlist(page)

def _find_next_index(target_index: int, available_indexes: list[int]) -> int:
    best = available_indexes[0]
    for i in available_indexes[1:]:
        if abs(target_index - i) < abs(target_index - best):
            best = i
    return best
