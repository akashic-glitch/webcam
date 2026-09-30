"""
Reads fully-scraped ledger rows, fills the INGEST-only fields, translates
picklists, and calls the Salesforce API to create each Lead.
"""

from __future__ import annotations

import logging
import re
import csv
from datetime import date, datetime, timezone

from pydantic import ValidationError

from leader.ingester.picklists import translate_picklists
from leader.ingester.salesforce_client import SalesforceClient
from leader.ingester.region_map import RegionMap
from leader.ledger import Ledger
from leader.lead_schema import Address, Lead

logger = logging.getLogger("leader.ingester.ingest")

import pprint

INGEST_FIELD_GROUP = "ingested"
IS_KNOWN_GROUP = "already_known"
COMMITTED_FIELD_GROUP = "already_committed"
UPDATED_FIELD_GROUP = "updated"
UNKNOWN_POSTCODE_GROUP = "unknown_postcode"
CONVERTED_GROUP = "converted"

REQUIRED_GROUPS = {
    "address",
    "contact",
    "client_summary",
    "client_details",
    "approvals",
    "plans"
}
EXCLUDED_GROUPS = {
    IS_KNOWN_GROUP,
    COMMITTED_FIELD_GROUP,
    UNKNOWN_POSTCODE_GROUP,
    CONVERTED_GROUP
}

def run(
    ledger: Ledger,
    client: SalesforceClient,
    batch_size: int,
    id_csv: str,
    ingested_only: bool = False) -> int:
    """Ingest every referral_id that's fully scraped and not yet ingested.
    Idempotent: a referral_id already marked "ingested" in the ledger is
    skipped, so a resumed run never double-creates a Salesforce Lead.
    Returns the number of Leads successfully created this run.
    """

    if ingested_only:
        REQUIRED_GROUPS.add(INGEST_FIELD_GROUP)
    else:
        EXCLUDED_GROUPS.add(INGEST_FIELD_GROUP)

    if id_csv:
        with open(id_csv, newline='', encoding='utf-8') as f:
            reader = csv.reader(f)
            next(reader)
            pending = [line[0] for line in reader]
    else:
        referral_ids = ledger.all_referral_ids()
        pending = ledger.get_pending(
            referral_ids,
            excluded_groups=EXCLUDED_GROUPS,
            required_groups=REQUIRED_GROUPS)

    mapper = RegionMap()
    created, updated = 0, 0

    for referral_id in pending:

        if batch_size > -1 and created == batch_size:
            return created

        try:
            # check if the lead already exists in SF
            if not ingested_only and client.check_already_known(referral_id):
                logger.info(f"{referral_id} already in SF; not uploading")
                ledger.upsert_field_group(referral_id, IS_KNOWN_GROUP, True, None)
                continue

            lead_data = ledger.get_lead_data(referral_id)
            if not lead_data:
               continue

            lead = _build_lead(referral_id, lead_data)
            lead = _fill_ingest_fields(lead, mapper)

            # check that the postal code is accepted (None is accepted)
            if lead.address.postal_code and not lead.region:
                logger.warning(f"{referral_id} has unknown postcode {lead.address.postal_code}, skipping")
                ledger.upsert_field_group(referral_id, UNKNOWN_POSTCODE_GROUP, True)
                continue
            elif lead.region == "Other":
                logger.warning(f"{referral_id} with postcode {lead.address.postal_code} is outside service areas")

            # check if the lead is already with a provider
            if lead.sah_status and re.match(r"Committed", lead.sah_status):
                logger.info(f"{referral_id} already committed; not uploading")
                ledger.upsert_field_group(referral_id, COMMITTED_FIELD_GROUP, "done")
                continue

            if ingested_only:
                salesforce_id = dict(lead_data).get("salesforce_id")
                if not client.update_lead(salesforce_id, lead.to_salesforce_dict()):
                    continue
                now = datetime.now(timezone.utc).isoformat()
                ledger.upsert_field_group(
                    referral_id, UPDATED_FIELD_GROUP, "done", {"last_update": now}
                )
                logger.info(f"lead {salesforce_id} updated for {referral_id}")
                updated += 1
            else:
                salesforce_id = client.create_lead(lead.to_salesforce_dict())
                ledger.upsert_field_group(
                    referral_id, INGEST_FIELD_GROUP, "done", {"salesforce_id": salesforce_id}
                )
                logger.info(f"New lead {salesforce_id} created for {referral_id}")
                created += 1
        except ValidationError as exc:
            logger.error("Referral %s failed Lead validation: %s", referral_id, exc)
            ledger.upsert_field_group(referral_id, INGEST_FIELD_GROUP, f"failed: {exc}")
        except Exception as exc:
            logger.exception("Referral %s failed to ingest", referral_id)
            ledger.upsert_field_group(referral_id, INGEST_FIELD_GROUP, f"failed: {exc}")

    return created, updated


