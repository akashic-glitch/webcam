from pathlib import Path

import pytest

from leader.rtf_address import AddressParseError, parse_address_from_rtf

FIXTURE = Path(__file__).parent / "fixtures" / "sample_rtf.rtf"


def test_parses_client_address_not_support_network_address():
    rtf_text = FIXTURE.read_text(errors="replace")

    address = parse_address_from_rtf(rtf_text)

    assert address.street == "SOUTHERN CROSS VILLAGE, Unit 22, 111 HYATTS Road"
    assert address.city == "PLUMPTON"
    assert address.state == "NSW"
    assert address.postal_code == "2761"
    assert address.country == "Australia"


def test_missing_client_details_heading_raises():
    with pytest.raises(AddressParseError, match="Client Details"):
        parse_address_from_rtf(r"{\rtf1 no such section here}")


def test_missing_address_row_raises():
    rtf_text = r"{\rtf1 Client Details\par Age|98|\par Support Network\par}"
    with pytest.raises(AddressParseError, match="Address"):
        parse_address_from_rtf(rtf_text)


@pytest.mark.parametrize(
    "value,expected_street,expected_city,expected_state,expected_postcode",
    [
        (
            "545 DINJERRA Road, GLENUGIE, NSW, 2460, Australia",
            "545 DINJERRA Road",
            "GLENUGIE",
            "NSW",
            "2460",
        ),
        (
            "SOUTHERN CROSS VILLAGE, Unit 22, 111 HYATTS Road, PLUMPTON, NSW, 2761, Australia",
            "SOUTHERN CROSS VILLAGE, Unit 22, 111 HYATTS Road",
            "PLUMPTON",
            "NSW",
            "2761",
        ),
    ],
)
def test_variable_segment_count_parses_from_the_right(
    value, expected_street, expected_city, expected_state, expected_postcode
):
    rtf_text = (
        r"{\rtf1 Client Details\par Address|" + value + r"|\par Support Network\par}"
    )
    address = parse_address_from_rtf(rtf_text)
    assert address.street == expected_street
    assert address.city == expected_city
    assert address.state == expected_state
    assert address.postal_code == expected_postcode
    assert address.country == "Australia"
