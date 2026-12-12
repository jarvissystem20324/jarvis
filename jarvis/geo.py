"""The user's continent, from this PC's time zone setting (15.0).

Used only for accounts that agreed to share usage, and only at continent level:
no IP address is looked up and nothing leaves the PC to find it. Windows 10
(1903+) and 11 name the time zone the worldwide way — "Europe/Istanbul" —
through their built-in ICU library; the first part is the continent.
"""

from __future__ import annotations

import sys

CONTINENTS = ("Europe", "Asia", "Africa", "North America", "South America", "Oceania", "Antarctica", "Unknown")

# "America/..." covers both Americas; these are the South American ones.
_SOUTH = {
    "Argentina", "Buenos_Aires", "Sao_Paulo", "Bogota", "Lima", "Santiago", "Caracas", "La_Paz", "Montevideo",
    "Asuncion", "Guayaquil", "Cuiaba", "Manaus", "Belem", "Fortaleza", "Recife", "Bahia", "Maceio", "Araguaina",
    "Campo_Grande", "Porto_Velho", "Boa_Vista", "Rio_Branco", "Eirunepe", "Santarem", "Noronha", "Cayenne",
    "Paramaribo", "Guyana", "Punta_Arenas", "Coyhaique",
}
_EUROPE_ISLANDS = {"Canary", "Madeira", "Faroe", "Reykjavik"}


def continent_of(zone: str) -> str:
    """'Europe/Istanbul' → 'Europe'; anything unclear → 'Unknown'."""
    zone = (zone or "").strip()
    head, _, rest = zone.partition("/")
    city = rest.split("/")[-1]
    if head == "Europe":
        return "Europe"
    if head == "Asia":
        return "Asia"
    if head == "Africa":
        return "Africa"
    if head == "America":
        return "South America" if city in _SOUTH or rest.startswith("Argentina") else "North America"
    if head in {"Australia", "Pacific"}:
        return "Oceania"
    if head == "Antarctica":
        return "Antarctica"
    if head == "Atlantic":
        return "Europe" if city in _EUROPE_ISLANDS else "Unknown"
    if head == "Indian":
        return "Africa" if city in {"Mauritius", "Reunion", "Mayotte", "Comoro", "Antananarivo", "Mahe"} else "Asia"
    return "Unknown"


def time_zone() -> str:
    """This PC's time zone, like 'Europe/Istanbul', or '' if it can't be read."""
    if sys.platform == "win32":
        try:
            import ctypes

            icu = ctypes.WinDLL("icu.dll")
            buffer = ctypes.create_unicode_buffer(128)
            status = ctypes.c_int(0)
            icu.ucal_getDefaultTimeZone(buffer, 128, ctypes.byref(status))
            if status.value <= 0 and "/" in buffer.value:
                return buffer.value
        except Exception:
            pass
        return ""
    try:
        import os

        link = os.path.realpath("/etc/localtime")
        return link.split("zoneinfo/", 1)[1] if "zoneinfo/" in link else ""
    except Exception:
        return ""


def continent() -> str:
    return continent_of(time_zone())