def _build_lead(referral_id: str, raw: dict) -> Lead:
    """Reassemble a Lead from the flat dict the ledger accumulated across field
    groups - Address is stored flat (Street/City/State/PostalCode/Country,
    from Address.to_salesforce_dict()) since the ledger only knows about flat
    Salesforce-shaped data, so it has to be nested back before Lead(**raw)
    will accept it.
    """
    raw = dict(raw)
    yanked = dict({"id_number": referral_id})

    address = Address(
        street=raw.pop("Street", None),
        city=raw.pop("City", None),
        state=raw.pop("State", None),
        postal_code=raw.pop("PostalCode", None),
        country=raw.pop("Country", "Australia"),
    )
    address.format()

    [name, gender_age, *_] = raw["header_dump"][0].split('\n')
    [gender, _, birthday_str, *_] = gender_age.split(",")

    yanked["gender"] = gender.strip()
    yanked["birthdate"] = datetime.strptime(birthday_str.strip(), "%d %B %Y")
    yanked["mac_summary"] = _format_summary(raw["summary"])

    [
        yanked["phone"],
        yanked["contact_description"]
    ] = _get_primary_contact(raw["header_dump"])
    [
        phone_attachment,
        yanked["mobile"],
        yanked["email"],
    ] = _get_contact(raw["contact"])
    [
        yanked["alt_contact_description"],
        yanked["alt_phone"],
    ] = _get_alt_contact(raw["header_dump"][0])
    [
        yanked["suffix"],
        yanked["first_name"],
        yanked["middle_name"],
        yanked["last_name"],
        yanked["preferred_name"],
    ] = _split_name(name)
    [
        yanked["primary_language"],
        yanked["interpreter_details"],
    ] = _get_comm_details(raw["communication_dump"][0])
    [
        yanked["acat_assessment"],
        yanked["acat_assessment_date"],
    ] = _get_acat(raw["assessments_dump"][0])
    [
        yanked["chsp_services"],
        yanked["service_type_requirement"],
    ] = _get_chsp_services(raw["chsp_dump"])

    yanked["level_approved"] = _get_level(raw["sah_dump"])
    yanked["sah_notes"] = _get_sah_notes(raw["sah_dump"])
    yanked["external_sign_up_date"] = _get_external_date(raw["sah_dump"])
    yanked["take_up_date"] = _get_take_up_date(raw["home_support_dump"])

    # Override some values
    yanked["suffix"] = None # not used
    yanked["middle_name"] = None # not used
    if "first_name" in raw.keys():
        yanked["first_name"] = raw["first_name"]
    if not yanked["phone"]:
        if "preferred_phone" in raw.keys():
            yanked["phone"] = raw["preferred_phone"]
        else:
            yanked["phone"] = yanked["mobile"] or phone_attachment

    return Lead(address=address, **yanked)

def _format_summary(dump: list[str]) -> str:
    if not dump: return ""
    text = dump[0].replace("\xa0", "")
    return re.sub(r"\n{3,}\s*", "\n\n", text)

def _get_contact(contact: dict) -> list[str]:
    phone = contact["phone"].replace("+610", "0")
    mobile = contact["mobile"].replace("+610", "0")
    email = contact["email"]
    return [phone or mobile, mobile, email]

def _get_alt_contact(dump: str) -> tuple[str, str]:
    match = re.search(r"\nCarer: (.+) - (\+?[\d\s]+)\n", dump)
    return (match.group(1), match.group(2)) if match else ("", "")

def _get_primary_contact(dump: list[str]) -> tuple[str | None, str | None]:
    if not dump:
        return None, None
    match = re.search(r"Primary contact:.*\t(.*)\n", dump[0])
    if not match:
        return None, None
    contact = match.group(1)
    match = re.search(r"([\w\s'-]+) \((.+)\) - ([\d ]+)", contact)
    if not match:
        return None, "self"
    name, relation, phone = match.group(1), match.group(2), match.group(3)
    if relation.lower() == "self":
        return phone, "self"
    if re.search(r"child", relation, re.IGNORECASE):
        relation = "child"
    elif re.search(r"spouse|partner", relation, re.IGNORECASE):
        relation = "partner"
    else:
        relation = "rep"
    name = " ".join([s.capitalize() for s in name.split(" ")])
    return phone, f"{name} ({relation})"

def _get_contact_description(dump: list[str]) -> str:
    if not dump: return ""
    info = dump[0].split("\n\n")
    if len(info) == 2:
        return "self"
    if len(info) != 4:
        logger.error(f"_get_contact_description - unexpected input {dump[0]}")
        return ""
    relation = info[2]
    name = " ".join([s.capitalize() for s in info[1].split(" ")])
    if re.search(r"child", relation, re.IGNORECASE):
        relation = "child"
    elif re.search(r"spouse|partner", relation, re.IGNORECASE):
        relation = "partner"
    else:
        relation = "rep"
    return f"{name} ({relation})"

