"""Steadfast delivery districts and their price groups (lanes)."""

DISTRICTS = {
    "Bagerhat": 66,
    "Bandarban": 61,
    "Barguna": 57,
    "Barishal": 7,
    "Bhola": 38,
    "Bogra": 16,
    "Brahmanbaria": 19,
    "Chandpur": 20,
    "Chapainawabganj": 58,
    "Chittagong": 2,
    "Chuadanga": 30,
    "Cox's Bazar": 42,
    "Cumilla": 9,
    "Dhaka City": 1,
    "Dhaka Sub-Urban": 18,
    "Dinajpur": 15,
    "Faridpur": 28,
    "Feni": 21,
    "Gaibandha": 23,
    "Gazipur": 14,
    "Gopalganj": 44,
    "Habiganj": 34,
    "Jamalpur": 26,
    "Jashore": 36,
    "Jhalokati": 59,
    "Jhenaidah": 43,
    "Joypurhat": 64,
    "Khagrachori": 52,
    "Khulna": 6,
    "Kishoreganj": 12,
    "Kurigram": 56,
    "Kustia": 27,
    "Lalmonirhat": 37,
    "Laxmipur": 29,
    "Madaripur": 62,
    "Magura": 31,
    "Manikganj": 32,
    "Meherpur": 51,
    "Moulvibazar": 40,
    "Munshiganj": 35,
    "Mymensingh": 11,
    "Naogaon": 55,
    "Narail": 48,
    "Narayanganj": 13,
    "Narshindi": 10,
    "Natore": 22,
    "Netrokona": 50,
    "Nilphamari": 24,
    "Noakhali": 8,
    "Pabna": 41,
    "Panchgarh": 54,
    "Patuakhali": 45,
    "Pirojpur": 49,
    "Rajbari": 39,
    "Rajshahi": 5,
    "Rangamati": 47,
    "Rangpur": 4,
    "Shariatpur": 63,
    "Shatkhira": 53,
    "Sherpur": 60,
    "Sirajganj": 33,
    "Sunamganj": 65,
    "Sylhet": 3,
    "Tangail": 17,
    "Thakurgaon": 46,
}

DHAKA_CITY = "Dhaka City"
DHAKA_SUBURBS = ("Dhaka Sub-Urban", "Gazipur", "Narayanganj")

DHAKA_LANES = ["inside_dhaka", "dhaka_to_sub", "dhaka_to_outside"]
OTHER_LANES = ["same_district", "to_dhaka", "between_districts"]


def lanes_for(sender: str) -> list[str]:
    """The three price groups for a sender, in display order."""
    if sender == DHAKA_CITY:
        return list(DHAKA_LANES)
    if sender in DISTRICTS:
        return list(OTHER_LANES)
    return []


def lane_of(sender: str, district: str) -> str | None:
    """Which price group a district falls in for this sender, or None if unknown."""
    if sender not in DISTRICTS or district not in DISTRICTS:
        return None
    if sender == DHAKA_CITY:
        if district == DHAKA_CITY:
            return "inside_dhaka"
        if district in DHAKA_SUBURBS:
            return "dhaka_to_sub"
        return "dhaka_to_outside"
    if district == sender:
        return "same_district"
    if district == DHAKA_CITY:
        return "to_dhaka"
    return "between_districts"


def districts_in_lane(sender: str, lane: str) -> list[str]:
    """District names in this sender's lane, in DISTRICTS order."""
    return [name for name in DISTRICTS if lane_of(sender, name) == lane]
