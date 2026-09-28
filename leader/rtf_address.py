"""
Parse the client's postal address out of the downloaded client-summary RTF.

Address is the one Lead field not available on the HTML profile pages (see
lead_fields_annotated.csv). striprtf turns the RTF's table rows into
`Label|Value|` pairs separated by `|`, one row per line — see
tests/test_rtf_address.py for a captured sample of that output.

The document contains more than one "Address" label: the client's own
address appears once under the "Client Details" heading, and a support
contact's address appears again later under "Support Network". We scope the
search to the Client Details section so the wrong one is never picked up.

Address values are comma-separated with a variable number of leading
segments (facility name / unit / street) but a fixed 3-segment tail of
State, Postcode, Country, with Suburb (City) immediately before that tail.
We parse from the right for this reason, e.g.:

    "SOUTHERN CROSS VILLAGE, Unit 22, 111 HYATTS Road, PLUMPTON, NSW, 2761, Australia"
    -> street="SOUTHERN CROSS VILLAGE, Unit 22, 111 HYATTS Road", city="PLUMPTON",
       state="NSW", postal_code="2761", country="Australia"

    "545 DINJERRA Road, GLENUGIE, NSW, 2460, Australia"
    -> street="545 DINJERRA Road", city="GLENUGIE",
       state="NSW", postal_code="2460", country="Australia"
"""

from __future__ import annotations

import re

from striprtf.striprtf import rtf_to_text

from leader.lead_schema import Address

CLIENT_DETAILS_HEADING = "Client Details"
NEXT_SECTION_HEADING = "Support Network"

# ROW SAMPLE:
# Phone – Home|+610277777777|Phone – Mobile|+610477777777|\nEmail|\nnot applicable

_ADDRESS_ROW_RE = re.compile(r"Address\|([^|]+)\|")
_PHONE_EMAIL_ROW_RE = re.compile(r"\nPhone[^|]+\|([^|]+)\|[^|]+\|([^|]+)\|[^|]+\|([^|]+)")
_EMAIL_RE = r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$"

class AddressParseError(Exception):
    """Raised when the client's address can't be located or parsed out of the RTF."""


def _extract_client_details_section(text: str) -> str:
    start = text.find(CLIENT_DETAILS_HEADING)
    if start == -1:
        raise AddressParseError(f"'{CLIENT_DETAILS_HEADING}' heading not found in RTF text")
    end = text.find(NEXT_SECTION_HEADING, start)
    return text[start:end] if end != -1 else text[start:]


def _split_address_value(value: str) -> Address:
    segments = [s.strip() for s in value.split(",")]
    segments = [s for s in segments if s]

    if len(segments) < 5:
        # raise AddressParseError(
        #     f"expected at least 5 comma-separated segments (street, suburb, state, "
        #     f"postcode, country), got {segments!r}"
        # )
        return Address(street=None, city=None, state=None, postal_code=None)
    country = segments[-1]
    postal_code = segments[-2]
    state = segments[-3]
    city = segments[-4]
    street_segments = segments[:-4]
    if not street_segments:
        raise AddressParseError(f"no street segment left after parsing {segments!r}")
    return Address(
        street=", ".join(street_segments),
        city=city,
        state=state,
        postal_code=postal_code,
        country=country,
    )


def parse_client_from_rtf(rtf_text: str) -> tuple[str, Address, str, str, str]:
    """Given the full text of a client-summary .rtf file, return the client's Address,
       home phone, mobile phone and email"""
    plain_text = rtf_to_text(rtf_text)
    section = _extract_client_details_section(plain_text)

    match = _ADDRESS_ROW_RE.search(section)
    if match is None:
        raise AddressParseError(
            f"no 'Address' row found in the '{CLIENT_DETAILS_HEADING}' section"
        )

    address = _split_address_value(match.group(1))

    match = _PHONE_EMAIL_ROW_RE.search(section)
    if match is None:
        raise AddressParseError(
            f"no 'Phone' row found in the '{CLIENT_DETAILS_HEADING}' section"
        )

    phone, mobile, email = "", "", ""

    if re.match(r"\+?\d+", match.group(1)):
        phone = match.group(1)
    if re.match(r"\+?\d+", match.group(2)):
        mobile = match.group(2)
    if re.search(_EMAIL_RE, match.group(3)):
        email = match.group(3).strip("\n")

    return section, address, phone, mobile, email
