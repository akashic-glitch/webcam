"""Playwright launch/context helpers shared by both scraper flows."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

from leader.auth.portal_auth import DEFAULT_STORAGE_STATE_PATH, ensure_authenticated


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
    """
    with sync_playwright() as playwright:
        page: Page = ensure_authenticated(
            playwright, storage_state_path=storage_state_path, headless=headless
        )
        try:
            yield page
        finally:
            page.context.close()
