"""
Explicit session-death detection.

The portal times out from inactivity, not on a hard absolute lifetime (see
CLAUDE.md). Rather than letting a dead session surface as a confusing
"element not found" error partway through a click chain, every navigation
step should call assert_logged_in(page) first and get a clear,
specifically-typed SessionExpiredError instead.

# TODO: verify the real redirect-to-login URL pattern and/or a stable
# on-login-page marker element against the live portal (playwright codegen
# or just watching what a manual logout does), and update
# LOGIN_URL_MARKER / _is_login_page accordingly. Placeholder marker below is
# a best guess based on typical PRODA/myID-style portals.
"""

from __future__ import annotations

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
