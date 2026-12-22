"""Can my PC run it? (15.2)

Compares this PC's graphics card, processor, memory and disk with what a game
asks for, and names the one upgrade that helps most.

The requirements are the makers' own: Steam's store data (free, no key), and
OFFICIAL below for the big games that aren't on Steam. No model takes part, so
nothing here can be made up. What JARVIS can't read or doesn't know, it says.

GPU and CPU scores are rounded, relative and only for this comparison: an
RTX 4060 is 100, and so is about a six-core Core i5 of the 11th generation.
They put parts in order; they are not frame rates.
"""

from __future__ import annotations

import html
import re
import sys
from dataclasses import dataclass, field

SEARCH = "https://store.steampowered.com/api/storesearch/"
DETAILS = "https://store.steampowered.com/api/appdetails"

# --- graphics cards -----------------------------------------------------------------------------

NVIDIA = {
    "5090": 290, "4090": 260, "5080": 235, "4080 SUPER": 224, "4080": 220, "5070 TI": 217, "4070 TI SUPER": 197,
    "4070 TI": 188, "5070": 185, "3090 TI": 184, "4070 SUPER": 177, "3090": 172, "3080 TI": 167, "3080": 156,
    "4070": 156, "5060 TI": 145, "3070 TI": 132, "4060 TI": 125, "5060": 124, "3070": 122, "2080 TI": 115,
    "3060 TI": 104, "2080 SUPER": 100, "4060": 100, "5050": 97, "2080": 95, "2070 SUPER": 88, "3060": 86,
    "1080 TI": 85, "2070": 78, "2060 SUPER": 75, "1080": 65, "2060": 65, "3050": 60, "1070 TI": 61, "1070": 55,
    "1660 TI": 55, "1660 SUPER": 54, "980 TI": 52, "1660": 48, "1650 SUPER": 42, "980": 40, "1060": 40,
    "780 TI": 36, "970": 35, "1650": 32, "780": 30, "770": 24, "1050 TI": 23, "680": 22, "960": 22, "670": 20,
    "760": 19, "1630": 18, "1050": 18, "950": 17, "660": 15, "580": 13, "750 TI": 12, "750": 10, "560": 8,
    "650": 8, "1030": 8, "550 TI": 6, "460": 6, "940": 5, "730": 3, "710": 2,
}
RADEON_RX = {
    "7900 XTX": 225, "9070 XT": 217, "7900 XT": 203, "9070": 197, "7900 GRE": 177, "6950 XT": 172, "9070 GRE": 168,
    "7800 XT": 165, "6900 XT": 163, "6800 XT": 156, "7700 XT": 144, "6800": 138, "9060 XT": 135, "6750 XT": 116,
    "6700 XT": 110, "7600 XT": 102, "6700": 98, "7600": 97, "6650 XT": 90, "6600 XT": 87, "5700 XT": 80,
    "6600": 72, "5700": 70, "5600 XT": 63, "VEGA 64": 62, "VEGA 56": 56, "590": 44, "5500 XT": 43, "580": 40,
    "480": 38, "6500 XT": 38, "570": 35, "470": 33, "6400": 28, "560": 16, "460": 14, "550": 8, "540": 7,
}
RADEON_R = {
    "R9 390X": 42, "R9 390": 39, "R9 290X": 38, "R9 290": 35, "R9 380X": 27, "R9 280X": 26, "R9 380": 25,
    "R9 285": 24, "R9 280": 23, "R9 270X": 17, "R9 270": 16, "R7 370": 16, "R7 265": 14, "R7 260X": 12,
    "R7 360": 10, "R7 250X": 8, "R7 250": 6, "R7 240": 3, "R5 230": 1, "R5 220": 1,
    "HD 7970": 24, "HD 7950": 20, "HD 7870": 17, "HD 7850": 14, "HD 6970": 12, "HD 6950": 10, "HD 7790": 11,
    "HD 6870": 9, "HD 7770": 8, "HD 6850": 8, "HD 7750": 6, "HD 6570": 2,
}
ARC = {"A770": 82, "A750": 74, "A580": 66, "A380": 26, "A310": 17, "B580": 100, "B570": 88}
# Graphics built into processors, most exact name first.
BUILT_IN = (
    (r"\b890M\b", 38), (r"\b880M\b", 35), (r"\b780M\b", 30), (r"\b760M\b", 25), (r"\b680M\b", 22),
    (r"\b740M\b", 14), (r"\b660M\b", 14), (r"\bARC\W{1,6}14\d[VT]\b", 36), (r"\bARC\W{1,6}13\d[VTU]\b", 30),
    (r"\bIRIS\W+XE\b", 10), (r"\bVEGA 11\b", 9), (r"\bVEGA (?:8|10)\b", 8), (r"\bVEGA (?:6|7)\b", 7),
    (r"\bVEGA 3\b", 3), (r"\bUHD (?:GRAPHICS )?7[37]0\b", 5), (r"\bUHD\b", 3), (r"\bIRIS\b", 5),
    (r"\bHD (?:GRAPHICS )?[56]\d\d\b", 3), (r"\bHD (?:GRAPHICS )?4[46]00\b", 2), (r"\bHD (?:GRAPHICS )?\d{4}\b", 1.5),
    (r"\bINTEL HD\b", 2),
)
# Windows sometimes names only the family. The slowest common member, and a warning.
VAGUE = (
    (r"\bRADEON (?:\(TM\) )?500 SERIES\b|\bRADEON 5[34]0X?\b", 7), (r"\bRADEON (?:RX )?(?:580|570|480|470) SERIES\b", 33),
    (r"^\W*(?:AMD )?RADEON(?: GRAPHICS)?\W*$", 8), (r"\bINTEL ARC GRAPHICS\b", 30),
)


