"""Fetch all Steadfast delivery prices for one sender and weight."""

import json
import urllib.parse
import urllib.request

from .districts import DHAKA_CITY, DISTRICTS, lane_of

HOST = "https://steadfast.com.bd/pricing/quote"
TIMEOUT = 5
ATTEMPTS = 2


class SteadfastUnavailable(Exception):
    """Steadfast did not give a complete, valid set of prices."""


def _targets(sender: str) -> list[str]:
    if sender == DHAKA_CITY:
        return [DHAKA_CITY, "Gazipur", "Sylhet"]
    return [sender, DHAKA_CITY, "Khulna" if sender == "Sylhet" else "Sylhet"]


def _ask(sender_id: int, to_id: int, weight_kg: str, expected_lane: str) -> int:
    query = urllib.parse.urlencode(
        {
            "from": sender_id,
            "to": to_id,
            "category": 1,
            "weight": weight_kg,
            "service": 1,
            "delivery": 0,
        }
    )
    request = urllib.request.Request(
        f"{HOST}?{query}",
        headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        data = json.loads(response.read().decode("utf-8"))
    if not isinstance(data, dict):
        raise SteadfastUnavailable("Unexpected Steadfast response")
    charge = data.get("charge")
    if (
        data.get("available") is not True
        or isinstance(charge, bool)
        or not isinstance(charge, int)
        or not 1 <= charge <= 10000
        or data.get("lane") != expected_lane
    ):
        raise SteadfastUnavailable("Unexpected Steadfast prices")
    return charge


def fetch_rates(sender: str, weight_g: int) -> dict[str, int]:
    """Return {lane: charge} for the sender's three lanes, or raise SteadfastUnavailable."""
    if sender not in DISTRICTS:
        raise SteadfastUnavailable("Unknown sender district")
    weight_kg = f"{weight_g / 1000:g}"
    rates: dict[str, int] = {}
    for target in _targets(sender):
        expected = lane_of(sender, target)
        for attempt in range(ATTEMPTS):
            try:
                charge = _ask(DISTRICTS[sender], DISTRICTS[target], weight_kg, expected)
                rates[expected] = charge
                break
            except Exception as exc:
                if attempt == ATTEMPTS - 1:
                    raise SteadfastUnavailable(str(exc) or "Steadfast did not answer") from exc
    return rates
