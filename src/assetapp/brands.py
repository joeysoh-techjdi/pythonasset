"""The brands the asset form suggests and completes for Brand.

They are only suggestions: any other brand can still be typed and saved.
Moved from the source app's ``public/brands.js``. A constant rather than a
table: the list rarely changes. Keep it in alphabetical order ignoring case,
with no brand listed twice (tests/test_web.py checks both).
"""

from __future__ import annotations

from collections.abc import Mapping

BRANDS: tuple[str, ...] = (
    "Acer",
    "AOC",
    "APC",
    "Apple",
    "Aruba",
    "ASUS",
    "Avaya",
    "AVerMedia",
    "Axis",
    "Belkin",
    "BenQ",
    "Bose",
    "Brother",
    "CalDigit",
    "Canon",
    "Casio",
    "Cisco",
    "Corsair",
    "Crestron",
    "Crucial",
    "CyberPower",
    "D-Link",
    "Dahua",
    "Datalogic",
    "Dell",
    "Dymo",
    "Dynabook",
    "Eaton",
    "Eizo",
    "Elgato",
    "EPOS",
    "Epson",
    "Ergotron",
    "Fellowes",
    "Fortinet",
    "Fuji Xerox",
    "Fujifilm",
    "Fujitsu",
    "Getac",
    "Gigabyte",
    "Google",
    "Grandstream",
    "Hikvision",
    "Honeywell",
    "Honor",
    "HP",
    "HPE",
    "Huawei",
    "HyperX",
    "IBM",
    "iiyama",
    "Intel",
    "Jabra",
    "Juniper",
    "Kensington",
    "Kingston",
    "Kodak",
    "Konica Minolta",
    "Kyocera",
    "LaCie",
    "Lenovo",
    "Lexmark",
    "LG",
    "Logitech",
    "Microsoft",
    "MikroTik",
    "Mitel",
    "Motorola",
    "MSI",
    "NEC",
    "NetApp",
    "Netgear",
    "Nokia",
    "OKI",
    "OnePlus",
    "OPPO",
    "Optoma",
    "Palo Alto Networks",
    "Panasonic",
    "Philips",
    "Plantronics",
    "Plugable",
    "Poly",
    "Polycom",
    "QNAP",
    "Raspberry Pi",
    "Razer",
    "Ricoh",
    "Ruckus",
    "Samsung",
    "SanDisk",
    "Seagate",
    "Sennheiser",
    "Sharp",
    "Snom",
    "SonicWall",
    "Sony",
    "Sophos",
    "StarTech.com",
    "SteelSeries",
    "Supermicro",
    "Synology",
    "Targus",
    "Toshiba",
    "TP-Link",
    "Transcend",
    "Ubiquiti",
    "Vertiv",
    "ViewSonic",
    "vivo",
    "Wacom",
    "WatchGuard",
    "Western Digital",
    "Xerox",
    "Xiaomi",
    "Yealink",
    "Zebra",
)


def ranked_brands(usage: Mapping[str, int]) -> list[str]:
    """BRANDS and every brand in use, best match first.

    ``usage`` counts the active assets of each brand. The brand form's
    ``<datalist>`` lists the result in this order, and its script completes
    a typed prefix with the first brand that starts with it. So the brands
    most used come first, then A to Z ignoring case. A brand in BRANDS keeps
    its spelling there ("Dell", even if saved as "dell"); any other keeps the
    spelling it was saved with.
    """
    names = {brand.casefold(): brand for brand in BRANDS}
    counts: dict[str, int] = {}
    for brand, count in usage.items():
        key = brand.casefold()
        names.setdefault(key, brand)
        counts[key] = counts.get(key, 0) + count
    return sorted(names.values(), key=lambda b: (-counts.get(b.casefold(), 0), b.casefold()))