@dataclass
class Part:
    name: str
    score: float | None = None
    vague: bool = False
    built_in: bool = False


def _plain(text: str) -> str:
    text = re.sub(r"\((?:R|TM|C)\)|[®™©]", " ", html.unescape(text or ""), flags=re.I)
    return re.sub(r"\s+", " ", text.replace("_", " ")).strip().upper()


_NV = re.compile(
    r"(?:\b(?:[RG]TX|GT|GTS)|\bGEFORCE(?: [RG]TX| GTS?)?)\s*-?\s*(\d{3,4})\s*-?\s*(TI SUPER|TI|SUPER)?\b"
    r"(\s*(?:LAPTOP|MOBILE|MAX-Q|WITH MAX-Q)|M\b)?|\b(\d{3,4})\s?(TI)\b")
_RX = re.compile(r"\bRX\s*-?\s*(VEGA \d\d|\d{3,4})\s*-?\s*(XTX|XT|GRE)?(M|S)?\b")
_R = re.compile(r"\b(R[579]|HD)\s*-?\s*(\d{3,4}X?)\b")
_ARC = re.compile(r"\bARC\W{0,6}(?:GRAPHICS )?([AB]\d{3})(M)?\b|\b([AB][3-7][158]0)\b")


def graphics_cards(text: str) -> list[Part]:
    """Every graphics card named in `text` that JARVIS can place."""
    text = _plain(text)
    found: list[Part] = []
    for m in _NV.finditer(text):
        key = f"{m.group(1) or m.group(4)} {m.group(2) or m.group(5) or ''}".strip()
        score = NVIDIA.get(key)
        if score is None:
            continue
        if m.group(3):
            tier = key.split()[0][-2:]
            score *= {"90": 0.6, "80": 0.7, "70": 0.75}.get(tier, 0.88)
        found.append(Part(m.group(0).strip(), score))
    for m in _RX.finditer(text):
        key = f"{m.group(1)} {m.group(2) or ''}".strip()
        score = RADEON_RX.get(key) or RADEON_RX.get(m.group(1)) or RADEON_RX.get(f"{m.group(1)} XT")
        if score:
            found.append(Part(m.group(0).strip(), score * (0.85 if m.group(3) else 1)))
    if not re.search(r"\bINTEL\b[^/|]*\bHD\b", text) or "RADEON" in text:
        for m in _R.finditer(text):
            if (score := RADEON_R.get(f"{m.group(1)} {m.group(2)}")):
                found.append(Part(m.group(0).strip(), score))
    for m in _ARC.finditer(text):
        if (score := ARC.get(m.group(1) or m.group(3))):
            found.append(Part(m.group(0).strip(), score * (0.75 if m.group(2) else 1)))
    for pattern, score in BUILT_IN:
        if (m := re.search(pattern, text)):
            if m.group(0).startswith("HD ") and f"R {m.group(0)}" in {f"R {p.name}" for p in found}:
                continue
            found.append(Part(m.group(0).strip(), score, built_in=True))
            break
    if not found:
        for pattern, score in VAGUE:
            if (m := re.search(pattern, text)):
                found.append(Part(m.group(0).strip(), score, vague=True, built_in=score in (8, 30)))
                break
    return found