def _split_name(original: str) -> list[str]:
    """ Returns [suffix, first, middle, last, preferred] """
    name = original

    # Isolate the final preferred name in brackets if present
    preferred = ""
    match = re.match(r"(.*)\s(\([\w\s]+\))$", name)
    if match:
        name = match.group(1).strip()
        preferred = match.group(2)[1:-1]

    # Join final capitalised words into the last name and leave
    # only the first letters capitalised.
    match = re.search(r"([A-Z]{2,}) ([A-Z]{2,})$", name)
    sep = name.split(' ')
    sep[-1] = "-".join([s.capitalize() for s in sep[-1].split("-")])
    if match and len(sep) > 2:
        sep[-2] = sep[-2].capitalize()
        sep[-2] = " ".join(sep[-2:])
        sep = sep[:-1]

    if len(sep) == 2:
        # If there are only two words then assume they are first and last names
        return [None, sep[0], None, sep[1], sep[0]]

    if len(sep) > 4:
        # If more than 4, join words [2,...,n-1] into one middle name
        sep = [sep[0], sep[1], " ".join(sep[2:-1]), sep[-1]]

    # The name string should now have either 3 or 4 words:
    # SUFFIX FIRST (MIDDLE) LAST PREFERRED
    if len(sep) not in [3, 4]:
        logger.error(f"_split_name - unexpected input {original}")
        return [None, None, None, None, None]

    middle = sep[2] if len(sep) == 4 else ""
    return [sep[0], sep[1], middle, sep[-1], preferred or sep[1]]

def _get_comm_details(dump: str) -> list[str]:
    lines = dump.split("\n")[1:]

    # Primary language is the final word of the first remaining line
    primary_lang = lines[0].split(" ")[-1]

    if len(lines) < 2:
        return [primary_lang, ""]

    details = ". ".join(lines[1:])
    details = re.sub(r" to communicate", '', details)
    details = re.sub(r"Translating and Interpreting Service ", '', details)

    return [primary_lang, details]

def _get_acat(dump: str) -> tuple[bool, date | None]:
    match = re.search(r"Comprehensive Assessment\D+(\d\d?\D+\d\d\d\d)", dump)
    if not match:
        return False, None
    return True, datetime.strptime(match.group(1), "%d %B %Y")

def _get_level(dump: list[str]) -> str:
    if not dump: return ""

    r1 = r"Transitioned HCP Level \d"
    r2 = r"SAH \w+ \d"
    r3 = r" AT "
    r4 = r" HM "
    match = re.search(f"({r1})|({r2})|({r3})|({r4})", dump[0], re.IGNORECASE)

    if not match: return ""

    if match.group(1):
        return match.group(1)
    elif match.group(2):
        return f"SAH Level {match.group(2)[-1]}"
    elif match.group(3) and match.group(4):
        return "AT-HM Only"
    elif match.group(3):
        return "AT Only"
    elif match.group(4):
        return "HM Only"
    else:
        return ""

def _get_sah_notes(dump: list[str]) -> str:
    return dump[0].replace("\n\n", "\n") if dump else ""

def _get_external_date(dump: list[str]) -> date | None:
    if not dump: return None

    pattern = re.compile(r"Home support Ongoing|Started on")
    lines = dump[0].replace("\n\n", "\n").split("\n")
    lines = [l for l in lines if pattern.match(l)]

    if len(lines) < 2: return None

    started = re.match(r"Started on (\d+ \w+ \d+)", lines[1])

    if started and started.group(1):
        return datetime.strptime(started.group(1), "%d %B %Y")
    return None

def _get_take_up_date(dump: list[str]) -> date | None:
    if not dump: return None

    lines = [line.strip() for line in dump[0].split("\n")]
    lines = [line for line in lines if line]
    index = lines.index("Take up deadline") if "Take up deadline" in lines else -1

    if index < 0 or not lines[index + 1]: return None
    return datetime.strptime(lines[index + 1], "%d %B %Y")

def _get_chsp_services(dump: list[str]) -> tuple[str, str]:
    if not dump: return [None, None]
    services = dump[0].split('Recommendations and approvals\n\n')
    pairs = [s.split('Service delivery status') for s in services if s]
    rows = dict()
    for p in pairs:
        rows[p[0].strip('\n').replace('\n\n', ' - ')] = p[1].strip('\n')
    services, requirements = "", set()
    for k in rows.keys():
        services += f"‣ {k}:\n{rows[k]}\n\n"
        # Is VC mentioned in this row?
        match = re.search(r"vitality club|multiple referrals", rows[k], re.IGNORECASE)
        if match:
            for r in _translate_requirements(k):
                requirements.add(r)
    return services, ";".join(requirements)

