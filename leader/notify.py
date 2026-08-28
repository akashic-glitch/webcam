"""
Alert-on-silence: a run that expected to process referrals but processed
zero of them should page someone, not fail quietly (see CLAUDE.md's
resilience requirements - nobody notices a broken unattended run the way a
human doing this task by hand would).

Notifier is deliberately a one-method protocol so this can be swapped for a
real Slack/PagerDuty/email hook later without touching any call site. The
default just logs at ERROR and lets the process exit non-zero, which is
enough for an external cron/monitoring wrapper to catch today.
"""

from __future__ import annotations

import logging
import sys
from typing import Protocol

logger = logging.getLogger("leader.notify")


class Notifier(Protocol):
    def alert(self, message: str) -> None: ...


class LoggingNotifier:
    """Default notifier: log at ERROR and exit non-zero.

    Swap for a Slack/PagerDuty/email-backed Notifier once a real alerting
    channel is chosen - every call site takes a Notifier, not this class.
    """

    def alert(self, message: str) -> None:
        logger.error(message)
        sys.exit(1)


def check_for_silent_run(
    referrals_seen: int,
    referrals_expected: bool,
    notifier: Notifier,
) -> None:
    """Call at the end of a run. Alerts if referrals were expected but none were processed."""
    if referrals_expected and referrals_seen == 0:
        notifier.alert(
            "Run processed zero referrals despite the portal showing referrals "
            "were expected - possible silent failure, needs manual check."
        )