# --- processors ---------------------------------------------------------------------------------

_INTEL_GEN = {1: 45, 2: 55, 3: 58, 4: 64, 5: 66, 6: 72, 7: 75, 8: 82, 9: 86, 10: 90, 11: 97, 12: 115, 13: 122, 14: 124}
_CORE = re.compile(r"\bI([3579])\s*[- ]?\s*(\d{3,5})\s*(G\d|[A-Z]{1,2}\b)?")
_ULTRA = re.compile(r"\bULTRA\s*[X]?([579])\s*(?:PROCESSOR )?(\d{3})\s*(HX|H|U|V|KF|K|F)?\s*(PLUS)?")
_RYZEN = re.compile(r"\bRYZEN\s*(?:TM\s*)?([3579])\s*(?:PRO\s*)?(\d{4})\s*(X3D2?|HX|HS|H|U|XT|X|GE|G|F|E)?")
_RYZEN_AI = re.compile(r"\bRYZEN AI (?:MAX\+?|([3579]))")
_OTHER_CPU = (
    (r"\bFX\s*-?\s*9\d{3}\b", 58), (r"\bFX\s*-?\s*8\d{3}\b", 50), (r"\bFX\s*-?\s*6\d{3}\b", 42),
    (r"\bFX\s*-?\s*4\d{3}\b", 36), (r"\bN(?:95|97|100|150|200|305)\b", 40), (r"\bATHLON\b", 35),
    (r"\bPENTIUM\b", 30), (r"\bCELERON\b", 22), (r"\bPHENOM\b", 28), (r"\bCORE\s*2\b", 22),
    (r"\bA(?:4|6|8|10|12)\s*-?\s*\d{4}\w?\b", 28),
)


def _intel_core(m: re.Match) -> float | None:
    tier, number, suffix = m.group(1), m.group(2), m.group(3) or ""
    # i5-750 is the first generation, i5-8250U the 8th, i5-1235U and i5-12400 the 12th.
    gen = 1 if len(number) == 3 else int(number[:2]) if len(number) == 5 or number[0] == "1" else int(number[0])
    base = _INTEL_GEN.get(gen)
    if base is None:
        return None
    if gen <= 7:
        factor = {"3": 0.6, "5": 0.8, "7": 0.92, "9": 1.0}[tier]
    elif gen <= 9:
        factor = {"3": 0.78, "5": 0.95, "7": 1.05, "9": 1.1}[tier]
    else:
        factor = {"3": 0.85, "5": 1.0, "7": 1.1, "9": 1.15}[tier]
    if suffix.startswith("U") or suffix == "Y":
        factor = 0.55 if gen <= 7 else factor * 0.72
    elif suffix.startswith("G"):
        factor *= 0.72
    elif suffix in {"T", "P"}:
        factor *= 0.85
    elif suffix.startswith("H") and suffix != "HX":
        factor *= 0.9
    elif suffix.startswith("K"):
        factor *= 1.04
    return base * factor


def _ryzen(m: re.Match) -> float:
    tier, number, suffix = m.group(1), m.group(2), m.group(3) or ""
    mobile = suffix in {"U", "H", "HS", "HX"}
    base = {"1": 70, "2": 76, "3": 92, "4": 88, "5": 112, "6": 115, "7": 132, "8": 125, "9": 145}.get(number[0], 100)
    if mobile and number[0] == "3":
        base = 76
    if mobile and number[0] in "78":          # 7520U is Zen 2, 7730U Zen 3, 7840HS Zen 4
        base = {"2": 88, "3": 110, "4": 125}.get(number[2], base)
    factor = {"3": 0.8, "5": 0.95, "7": 1.03, "9": 1.05}[tier]
    if tier == "5" and number in {"1400", "1500"}:
        factor = 0.82
    if suffix.startswith("X3D"):
        factor *= 1.25
    elif suffix == "U":
        factor *= 0.75
    elif suffix in {"H", "HS"}:
        factor *= 0.9
    return base * factor


