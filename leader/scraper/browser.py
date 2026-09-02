"""Playwright launch/context helpers shared by both scraper flows."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

from leader.auth.portal_auth import DEFAULT_STORAGE_STATE_PATH, ensure_authenticated
from leader.scraper import selectors


@contextmanager
def authenticated_context(
    storage_state_path: Path | str = DEFAULT_STORAGE_STATE_PATH,
    headless: bool = False,
):
    """Yield an authenticated, portal-loaded Page, closing its context on exit.

    Yields the actual Page ensure_authenticated navigated and logged in on -
    call context.new_page() here and you'd get a fresh, unnavigated
    about:blank page instead, disconnected from the session that was just
    established.

    headless defaults to False: CLAUDE.md flags that this portal's security
    level may behave differently under headless Chromium, and that's an open
    TODO to confirm empirically before trusting headless runs.
    """
    with sync_playwright() as playwright:
        page: Page = ensure_authenticated(
            playwright, storage_state_path=storage_state_path, headless=headless
        )
        try:
            yield page
        finally:
            page.context.close()

def logout(page: Page):
    selectors.logout_button(page).click()


# def open_service_referrals(page: Page) -> Page:
#     """Click the post-login hub's "Service referrals" tile and return the page it opens.

#     That tile opens the referrals app in a new browser tab/window (a
#     Playwright "popup") rather than navigating page itself - clicking it
#     without capturing the popup leaves page showing about:blank while the
#     real content loads somewhere Playwright was never told to look, and
#     every later locator call on the stale page times out. expect_popup()
#     is scoped to popups opened by this specific page, so it only catches
#     the one we're triggering.
#     """
#     with page.expect_popup() as popup_info:
#         selectors.service_referrals_button(page).click()
#     new_page = popup_info.value
#     new_page.wait_for_load_state()
#     return new_page
