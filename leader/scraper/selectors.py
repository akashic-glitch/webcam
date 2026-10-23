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


def reports_and_documents_button(page: Page) -> Locator:
    return page.locator("#Reportsanddocuments")


def service_referrals_nav(page: Page) -> Locator:
    return page.locator("a").filter(has_text="Service referrals").filter(visible=True).first


def incoming_referrals_tab(page: Page) -> Locator:
    #return page.locator("//li[@id='ProviderReferral_IncomingList_Tab']//a[@role='tab']")
    return page.get_by_role("tab", name="Incoming referrals")


def waitlist_tab(page: Page) -> Locator:
    return page.get_by_role("tab", name="Waitlist")


def all_rows(page: Page) -> Locator:
    return page.locator('.cardrow').all()


def accept_to_waitlist_button(row: Locator) -> Locator:
    return row.locator("button:has-text('ACCEPT TO WAITLIST')")


def accept_button_in_modal(page: Page) -> Locator:
    return page.locator("button:text-is('Accept')").first


def expand_referral_row(row: Locator) -> Locator:
    return row.get_by_role("button", name=r"Expand details for")


def view_client_report_button(row: Locator) -> Locator:
    return row.locator("button:has-text('VIEW CLIENT REPORT')")


def view_client_report_link(row: Locator) -> Locator:
    return row.locator("a").filter(has_text=r"View")


def view_referral_summary_button(row: Locator) -> Locator:
    return row.locator("a:has-text('VIEW REFERRAL SUMMARY AND CLIENT RECORD')")


def client_summary_tab(page: Page) -> Locator:
    return page.get_by_role("tab", name="Client summary")


def client_details_tab(page: Page) -> Locator:
    return page.get_by_role("tab", name="Client details")


def client_approvals_tab(page: Page) -> Locator:
    return page.get_by_role("tab", name="Approvals")


def client_plans_tab(page: Page) -> Locator:
    return page.get_by_role("tab", name="Plans")


def get_page_index(page: Page) -> int:
    spans = page.locator("li.current").locator("span").all()
    if len(spans) >= 2:
        return int(spans[1].inner_text())
    return -1


def available_page_indexes(page: Page) -> list[int]:
    links = page.get_by_role("link", name=re.compile(r"Page \d+")).all()
    return [int(a.inner_text()) for a in links]


def next_page_btn(page: Page) -> Locator:
    return page.get_by_label(r"Next page -")


def get_waitlist_page_btn(page: Page, num: int) -> Locator:
    return page.get_by_role("link", name=f"{num}")


def get_reports_page_btn(page: Page, num: int) -> Locator:
    return page.get_by_role("link", name=f"Page {num}")


def get_retry_link(page: Page) -> Locator:
   return page.get_by_role("link", name="Go back and try again;")


# def field_value_by_label(page: Page, label: str) -> Locator:
#     """Best-effort "label cell -> adjacent value cell" locator for simple HTML
#     profile fields. Won't work for the pink/purple-row special cases in
#     lead_fields_annotated.csv (CHSP Services, SAH Notes, Service Type
#     Requirement) - those need dedicated locators once the real table
#     structure is visible.
#     """
#     return page.get_by_text(label, exact=True).locator(
#         "xpath=following-sibling::*[1]"
#     )


def find_next_index(target_index: int, available_indexes: list[int]) -> int:
    best = available_indexes[0]
    for i in available_indexes[1:]:
        if abs(target_index - i) < abs(target_index - best):
            best = i
    return best


def extract_referral_id(row) -> str:
    matches = re.findall(r"AC\d{8}", row.inner_text())

    return matches[0] if len(matches) else "UNKNOWN"