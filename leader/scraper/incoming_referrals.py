"""
Flow 1: Incoming referrals -> waitlist acceptance loop.

    1. Start under 'Incoming referrals' tab.
    2. Choose the first person on the list.
    3. Click "ACCEPT TO WAITLIST".
    4. Modal appears - click "ACCEPT".

Each accepted referral_id is recorded in the ledger under FIELD_GROUP so a
resumed run skips referrals already accepted.
"""

from __future__ import annotations

import logging
import re

from playwright.sync_api import Page

from leader.auth.session import SessionExpiredError, assert_logged_in
from leader.ledger import Ledger
from leader.scraper import selectors

logger = logging.getLogger("leader.scraper.incoming_referrals")

FIELD_GROUP = "accepted_to_waitlist"


def run(page: Page, ledger: Ledger, batch_size: int = 200) -> int:
    """Accept up to batch_size referrals from the Incoming referrals tab.

    Returns the number of referrals actually accepted this run - used by the
    caller to feed leader.notify.check_for_silent_run.
    """
    assert_logged_in(page)

    selectors.service_referrals_button(page).click()
    page.wait_for_load_state()

    accepted = 0
    row_index = 0
    page_index = 1

    while accepted < batch_size:
        page.wait_for_load_state()

        rows = selectors.all_waitlisted_rows(page)

        if len(rows) == 0:
            logger.info("Incoming referrals list empty - stopping.")
            break

        # Progress to the next page if necessary
        if row_index == len(rows):
            next_page = selectors.next_waitlist_page_btn(page)
            if next_page.count():
                next_page.click()
                page.wait_for_load_state()
                page_index += 1
                row_index = 0
                logger.info(f"### PAGE {page_index} ###")
                continue
            else:
                logger.info("No more pages - stopping")
                break

        row = rows[row_index]
        referral_id = _extract_referral_id(row)

        if ledger.is_done(referral_id, {FIELD_GROUP}):
            # Mark as not done and try again
            ledger.upsert_field_group(referral_id, FIELD_GROUP, "not done")
            logger.info(f"Retrying {referral_id}")
            continue

        try:
            selectors.expand_referral_row(row).click()
            accept_btn = selectors.accept_to_waitlist_button(row)
            if accept_btn.count() == 0:
                logger.info(f"Unable to accept referral for {referral_id}, skipping")
                row_index += 1
                continue
            accept_btn.click()
            accept_btn = selectors.accept_button_in_modal(page)
            accept_btn.click()
            accept_btn.wait_for(state="detached")
            
            accepted += 1
            row_index += 1

            ledger.upsert_field_group(referral_id, FIELD_GROUP, "done")
            logger.info(f"Accepted {referral_id} [{accepted}/{batch_size}]")
        except SessionExpiredError:
            raise
        except Exception as exc:
            logger.exception("Failed to accept referral %s", referral_id)
            ledger.upsert_field_group(referral_id, FIELD_GROUP, f"failed: {exc}")
            break  # avoid looping forever on a row that won't advance

    return accepted


def _extract_referral_id(row) -> str:
    matches = re.findall(r"AC\d{8}", row.inner_text())

    return matches[0] if len(matches) else "UNKNOWN"