def processors(text: str) -> list[Part]:
    text = _plain(text)
    found = []
    for m in _CORE.finditer(text):
        if (score := _intel_core(m)):
            found.append(Part(m.group(0).strip(), score))
    for m in _ULTRA.finditer(text):
        base = {"5": 112, "7": 120, "9": 125}[m.group(1)] if m.group(3) in {"H", "U", "V"} else \
            {"5": 138, "7": 146, "9": 150}[m.group(1)]
        found.append(Part(m.group(0).strip(), base * (0.88 if m.group(3) == "U" else 1.05 if m.group(4) else 1)))
    for m in _RYZEN.finditer(text):
        found.append(Part(m.group(0).strip(), _ryzen(m)))
    if not found and (m := _RYZEN_AI.search(text)):
        found.append(Part(m.group(0), {"3": 95, "5": 105, "7": 115}.get(m.group(1), 125)))
    if not found:
        for pattern, score in _OTHER_CPU:
            if (m := re.search(pattern, text)):
                found.append(Part(m.group(0), score))
                break
    return found


# --- what a game asks for -----------------------------------------------------------------------

@dataclass
class Needs:
    """One column of a requirements table."""
    gpu: str = ""
    cpu: str = ""
    ram: float = 0
    disk: float = 0
    vram: float = 0

    @staticmethod
    def _easiest(parts: list[Part]) -> float | None:
        # "GTX 1060 or RX 580": either is enough.
        return min((p.score for p in parts if p.score), default=None)

    @property
    def gpu_score(self) -> float | None:
        return self._easiest(graphics_cards(self.gpu))

    @property
    def cpu_score(self) -> float | None:
        return self._easiest(processors(self.cpu))

    def __bool__(self) -> bool:
        return bool(self.gpu or self.cpu or self.ram)


@dataclass
class Game:
    name: str
    minimum: Needs = field(default_factory=Needs)
    recommended: Needs = field(default_factory=Needs)
    source: str = "Steam"
    note: str = ""


# From the makers' own pages, December 2026.
OFFICIAL = (
    (r"valorant", Game("VALORANT", Needs("Intel HD 4000 or Radeon R5 220", "Core i3-540 or Athlon 200GE", 4),
                       Needs("GTX 1050 Ti or Radeon R7 370 or Arc A310", "Core i5-9400F or Ryzen 5 2600X", 4),
                       "Riot Games", "“Recommended” here is Riot's 144 fps level. Windows 11 also needs TPM 2.0 and "
                                     "Secure Boot turned on.")),
    (r"fortnite", Game("Fortnite", Needs("Intel HD 4000 or Radeon Vega 8", "Core i3-3225", 8),
                       Needs("GTX 960 or Radeon R9 280", "Core i5-7300U", 16, vram=2), "Epic Games")),
    (r"(?:league of legends|lol)", Game("League of Legends", Needs("GeForce 460 or Intel HD 4600", "Core i3-530", 2, 16, 1),
                                        Needs("GeForce 560 or Intel UHD 630", "Core i5-8250U or Ryzen 3 1200", 4, 16, 2),
                                        "Riot Games")),
    (r"minecraft(?: java(?: edition)?)?", Game(
        "Minecraft: Java Edition", Needs("", "", 8, vram=2), Needs("", "", 16, vram=6), "Mojang",
        "Mojang asks for a 4-core processor and a graphics card with Vulkan 1.3, without naming models. With "
        "built-in graphics it asks for 12 GB of RAM. Shaders and big mod packs need much more.")),
    (r"roblox", Game("Roblox", Needs("", "", 1), Needs(), "Roblox",
                     "Roblox runs on almost any PC with 64-bit Windows 10 or 11 and DirectX 10 graphics; busy games "
                     "in it need more.")),
)
_ALIASES = {
    "gta 5": "grand theft auto v", "gta v": "grand theft auto v", "gtav": "grand theft auto v",
    "gta5": "grand theft auto v", "gta 4": "grand theft auto iv", "cs2": "counter-strike 2", "cs 2": "counter-strike 2",
    "csgo": "counter-strike 2", "cs go": "counter-strike 2", "rdr2": "red dead redemption 2",
    "rdr 2": "red dead redemption 2", "tf2": "team fortress 2", "ets2": "euro truck simulator 2",
    "ets 2": "euro truck simulator 2", "bg3": "baldur's gate 3", "cyberpunk": "cyberpunk 2077", "pubg": "pubg battlegrounds",
}
_ROMAN = {"ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8"}


