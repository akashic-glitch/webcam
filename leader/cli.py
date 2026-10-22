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
from leader.scraper import incoming_referrals, waitlist_to_ingestion, reports
from leader.scraper.browser import authenticated_context
from leader.auth.session import assert_logged_in, logout

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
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
        storage_state_path=args.storage_state, headless=True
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
    if not _check_env():
        return 1

    with Ledger(args.ledger_path) as ledger, authenticated_context(
        storage_state_path=args.storage_state,
        headless=args.headless
    ) as page:
        visited = waitlist_to_ingestion.run(
            page,
            ledger,
            id_csv=args.id_csv,
            batch_size=args.batch_size,
            start_page=args.start_page,
            update_ingested=args.update_ingested
        )
        #summary = ledger.summarize_run(waitlist_to_ingestion.FIELD_GROUPS)
        #logger.info("Visited %d waitlisted client(s). Ledger summary: %s", visited, summary)
        check_for_silent_run(
            referrals_seen=visited,
            referrals_expected=args.expect_referrals,
            notifier=LoggingNotifier(),
        )
    return 0


def _cmd_get_reports(args: argparse.Namespace) -> int:
    if not _check_env():
        return 1

    with Ledger(args.ledger_path) as ledger, authenticated_context(
        storage_state_path=args.storage_state,
        headless=args.headless
    ) as page:
        visited = reports.run(
            page,
            ledger,
            id_csv=args.id_csv,
            batch_size=args.batch_size,
            start_page=args.start_page,
        )
    return 0


def _cmd_ingest(args: argparse.Namespace) -> int:
    from leader.ingester import ingest
    from leader.ingester.salesforce_client import SalesforceClient

    if not _check_env():
        return 1

    client = SalesforceClient()

    with Ledger(args.ledger_path) as ledger:
        created, updated = ingest.run(
            ledger,
            client,
            id_csv=args.id_csv,
            batch_size=args.batch_size,
            ingested_only=args.ingested_only or bool(args.id_csv),
        )
        if created:
            logger.info("Ingested %d Lead(s) into Salesforce.", created)
        if updated:
            logger.info("Updated %d Lead(s) in Salesforce.", updated)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="leader")
    subparsers = parser.add_subparsers(dest="command", required=True)

    # SCRAPE INCOMING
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


    # SCRAPE WAITLIST
    scrape_waitlist = subparsers.add_parser(
        "scrape-waitlist", help="Scrape waitlisted clients into ledger-persisted Leads."
    )
    scrape_waitlist.add_argument("--batch-size", type=int, default=200)
    scrape_waitlist.add_argument("--storage-state", default="storage_state.json")
    scrape_waitlist.add_argument("--start-page", type=int, default=1)
    scrape_waitlist.add_argument("--headless", action="store_true")
    scrape_waitlist.add_argument("--update-ingested", action="store_true")
    scrape_waitlist.add_argument("--id-csv", default="")
    scrape_waitlist.add_argument(
        "--expect-referrals",
        action="store_true",
        help="Alert if zero referrals are processed (use when the queue is known non-empty).",
    )
    _add_common_args(scrape_waitlist)
    scrape_waitlist.set_defaults(func=_cmd_scrape_waitlist)


    # GET REPORTS
    get_reports = subparsers.add_parser(
        "get-reports", help="Retrieve contact details from the reports list."
    )
    get_reports.add_argument("--batch-size", type=int, default=200)
    get_reports.add_argument("--storage-state", default="storage_state.json")
    get_reports.add_argument("--start-page", type=int, default=1)
    get_reports.add_argument("--headless", action="store_true")
    get_reports.add_argument("--id-csv", default="")
    _add_common_args(get_reports)
    get_reports.set_defaults(func=_cmd_get_reports)


    # INGEST
    ingest_parser = subparsers.add_parser(
        "ingest", help="Ingest fully-scraped ledger rows into Salesforce."
    )
    ingest_parser.add_argument("--batch-size", type=int, default=-1)
    ingest_parser.add_argument("--ingested-only", action="store_true")
    ingest_parser.add_argument("--id-csv", default="")
    ingest_parser.set_defaults(func=_cmd_ingest)
    _add_common_args(ingest_parser)


    # LOGIN
    login_parser = subparsers.add_parser("login")
    login_parser.add_argument("--storage-state", default="storage_state.json")
    login_parser.set_defaults(func=_cmd_login)


    # LOGOUT
    logout_parser = subparsers.add_parser("logout")
    logout_parser.add_argument("--storage-state", default="storage_state.json")
    logout_parser.set_defaults(func=_cmd_logout)

    return parser

def _check_env() -> bool:
    from dotenv import load_dotenv
    load_dotenv()

    missing = [
        var
        for var in ('SALESFORCE_DOMAIN', 'SALESFORCE_API_KEY', 'SALESFORCE_API_SECRET')
        if not os.getenv(var)
    ]
    if missing:
        logger.error("Missing required environment variable(s): %s", ", ".join(missing))
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
