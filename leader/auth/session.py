"""
Explicit session-death detection.

The portal times out from inactivity, not on a hard absolute lifetime (see
CLAUDE.md). Rather than letting a dead session surface as a confusing
"element not found" error partway through a click chain, every navigation
step should call assert_logged_in(page) first and get a clear,
specifically-typed SessionExpiredError instead.
"""

from __future__ import annotations

from leader.scraper import selectors
import logging

logger = logging.getLogger("leader.session")

LOGIN_URL_MARKER = "thirdparty-3.myac.gov.au"
# "Please select a method for logging in"


class SessionExpiredError(Exception):
    """Raised when the portal has redirected to login mid-run - stop, don't guess."""


def _is_login_page(page) -> bool:
    return LOGIN_URL_MARKER in page.url.lower()


def assert_logged_in(page) -> None:
    """Raise SessionExpiredError if the current page looks like the login page.

    Call this before any action that assumes an authenticated session,
    rather than letting a stale locator time out and get misread as a
    missing-element bug.
    """

    if not page.locator("span:has-text('Service and Support Portal')"):
        raise SessionExpiredError(
            "Text 'Service and Support Portal' not found. Are we logged in?"
        )

    if _is_login_page(page):
        raise SessionExpiredError(
            f"Portal redirected to what looks like the login page ({page.url}); "
            "session has expired mid-run."
        )

def logout(page) -> None:
    try:
        assert_logged_in(page)
        selectors.logout_button(page).click()
    except Exception as exc:
        logger.exception(f"Failed: {exc}")
