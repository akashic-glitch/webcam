# Aged Care Referral Automation

## What this is

Automates a manual daily task: log into the My Aged Care Service Provider
Portal, accept new referrals, capture the client data needed for Salesforce,
and hand off a batch of structured records to a separate Salesforce ingester.
One developer (Python), team of non-developers currently doing this by hand.

Two components, one shared schema:
1. **Scraper** — Playwright automation. Accepts referrals, scrapes fields,
   writes `Lead` records to a ledger.
2. **Ingester** — reads the ledger, fills in the fields decided at ingestion
   time, translates picklist labels to real Salesforce values, calls the
   Salesforce API.

## Portal constraints (read before touching auth)

- Auth is behind PRODA/myID-style federated identity — mobile-app-based
  MFA on every fresh login. **We do not currently have access to the
  federated SSO/trusted-device flow.** Every login today requires a human
  to clear the mobile app step; there is no "remember this device" option
  available to us yet.
- The available login portal's **session times out from inactivity**, not
  on a hard absolute lifetime. This matters:
  - A long continuous automation run (e.g. working through the backlog)
    should comfortably survive on one login + one MFA clear, since it's
    generating activity the whole time. Confirm the actual inactivity
    window empirically before assuming a specific run length is safe.
  - This does **not** help daily unattended runs — each new day is a new
    login, which means a fresh MFA prompt regardless of session timeout
    behaviour. Realistic target for now: semi-attended daily runs (human
    taps approve once, batch does everything else). Design the auth step
    as its own swappable module so this becomes fully unattended later if
    federated/trusted-device access is ever granted — the scraping loop
    itself must not change when that happens.
- Buttons and cross-page navigation use signed, session-bound
  `securemtoken` query params. **Never extract/hardcode/replay these.**
  They're generated per session and likely rotate or expire. Automate by
  finding and clicking the real element in the live DOM (prefer stable
  text/role-based locators over the volatile ID suffixes, e.g. locate
  "Accept referral" by visible text, not `#acceptReferral_2-25ALBGFT`).
  `playwright codegen` against the live portal (logged in manually) is the
  fastest way to find working selectors.
- Government portal — check the Terms of Use/acceptable-use policy for
  language on automated tools before deploying, even though every action
  taken is one a human is already authorised to do manually.

## Chosen stack

**Python + Playwright**:
- `storageState()` to persist the authenticated session across runs, after
  a human clears login + MFA once.
- Locator auto-waiting for the portal's modals/dynamic content.

## Two flows

### Incoming referrals into waitlist loop
1. Start under 'Incoming referrals' tab.
2. Choose the first person on the list.
3. Click "ACCEPT TO WAITLIST".
4. Modal appears - click "ACCEPT".

### Waitlist to ingestion loop

Build a `Lead` record (see `lead_schema.py`) with every HTML/RTF field
populated and the INGEST-only fields left `None`.

1. Start under 'Incoming referrals' tab.
2. Click on the 'Waitlist' tab.
3. Expand the first client.
4. Click "VIEW CLIENT REPORT". Wait at loading modal, download rtf file, parse
   the address field (the only field not available in the HTML profile) and
   discard the rtf. `striprtf` might be used here.
5. Click "VIEW REFERRAL SUMMARY AND CLIENT RECORD".
6. Click "Client summary" tab.
7. Scrape applicable fields. (see `lead_fields_annotated.csv` for the full
   field list and exactly where each one lives on the page — several have
   specific location notes, e.g. "pink row on Client Summary tab", "column 2 of
   the purple row", "Approvals tab → Home support Ongoing")
8. Perform further navigation and scraping.
9. Append to the ledger, keyed by referral ID, with status per field-group
   (not just one pass/fail per referral) so partial failures are visible
   and actionable.

## Resilience requirements (backlog is a few thousand referrals)

- **Resumable, idempotent ledger.** Before processing a referral, check
  the ledger; skip anything already done. Never assume one unbroken run.
- **Per-referral try/catch.** One weird modal or missing field must not
  kill the batch — log it, mark that referral failed (with which field
  failed), move on. Summarize failures at the end of a run for manual
  follow-up.
- **Detect session death explicitly** (redirect-to-login mid-run) rather
  than letting the script blindly click non-existent elements. Halt
  cleanly, alert, resume from the ledger's last pending point once
  re-authenticated.
- **Chunk the backlog** (a few hundred at a time across multiple
  sessions/days) rather than one continuous multi-hour run — reduces blast
  radius of any single failure and avoids a suspicious-looking burst of
  thousands of actions on one account in a short window.
- **Alert on silence.** A run that processes zero referrals when referrals
  were expected should page someone, not fail quietly — unlike a human
  doing this task, nobody notices a broken unattended run on their own.

## Schema

`lead_schema.py` (already written) defines the shared `Lead` model:
- Pydantic v2, aliased to real Salesforce API field names.
- `Address` is a nested model (Street/City/State/PostalCode/Country) —
  Salesforce has no single writable "Address" field, so the RTF parser
  must produce discrete components, not one string.
- Multi-select picklists are `list[str]` in Python; `to_salesforce_dict()`
  joins them with `;` for the API.
- **Picklist fields hold raw scraped labels, not validated Salesforce
  values.** A label→API-value translation table needs to be built once
  the real picklist configs are available — until then, treat every
  picklist value here as unverified.
- `to_salesforce_dict(include_unset_ingest_fields=True)` is a useful sanity
  check right before a real API call — surfaces anything the ingester
  forgot to fill in.

See `lead_fields_annotated.csv` for the full field-by-field provenance
(HTML / RTF / set-on-ingestion) and page-location notes.

## TODOs

- [X] Get a redacted sample of the RTF's address section → write the real parser.
- [ ] Confirm the portal's actual inactivity-timeout duration empirically.
- [ ] Decide execution environment: headed on a dedicated machine/VM, or
      headed via a virtual display (Xvfb) on a server — this portal may
      behave differently under headless Chromium given its security level.
- [ ] Build the picklist label → Salesforce value mapping once real
      picklist configs are available.
- [ ] Confirm with whoever manages the portal relationship whether a
      multi-thousand-action backlog catch-up needs a heads-up.
