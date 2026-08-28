"""
Swappable auth module for the My Aged Care Service Provider Portal.

Isolated behind ensure_authenticated() so the scraping loop never touches
auth internals - per CLAUDE.md, this is what becomes a fully unattended
federated/trusted-device flow later without the scraping loop itself
changing.

Today's reality: PRODA/myID-style federated identity with mobile-app MFA on
every fresh login, and no "remember this device" option available to us.
So this module is semi-attended by design: it persists storageState()
across runs so a session that's still alive (inactivity timeout not yet
hit) skips auth entirely, but any time that's not the case, it opens the
login page and blocks - with a generous timeout - for a human to clear the
MFA prompt once, then saves the new session.

# TODO: this session has no portal credentials or live browser to verify
# against. Confirm PORTAL_URL, the post-login marker used by
# _wait_for_human_login, and the actual inactivity-timeout window
# empirically (see CLAUDE.md TODOs) before relying on this for daily runs.
"""

from __future__ import annotations

import logging
from pathlib import Path

from playwright.sync_api import BrowserContext, Page, Playwright

from leader.auth.session import _is_login_page

logger = logging.getLogger("leader.auth")

PORTAL_URL = "https://myagedcare-serviceproviderportal.health.gov.au/"
DEFAULT_STORAGE_STATE_PATH = Path("storage_state.json")
HUMAN_LOGIN_TIMEOUT_MS = 5 * 60 * 1000  # 5 minutes to clear MFA on the mobile app


def ensure_authenticated(
    playwright: Playwright,
    storage_state_path: Path | str = DEFAULT_STORAGE_STATE_PATH,
    portal_url: str = PORTAL_URL,
    headless: bool = False,
) -> Page:
    """Return an authenticated Page already navigated to portal_url.

    Loads storage_state_path if it exists; if the resulting session is dead
    (redirects to login), or no saved state exists yet, opens the login page
    and waits for a human to clear MFA, then persists the fresh session back
    to storage_state_path for next time.

    Returns the same Page this navigated and authenticated on - it used to
    be closed here with only the (still-blank) BrowserContext returned, which
    meant callers had to context.new_page() a fresh, unnavigated page and
    every subsequent locator call silently timed out against about:blank.
    Reuse this page (or page.context to open more) instead of creating a new
    one.
    """
    storage_state_path = Path(storage_state_path)
    browser = playwright.chromium.launch(headless=headless)

    context = _open_context(browser, storage_state_path)
    page = context.new_page()
    page.goto(portal_url)

    if _is_login_page(page):
        logger.info("Session not valid (or none saved) - waiting for human MFA clearance.")
        _wait_for_human_login(page)
        context.storage_state(path=str(storage_state_path))
        logger.info("New session saved to %s", storage_state_path)
    else:
        logger.info("Resumed existing session from %s", storage_state_path)

    return page


def _open_context(browser, storage_state_path: Path) -> BrowserContext:
    if storage_state_path.exists():
        return browser.new_context(storage_state=str(storage_state_path))
    return browser.new_context()


def _wait_for_human_login(page, timeout_ms: int = HUMAN_LOGIN_TIMEOUT_MS) -> None:
    """Block until the post-login landing page appears.

    Waits for the "Service and Support Portal" span shown on the landing
    page once login (including MFA) completes - a stable text marker per
    CLAUDE.md's preference for text/role locators over volatile signals like
    URL substrings.
    """
    page.get_by_text("Service and Support Portal", exact=True).wait_for(timeout=timeout_ms)