def _words(name: str) -> list[str]:
    text = re.sub(r"['’®™]", "", name.lower())
    return [_ROMAN.get(w, w) for w in re.findall(r"\w+", text)]


def parse_requirements(raw: str) -> Needs:
    """Steam's HTML list ("<strong>Graphics:</strong> GTX 1060<br>") as Needs."""
    text = html.unescape(re.sub(r"<[^>]+>", "\n", raw or ""))
    rows, key = {}, ""
    for line in (l.strip() for l in text.splitlines()):
        if not line:
            continue
        m = re.fullmatch(r"(processor|memory|graphics|storage|hard (?:drive|disk space)|video card|os|directx|network"
                         r"|sound card|additional notes|minimum|recommended)\s*\*?\s*:?\s*\*?", line, re.I)
        if m:
            key = m.group(1).lower()
        elif key:
            rows[key] = f"{rows.get(key, '')} {line}".strip()
            if key in {"minimum", "recommended"}:
                key = ""

    def gigabytes(value: str) -> float:
        m = re.search(r"(\d+(?:[.,]\d+)?)\s*(TB|GB|MB)", value, re.I)
        if not m:
            return 0
        return float(m.group(1).replace(",", ".")) * {"TB": 1024, "GB": 1, "MB": 1 / 1024}[m.group(2).upper()]

    gpu = rows.get("graphics") or rows.get("video card") or ""
    sizes = [float(n) for n in re.findall(r"(\d{1,2})\s*GB", gpu, re.I)]
    return Needs(gpu, rows.get("processor", ""), gigabytes(rows.get("memory", "")),
                 gigabytes(rows.get("storage") or rows.get("hard drive") or rows.get("hard disk space") or ""),
                 min(sizes, default=0))


def find_game(name: str, sure: bool = False) -> tuple[Game | None, list[str]]:
    """(the game, []) or (None, names of games it might have meant).

    `sure` is for plain words in the chat: "can my PC run python" must not
    find a game that merely has Python in its name.
    """
    from . import kit

    wanted = " ".join(name.strip().strip("\"'“”?!. ").split())
    for pattern, game in OFFICIAL:
        if re.fullmatch(pattern, wanted, re.I):
            return game, []
    wanted = _ALIASES.get(wanted.lower(), wanted)
    items = [i for i in kit.get_json(SEARCH, {"term": wanted, "cc": "us", "l": "english"}).get("items", [])
             if i.get("type", "app") == "app" and i.get("name")]
    words = _words(wanted)
    close = [i for i in items if words and set(words) <= set(_words(i["name"]))]
    # The name exactly as typed first ("Doom"), then Steam's own order. Soundtracks and add-ons aren't type "game".
    for item in sorted(close, key=lambda i: set(_words(i["name"])) != set(words))[:3]:
        extra = len(_words(item["name"])) - len(words)
        # "Witcher 3" is Steam's first answer with three more words; one word on its own needs a closer match.
        if extra > (4 if len(words) > 1 and item is items[0] else 2) or (sure and extra and len(words) == 1):
            continue
        data = (kit.get_json(DETAILS, {"appids": item["id"], "l": "english"}).get(str(item["id"])) or {}).get("data") or {}
        needs = data.get("pc_requirements")
        if data.get("type") == "game" and isinstance(needs, dict) and needs.get("minimum"):
            title = re.sub(r"[®™]", "", data["name"]).strip()
            note = ("This is the newer, heavier version. The older GTA V Legacy runs on weaker PCs."
                    if title == "Grand Theft Auto V Enhanced" else "")
            return Game(title, parse_requirements(needs["minimum"]), parse_requirements(needs.get("recommended", "")),
                        note=note), []
    return None, [i["name"] for i in items[:3]]


# --- this PC ------------------------------------------------------------------------------------

@dataclass
class PC:
    cpu: str = ""
    gpus: list[tuple[str, float]] = field(default_factory=list)      # (name, GB of its own memory)
    ram: float = 0
    free_disk: float = 0
    laptop: bool = False

    @property
    def cpu_part(self) -> Part:
        return next(iter(processors(self.cpu)), Part(self.cpu or "unknown processor"))

    @property
    def gpu_part(self) -> tuple[Part, float]:
        """The fastest card, as a game should use it, with its memory."""
        best, memory = Part("unknown graphics card"), 0.0
        for name, size in self.gpus:
            part = next(iter(graphics_cards(name)), Part(name))
            part = Part(name, part.score, part.vague, part.built_in)
            if best.score is None or (part.score or 0) > best.score:
                best, memory = part, size
        return best, memory


