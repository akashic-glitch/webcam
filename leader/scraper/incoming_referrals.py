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
from leader.scraper.browser import open_service_referrals

logger = logging.getLogger("leader.scraper.incoming_referrals")

FIELD_GROUP = "accepted_to_waitlist"


def run(page: Page, ledger: Ledger, chunk_size: int = 200) -> int:
    """Accept up to chunk_size referrals from the Incoming referrals tab.

    Returns the number of referrals actually accepted this run - used by the
    caller to feed leader.notify.check_for_silent_run.
    """
    assert_logged_in(page)

    #page = open_service_referrals(page)
    selectors.service_referrals_button(page).click()
    page.wait_for_load_state()

    accepted = 0
    while accepted < chunk_size:
        assert_logged_in(page)

        row = selectors.first_referral_row(page)
        row.wait_for(state="visible")

        if row.count() == 0:
            logger.info("No more incoming referrals - stopping.")
            break

        referral_id = _extract_referral_id(row)
        if ledger.is_done(referral_id, {FIELD_GROUP}):
            # Mark as not done and try again
            logger.info(f"Retrying {referral_id}")
            ledger.upsert_field_group(referral_id, FIELD_GROUP, "not done")
            #logger.info("Referral %s already accepted, skipping.", referral_id)
            #break
            continue

        try:
            selectors.expand_referral_row(page).click()
            selectors.accept_to_waitlist_button(page).click()
            accept_btn = selectors.accept_button_in_modal(page)
            accept_btn.click()
            accept_btn.wait_for(state="detached")
            ledger.upsert_field_group(referral_id, FIELD_GROUP, "done")
            logger.info(f"Accepted {referral_id}")
            accepted += 1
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