def _translate_requirements(reqs: str) -> set[str]:
    reqset = set(map(_requirements_map, reqs.split(",")))
    reqset.discard("")
    return reqset

def _get_sah_status(lead: Lead) -> str:
    """Valid outputs:
            Awaiting Package Assignment
            Interim Committed
            Assigned
            Committed With VC
            Committed With Another Provider
            Opted Out
            Not Assessed for HCP
            No ACAT Assessment
    """
    if lead.acat_assessment and not lead.sah_notes:
        return "Not Assessed for HCP"
    elif not lead.sah_notes:
        return "No ACAT Assessment"

    pending = 0

    # Track packages and providers: add and subtract as their services
    # are started and ended(providers) or added and withdrawn (packages)
    packages, providers = {}, {}

    lines = lead.sah_notes.split("\n")[1:]

    for l in lines:
        if re.search(r" pending$", l):
            pending += 1
            continue

        match = re.match(r"^(.*) Funding assigned", l)
        if match:
            packages.setdefault(match.group(1), 0)
            packages[match.group(1)] += 1
            continue

        match = re.match(r"^(.*) Funding withdrawn", l)
        if match:
            packages.setdefault(match.group(1), 0)
            packages[match.group(1)] -= 1

        match = re.search(r"Started on \w+ \w+ \w+ - (\w+)", l)
        if match:
            providers.setdefault(match.group(1), 0)
            providers[match.group(1)] += 1
            continue

        match = re.search(r"Referral accepted on \w+ \w+ \w+ - (\w+)", l)
        if match:
            providers.setdefault(match.group(1), 0)
            providers[match.group(1)] += 1
            continue

        match = re.search(r"Ended on \w+ \w+ \w+ - (\w+)", l)
        if match:
            providers.setdefault(match.group(1), 0)
            providers[match.group(1)] -= 1
            continue

    def maxval(d: dict) -> int:
        return 0 if not d else max(d.values())

    if maxval(providers) > 0:
        # there's a provider whose service hasn't ended
        return "Committed With Another Provider"
    elif not pending and maxval(packages) < 1:
        # nothing pending with no packages or all are withdrawn
        return "Opted Out"
    elif maxval(packages) > 0:
        # package assigned, overpowers anything pending
        return "Assigned"
    elif pending:
        return "Awaiting Package Assignment"
    else:
        return "No ACAT Assessment"

def _fill_ingest_fields(lead: Lead, mapper: RegionMap) -> Lead:

    sah_status = _get_sah_status(lead)
    first_entered = date.today() if sah_status == "Awaiting Package Assignment" else None

    if sah_status == "No ACAT Assessment":
        lead.acat_assessment = False
        lead.acat_assessment_date = None

    # Determine the funding scheme
    funding_scheme = None
    if lead.acat_assessment:
        assessment_date = lead.acat_assessment_date
        if assessment_date <= date(year=2024, month=9, day=12):
            funding_scheme = "Grandfathered"
        elif assessment_date <= date(year=2025, month=11, day=1):
            funding_scheme = "Transitioned"
        else:
            funding_scheme = "Support At Home"


    return lead.model_copy(update = {
        "account_type": "CHSP",
        "expected_time": None,
        "first_entered_as_sah_lead": first_entered,
        "funding_scheme": funding_scheme,
        "lead_status": "Open",
        "mac_id_ndis_id": "MAC ID",
        "referral_source": "My Aged Care",
        "sah_status": sah_status,
        "last_wait_time_update": date.today(),
        "region": mapper.getRegion(lead.address.postal_code)
    })

def _requirements_map(req: str) -> str:
    """ Service_Type_Requirement__c values:
    Exercise Physiology
    Occupational Therapy
    Physiotherapy
    Podiatry
    Nutrition and Dietetics
    Social Support Individual
    Allied Health
    Home Care Package (not used here)
    Case Manager (not used here)
    Home Support Assessment (not used here)
    """
    if re.search(r"exercise physiology", req, re.IGNORECASE):
        return "Exercise Physiology"
    if re.search(r"occupational therapy", req, re.IGNORECASE):
        return "Occupational Therapy"
    if re.search(r"physiotherapy", req, re.IGNORECASE):
        return "Physiotherapy"
    if re.search(r"podiatry", req, re.IGNORECASE):
        return "Podiatry"
    if re.search(r"nutrition", req, re.IGNORECASE):
        return "Nutrition and Dietetics"
    if re.search(r"social support", req, re.IGNORECASE):
        return "Social Support Individual"
    if re.search(r"allied health", req, re.IGNORECASE):
        return "Allied Health"
    return ""