def read_pc() -> PC:
    import psutil

    pc = PC(ram=psutil.virtual_memory().total / 2**30)
    for disk in psutil.disk_partitions():
        try:
            if "cdrom" not in disk.opts and "removable" not in disk.opts:
                pc.free_disk = max(pc.free_disk, psutil.disk_usage(disk.mountpoint).free / 2**30)
        except OSError:
            continue
    if sys.platform != "win32":
        return pc
    from .ten.system import ps_json

    rows = ps_json(
        "$v=@{}; Get-ItemProperty 'HKLM:\\SYSTEM\\CurrentControlSet\\Control\\Class\\"
        "{4d36e968-e325-11ce-bfc1-08002be10318}\\0*' -ErrorAction SilentlyContinue | "
        "%{ if($_.DriverDesc){ $v[$_.DriverDesc]=$_.'HardwareInformation.qwMemorySize' } }; "
        "@{ cpu=(Get-CimInstance Win32_Processor | Select -First 1).Name; "
        "type=(Get-CimInstance Win32_ComputerSystem).PCSystemType; "
        "ram=(Get-CimInstance Win32_PhysicalMemory | Measure-Object Capacity -Sum).Sum; "
        "gpus=@(Get-CimInstance Win32_VideoController | %{ @{ name=$_.Name; vram=$v[$_.Name] } }) }")
    data = rows[0] if rows and isinstance(rows[0], dict) else {}
    pc.cpu = " ".join(str(data.get("cpu") or "").split())
    pc.laptop = data.get("type") == 2
    if data.get("ram"):
        pc.ram = float(data["ram"]) / 2**30
    for gpu in data.get("gpus") or []:
        size = gpu.get("vram")
        pc.gpus.append((str(gpu.get("name") or "graphics card"),
                        float(size) / 2**30 if isinstance(size, (int, float)) else 0.0))
    return pc


# --- comparing ----------------------------------------------------------------------------------

GOOD, MET, OK, CLOSE, BELOW, UNKNOWN = "good", "met", "ok", "close", "below", "unknown"
MARK = {GOOD: "✅", MET: "✅", OK: "🟡", CLOSE: "🟠", BELOW: "❌", UNKNOWN: "❔"}
SAYS = {GOOD: "meets the recommended level", MET: "meets what the makers ask for", OK: "meets the minimum", CLOSE: "just under the minimum",
        BELOW: "below the minimum", UNKNOWN: "can't tell"}


def grade(have: float | None, minimum: float | None, recommended: float | None, slack: float = 0.92) -> str:
    """Scores are rounded, so a part within a few percent of the mark counts as reaching it."""
    if have is None or not (minimum or recommended):
        return UNKNOWN
    if recommended and have >= recommended * slack:
        return GOOD
    if minimum:
        return (OK if recommended else MET) if have >= minimum * slack else CLOSE if have >= minimum * 0.75 else BELOW
    return CLOSE if have >= recommended * 0.6 else BELOW


def compare(pc: PC, game: Game) -> dict[str, str]:
    low, high = game.minimum, game.recommended
    gpu, memory = pc.gpu_part
    # RAM is sold in fixed sizes and Windows reports a little less: 15.9 is 16.
    result = {
        "gpu": grade(gpu.score, low.gpu_score, high.gpu_score),
        "cpu": grade(pc.cpu_part.score, low.cpu_score, high.cpu_score),
        "ram": grade(pc.ram + 0.6, low.ram, high.ram, 1.0),
    }
    if low.disk or high.disk:
        result["disk"] = MET if pc.free_disk >= (high.disk or low.disk) else BELOW
    if memory and not gpu.built_in:
        if not (low.gpu_score or high.gpu_score):       # "a card with 2 GB": only the memory can be compared
            result["gpu"] = grade(memory + 0.3, low.vram, high.vram, 1.0)
        elif low.vram and memory + 0.3 < low.vram and result["gpu"] in {GOOD, MET, OK}:
            result["gpu"] = CLOSE
    return result


