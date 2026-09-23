"""
Centralized, text/role-based locators for the portal DOM.

Every locator here must stay text/role-based per CLAUDE.md: buttons and
cross-page navigation use signed, session-bound `securemtoken` query params
that must never be extracted/hardcoded/replayed, so we always find the real
element in the live DOM by stable visible text or ARIA role instead of a
volatile ID suffix.

# TODO: this session has no access to the live portal. Every locator below
# is a best-effort guess at wording/structure from CLAUDE.md's flow
# descriptions. Verify each against the real DOM with `playwright codegen`
# (logged in manually) before relying on it, and correct wording/roles here.
"""

from __future__ import annotations

from playwright.sync_api import Locator, Page
import re


def logout_button(page) -> Locator:
    return page.get_by_role("link", name="Logout")


def service_referrals_button(page: Page) -> Locator:
    return page.locator("#Servicereferrals")


def service_referrals_nav(page: Page) -> Locator:
    return page.locator("a").filter(has_text="Service referrals").filter(visible=True).first


def incoming_referrals_tab(page: Page) -> Locator:
    #return page.locator("//li[@id='ProviderReferral_IncomingList_Tab']//a[@role='tab']")
    return page.get_by_role("tab", name="Incoming referrals")


def waitlist_tab(page: Page) -> Locator:
    return page.get_by_role("tab", name="Waitlist")


def accept_to_waitlist_button(row: Locator) -> Locator:
    btn = row.page.locator("button:has-text('ACCEPT TO WAITLIST')")
    return row.locator(btn)


def accept_button_in_modal(page: Page) -> Locator:
    return page.locator("button:text-is('Accept')").first


def all_waitlisted_rows(page: Page) -> Locator:
    return page.locator('.cardrow').all()


def expand_referral_row(row: Locator) -> Locator:
    btn = row.page.get_by_role("button", name=r"Expand details for")
    return row.locator(btn)


def view_client_report_button(row: Locator) -> Locator:
    btn = row.page.locator("button:has-text('VIEW CLIENT REPORT')")
    return row.locator(btn)


def view_referral_summary_button(row: Locator) -> Locator:
    btn = row.page.locator("a:has-text('VIEW REFERRAL SUMMARY AND CLIENT RECORD')")
    return row.locator(btn)


def client_summary_tab(page: Page) -> Locator:
    return page.get_by_role("tab", name="Client summary")


def client_details_tab(page: Page) -> Locator:
    return page.get_by_role("tab", name="Client details")


def client_approvals_tab(page: Page) -> Locator:
    return page.get_by_role("tab", name="Approvals")


def client_plans_tab(page: Page) -> Locator:
    return page.get_by_role("tab", name="Plans")


def get_page_index(page: Page) -> int:
    span = page.locator("li.current").locator("span").all()[1]
    return int(span.inner_text())


def available_page_indexes(page: Page) -> list[int]:
    links = page.get_by_role("link", name=re.compile(r"Page \d+")).all()
    return [int(a.inner_text()) for a in links]


def next_waitlist_page_btn(page: Page) -> Locator:
    return page.get_by_label(r"Next page -")


def get_waitlist_page_btn(page: Page, num: int) -> Locator:
    return page.get_by_text(f"{num}", exact=True)


def get_retry_link(page: Page) -> Locator:
   return page.get_by_role("link", name="Go back and try again;")


def field_value_by_label(page: Page, label: str) -> Locator:
    """Best-effort "label cell -> adjacent value cell" locator for simple HTML
    profile fields. Won't work for the pink/purple-row special cases in
    lead_fields_annotated.csv (CHSP Services, SAH Notes, Service Type
    Requirement) - those need dedicated locators once the real table
    structure is visible.
    """
    return page.get_by_text(label, exact=True).locator(
        "xpath=following-sibling::*[1]"
    )
