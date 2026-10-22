from __future__ import annotations

import logging
import tempfile
import csv
import re
import time
from pathlib import Path

from playwright.sync_api import Locator, Page

from leader.auth.session import SessionExpiredError, assert_logged_in
from leader.ledger import Ledger
from leader.lead_schema import Address
from leader.rtf_address import parse_client_from_rtf
from leader.scraper import selectors
from leader.ingester.salesforce_client import SalesforceClient

logger = logging.getLogger("leader.scraper.reports")

FIELD_GROUPS = {
    "address",
    "contact",
    "attachment",
}
IS_KNOWN_GROUP = "already_known"
IS_BAD_GROUP = "bad"

DELAY_AFTER_CLICK = 0.1


def run(
    page: Page,
    ledger: Ledger,
    id_csv: str,
    start_page: int = 1,
    batch_size: int = 200) -> int:

    # Load the requested referral ids if a csv file was given
    if id_csv:
        with open(id_csv, newline='', encoding='utf-8') as f:
            reader = csv.reader(f)
            next(reader)
            referral_ids = [line[0] for line in reader]

    sf = SalesforceClient()

    _do_login_to_reports(page)

    visited = 0
    row_index = 0
    page_index = 1
    #prev_index = 0
    target_index = start_page

    while visited < batch_size:
        page_index = selectors.get_page_index(page)

        # if page_index == prev_index:
        #     # site is refusing to advance pages, we must start again
        #     _to_first_waitlist_page(page)
        #     logger.info("Back to page 1")
        #     prev_index = 0
        #     continue
        if page_index != target_index:
            # navigate to the target using the footer links
            # available_indexes = selectors.available_page_indexes(page)
            # next_page_index = selectors.find_next_index(target_index, available_indexes)
            # logger.info(f"Jumping to page {next_page_index}")
            # selectors.get_reports_page_btn(page, next_page_index).click(force=True)

            next_page = selectors.next_page_btn(page)
            if next_page.count():
                next_page.click()
                time.sleep(DELAY_AFTER_CLICK)

            continue

        rows = selectors.all_rows(page)

        if len(rows) == 0:
            logger.info("Reports list empty - stopping.")
            break

        # Progress to the next page if necessary
        if row_index == len(rows):
            next_page = selectors.next_page_btn(page)
            if next_page.count():
                next_page.click()
                time.sleep(DELAY_AFTER_CLICK)
                target_index += 1
                row_index = 0
                continue
            else:
                logger.info("No more pages - stopping")
                break

        row = rows[row_index]
        referral_id = selectors.extract_referral_id(row)

        if id_csv:
            do_row = referral_id in referral_ids
        else:
            if ledger.is_done(referral_id, FIELD_GROUPS):
                do_row = False
            elif not ledger.all_groups_false(referral_id, {IS_KNOWN_GROUP}):
                do_row = False
            # elif sf.check_already_known(referral_id):
            #     logger.info("Referral %s is already in Salesforce.", referral_id)
            #     ledger.upsert_field_group(referral_id, IS_KNOWN_GROUP, True, None)
            #     do_row = False
            else:
                do_row = True

        if do_row:
            if _read_report(row, ledger, referral_id):
                visited += 1
                logger.info(f"Read report of {referral_id} [{visited}/{batch_size}]")

        row_index += 1

    logger.info(f"Read {visited}/{batch_size} reports.")
    return visited


def _do_login_to_reports(page: Page):
    assert_logged_in(page)
    selectors.reports_and_documents_button(page).click()
    page.wait_for_load_state()


def _read_report(row: Locator, ledger: Ledger, referral_id: str) -> bool:
    try:
        attachment, address, phone, mobile, email = _scrape_address_phone_email(row)
        if attachment:
            ledger.upsert_field_group(referral_id, "address", "done", address.to_salesforce_dict())
            ledger.upsert_field_group(referral_id, "contact", "done", {'contact': {'phone': phone, 'mobile': mobile, 'email': email}})
            ledger.upsert_field_group(referral_id, "attachment", "done", {'attachment': attachment})
            return True
    except SessionExpiredError:
        raise
    except Exception as exc:
        logger.exception("Address scrape failed for %s", referral_id)
        ledger.upsert_field_group(referral_id, "address", f"failed: {exc}")
        #ledger.upsert_field_group(referral_id, IS_BAD_GROUP, "yes")
        _attempt_restart(page)
        return False


def _scrape_address_phone_email(row: Locator) -> tuple[str, Address, str, str, str]:
    with row.page.expect_download() as download_info:
        selectors.view_client_report_link(row).click()
    download = download_info.value

    with tempfile.TemporaryDirectory() as tmp_dir:
        rtf_path = Path(tmp_dir) / download.suggested_filename
        download.save_as(rtf_path)
        rtf_text = rtf_path.read_text(errors="replace")

    return parse_client_from_rtf(rtf_text)