def verdict(parts: dict[str, str]) -> str:
    grades = [g for name, g in parts.items() if name != "disk"]
    if BELOW in grades:
        return "❌ Not well. At least one part is below the game's minimum."
    if CLOSE in grades:
        return "🟠 Maybe, on the lowest settings: at least one part is just under the minimum."
    names = {"gpu": "graphics card", "cpu": "processor", "ram": "memory"}
    missing = [names[n] for n, g in parts.items() if g == UNKNOWN and n in names]
    if parts["gpu"] == UNKNOWN:
        return f"❔ I can't say for sure: I couldn't compare the {' and the '.join(missing)}."
    unsure = f" I couldn't compare the {' and the '.join(missing)}." if missing else ""
    if OK in grades:
        return "🟡 Yes, on low to medium settings: it meets the minimum but not everything recommended." + unsure
    if MET in grades:
        return "✅ Yes, it meets what the makers ask for." + unsure
    return "✅ Yes, at the level the makers recommend." + unsure


# --- the upgrade --------------------------------------------------------------------------------

# (name, score, memory, US launch price, power supply), cheapest first.
CARDS = (
    ("GeForce RTX 5050", 97, 8, 249, 550), ("GeForce RTX 5060", 124, 8, 299, 550),
    ("Radeon RX 9060 XT 16 GB", 135, 16, 349, 550), ("GeForce RTX 5060 Ti 16 GB", 145, 16, 429, 600),
    ("Radeon RX 9070", 197, 16, 549, 650), ("Radeon RX 9070 XT", 217, 16, 599, 750),
    ("GeForce RTX 5080", 235, 16, 999, 850), ("GeForce RTX 5090", 290, 32, 1999, 1000),
)
PRICE_NOTE = "US launch price; shops charge more at the moment, so compare before you buy"


def pick_card(score: float, vram: float = 0) -> str:
    for name, power, memory, price, supply in CARDS:
        if power >= score * 0.98 and memory >= vram:
            return f"{name} (${price}; needs about a {supply} W power supply)"
    return "GeForce RTX 5090 ($1999; needs a 1000 W power supply)"


def pick_processor(cpu: str) -> str:
    """A better chip for the same motherboard, or the news that there isn't one."""
    text = _plain(cpu)
    if (m := _RYZEN.search(text)):
        series = int(m.group(2)[0])
        if series <= 5:
            return "a Ryzen 7 5700X or 5800XT, which fits your AM4 motherboard after a BIOS update"
        return "a Ryzen 7 9800X3D, which fits your AM5 motherboard after a BIOS update"
    if (m := _CORE.search(text)) and len(m.group(2)) == 5 and m.group(2)[:2] in {"12", "13", "14"}:
        return "a Core i5-14600K or i7-14700K, which fits your LGA1700 motherboard after a BIOS update"
    if (m := _ULTRA.search(text)) and m.group(2).startswith("2"):
        return "a Core Ultra 7 270K Plus, which fits your LGA1851 motherboard"
    return "a new processor, motherboard and DDR5 memory together (your motherboard has nothing much faster to take)"


def next_ram(have: float, need: float) -> int:
    return next((size for size in (8, 16, 32, 64) if size >= need and size > have + 0.6), 64)


def upgrade(pc: PC, parts: dict[str, str], game: Game) -> str:
    """The one change that helps this game most."""
    gpu, _ = pc.gpu_part
    low, high = game.minimum, game.recommended
    order = {BELOW: 0, CLOSE: 1, OK: 2}
    weak = sorted((order[g], i, name) for i, (name, g) in enumerate((n, parts.get(n)) for n in ("gpu", "ram", "cpu"))
                  if g in order)
    if not weak:
        return "Best upgrade: none needed for this game." if UNKNOWN not in parts.values() else ""
    part = weak[0][2]
    plays = weak[0][0] == 2             # it runs already; this is about higher settings
    if pc.laptop and plays and part != "ram":
        return ("Best upgrade: none needed to play. For higher settings the limit is the "
                f"{'graphics chip' if part == 'gpu' else 'processor'}, and a laptop's can't be swapped.")
    if part == "ram":
        size = next_ram(pc.ram, high.ram or low.ram)
        return f"Best upgrade: {size} GB of RAM (you have {pc.ram:.0f} GB)." + (
            " Check first that your laptop's memory isn't soldered in." if pc.laptop else "")
    if pc.laptop:
        what = "graphics chip" if part == "gpu" else "processor"
        return (f"Best upgrade: the {what} is what holds it back, and a laptop's can't be swapped. A cloud service such as "
                "GeForce NOW can run many games on this laptop, or it's time for a newer PC.")
    if part == "gpu":
        return (f"Best upgrade: {pick_card(high.gpu_score or low.gpu_score or 0, high.vram or low.vram)}. "
                f"That's the {PRICE_NOTE}.")
    return f"Best upgrade: {pick_processor(pc.cpu)}."


