"""
Daily entrypoint: `leader scrape-incoming`, `leader scrape-waitlist`,
`leader ingest`. One human runs one of these, clears the MFA prompt once if
a fresh login is needed, and the batch does the rest - chunked, resumable,
per-referral fault-isolated, per CLAUDE.md.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys

from leader.ledger import DEFAULT_LEDGER_PATH, Ledger
from leader.notify import LoggingNotifier, check_for_silent_run
from leader.scraper import incoming_referrals, waitlist_to_ingestion
from leader.scraper.browser import authenticated_context
from leader.auth.session import assert_logged_in, logout

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("leader.cli")


def _add_common_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--ledger-path", default=str(DEFAULT_LEDGER_PATH), help="Path to the SQLite ledger."
    )


def _cmd_login(args: argparse.Namespace) -> int:
    with authenticated_context(storage_state_path=args.storage_state) as page:
        assert_logged_in(page)
        logger.info("Logged in")

    return 0


def _cmd_logout(args: argparse.Namespace) -> int:
    with authenticated_context(
        storage_state_path=args.storage_state, headless=args.headless
    ) as page:
        logout(page)
        logger.info("Logged out")

    return 0


def _cmd_scrape_incoming(args: argparse.Namespace) -> int:
    with Ledger(args.ledger_path) as ledger, authenticated_context(
        storage_state_path=args.storage_state, headless=args.headless
    ) as page:
        accepted = incoming_referrals.run(page, ledger, batch_size=args.batch_size)
        logger.info("Accepted %d referral(s) to waitlist.", accepted)
        check_for_silent_run(
            referrals_seen=accepted,
            referrals_expected=args.expect_referrals,
            notifier=LoggingNotifier(),
        )
    return 0


def _cmd_scrape_waitlist(args: argparse.Namespace) -> int:
    with Ledger(args.ledger_path) as ledger, authenticated_context(
        storage_state_path=args.storage_state, headless=args.headless
    ) as page:
        visited = waitlist_to_ingestion.run(page, ledger, batch_size=args.batch_size)
        #summary = ledger.summarize_run(waitlist_to_ingestion.FIELD_GROUPS)
        #logger.info("Visited %d waitlisted client(s). Ledger summary: %s", visited, summary)
        check_for_silent_run(
            referrals_seen=visited,
            referrals_expected=args.expect_referrals,
            notifier=LoggingNotifier(),
        )
    return 0


def _cmd_ingest(args: argparse.Namespace) -> int:
    # Local import: keeps the simple-salesforce dependency optional for
    # everything else in the CLI.
    from leader.ingester import ingest
    from leader.ingester.salesforce_client import SimpleSalesforceClient

    missing = [
        var
        for var in ("SF_USERNAME", "SF_PASSWORD", "SF_SECURITY_TOKEN")
        if not os.environ.get(var)
    ]
    if missing:
        logger.error("Missing required environment variable(s): %s", ", ".join(missing))
        return 1

    client = SimpleSalesforceClient(
        username=os.environ["SF_USERNAME"],
        password=os.environ["SF_PASSWORD"],
        security_token=os.environ["SF_SECURITY_TOKEN"],
        domain=os.environ.get("SF_DOMAIN", "login"),
    )

    with Ledger(args.ledger_path) as ledger:
        referral_ids = ledger.all_referral_ids()
        created = ingest.run(ledger, client, referral_ids)
        logger.info("Ingested %d Lead(s) into Salesforce.", created)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="leader")
    subparsers = parser.add_subparsers(dest="command", required=True)

    scrape_incoming = subparsers.add_parser(
        "scrape-incoming", help="Accept incoming referrals to the waitlist."
    )
    scrape_incoming.add_argument("--batch-size", type=int, default=200)
    scrape_incoming.add_argument("--storage-state", default="storage_state.json")
    scrape_incoming.add_argument("--headless", action="store_true")
    scrape_incoming.add_argument(
        "--expect-referrals",
        action="store_true",
        help="Alert if zero referrals are processed (use when the queue is known non-empty).",
    )
    _add_common_args(scrape_incoming)
    scrape_incoming.set_defaults(func=_cmd_scrape_incoming)

    scrape_waitlist = subparsers.add_parser(
        "scrape-waitlist", help="Scrape waitlisted clients into ledger-persisted Leads."
    )
    scrape_waitlist.add_argument("--batch-size", type=int, default=200)
    scrape_waitlist.add_argument("--storage-state", default="storage_state.json")
    scrape_waitlist.add_argument("--headless", action="store_true")
    scrape_waitlist.add_argument(
        "--expect-referrals",
        action="store_true",
        help="Alert if zero referrals are processed (use when the queue is known non-empty).",
    )
    _add_common_args(scrape_waitlist)
    scrape_waitlist.set_defaults(func=_cmd_scrape_waitlist)

    ingest_parser = subparsers.add_parser(
        "ingest", help="Ingest fully-scraped ledger rows into Salesforce."
    )
    _add_common_args(ingest_parser)
    ingest_parser.set_defaults(func=_cmd_ingest)

    login_parser = subparsers.add_parser("login")
    login_parser.add_argument("--storage-state", default="storage_state.json")
    login_parser.set_defaults(func=_cmd_login)

    logout_parser = subparsers.add_parser("logout")
    logout_parser.add_argument("--storage-state", default="storage_state.json")
    logout_parser.add_argument("--headless", action="store_true")
    logout_parser.set_defaults(func=_cmd_logout)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