# --- the answers --------------------------------------------------------------------------------

def _needs_line(low: str, high: str) -> str:
    if low and high and low != high:
        return f"needs {low} · recommended {high}"
    return f"needs {low or high}" if low or high else "the makers don't name one"


def _short(text: str) -> str:
    text = re.sub(r"\((?:R|TM)\)|[®™]|\s+(?:CPU\s*)?@\s*[\d.]+\s*GHz$|\s+\d+-Core Processor$", "", text, flags=re.I)
    return re.sub(r"\s+", " ", text).strip()[:110]


def _disk_line(pc: PC, game: Game) -> str:
    need = game.recommended.disk or game.minimum.disk
    return f"{pc.free_disk:.0f} GB free — needs {need:.0f} GB unless it's already installed"


def report(pc: PC, game: Game) -> str:
    parts = compare(pc, game)
    low, high = game.minimum, game.recommended
    gpu, memory = pc.gpu_part
    size = f" ({memory:.0f} GB)" if memory >= 1 and not gpu.built_in else ""
    lines = [f"🎮 {game.name} on this PC", verdict(parts), ""]

    def row(label: str, key: str, have: str, need: str) -> None:
        state = "" if key == "disk" else f" — {SAYS[parts[key]]}"
        lines.append(f"{MARK[parts[key]]} {label}: {have}{state}")
        if need:
            lines.append(f"     {need}")

    row("Graphics", "gpu", _short(gpu.name) + size, _needs_line(_short(low.gpu), _short(high.gpu)))
    row("Processor", "cpu", _short(pc.cpu) or "unknown", _needs_line(_short(low.cpu), _short(high.cpu)))
    row("Memory", "ram", f"{pc.ram:.0f} GB", _needs_line(f"{low.ram:g} GB" if low.ram else "",
                                                         f"{high.ram:g} GB" if high.ram else ""))
    if "disk" in parts:
        row("Disk space", "disk", _disk_line(pc, game), "")
    if parts.get("disk") == BELOW:
        lines.append("     Free up some space first: /cleanup helps.")
    if gpu.vague:
        lines.append(f"\nWindows only calls your graphics card “{_short(gpu.name)}”, so I judged it as the slowest card "
                     "with that name. If you know the exact model, it may do better.")
    if (tip := upgrade(pc, parts, game)):
        lines += ["", f"🔧 {tip}"]
    if game.note:
        lines += ["", game.note]
    lines += ["", f"Requirements: {game.source}. The comparison is approximate; it can't predict exact frame rates."]
    return "\n".join(lines)


def overview(pc: PC) -> str:
    """No game named: the parts, and the upgrade that helps games in general."""
    gpu, memory = pc.gpu_part
    size = f" ({memory:.0f} GB)" if memory >= 1 and not gpu.built_in else ""
    lines = ["🎮 Your PC for games", f"  Graphics   {_short(gpu.name)}{size}", f"  Processor  {_short(pc.cpu) or 'unknown'}",
             f"  Memory     {pc.ram:.0f} GB", ""]
    if pc.ram + 0.6 < 16:
        tip = f"{next_ram(pc.ram, 16)} GB of RAM first: new games expect at least 16 GB."
    elif gpu.score is None:
        tip = "I don't know this graphics card, so I can't say. Name a game and I'll compare what I can."
    elif gpu.score < 97 and pc.laptop:
        tip = ("the graphics chip holds this laptop back in new games, and it can't be swapped. Older and lighter games "
               "are fine, and a cloud service such as GeForce NOW can run many newer ones.")
    elif gpu.score < 97:
        tip = f"the graphics card. A good step up is a {pick_card(124)}. That's the {PRICE_NOTE}."
    elif (pc.cpu_part.score or 999) < 85:
        tip = pick_processor(pc.cpu) + "."
    else:
        tip = "nothing. This PC is good for new games as it is."
    return "\n".join([*lines, f"🔧 Best upgrade: {tip}", "", "Name a game to check it: /canrun Cyberpunk 2077"])
