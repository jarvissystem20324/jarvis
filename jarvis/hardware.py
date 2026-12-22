"""PC hardware facts for ordinary chat.

The models JARVIS talks to learned about computers a year or two ago, so they
get new parts wrong with great confidence: "the RTX 5090 has 48 GB", "there is
no RX 9060 XT", "the Ryzen 9 8950X3D is the fastest". Brain.chat adds the
facts below to a question about hardware, and only the parts it needs: the
free tiers count every token, and "what's the capital of France" needs none.

Nothing here comes from a model. Checked on 22 December 2026 against:
    NVIDIA's own comparison table     nvidia.com/en-us/geforce/graphics-cards/compare
    Intel's newsroom                  Core Ultra 200S Plus
    Apple's newsroom                  M6 and M5 Ultra, 14-inch MacBook Pro
    Tom's Hardware                    how fast the parts are next to each other, AM5 until 2029
    Wikipedia's product tables        launch prices, memory, power

To bring it up to date: change the text, then CHECKED. tests/test_hardware.py
checks the size and that the right questions get the right parts.
"""

from __future__ import annotations

import datetime
import re

CHECKED = datetime.date(2026, 12, 22)
# "What's the best…" is answered from this sheet while it is fresh. Later than
# this, JARVIS looks on the web as well.
FRESH_DAYS = 45

RULES = """## Computer hardware facts (checked {when})
What you learned about PC parts is out of date. Where the facts below differ from your memory, the facts are right.
- The user can't see these facts and didn't give them to you: answer as if you simply know, and never mention a list, an order or facts "you supplied". For "best", speed or price, say it is as of {when}.
- Prices are US launch prices unless marked; shop prices differ, and are higher outside the US.
- Older parts that aren't listed you may answer from memory. If a part isn't listed and you don't know it, say you can't confirm it exists. Never make up a model, a spec, a price or a benchmark.
- If web results in the message are newer than {when}, trust them over this."""

SECTIONS = {
    "geforce": """NVIDIA GeForce RTX 50 (2025) is the newest desktop series. Memory, power, launch price:
RTX 5090 32 GB GDDR7, 575 W, $1,999; RTX 5080 16 GB GDDR7, 360 W, $999; RTX 5070 Ti 16 GB GDDR7, 300 W, $749; RTX 5070 12 GB GDDR7, 250 W, $549; RTX 5060 Ti 16 GB or 8 GB GDDR7, 180 W, $429 or $379; RTX 5060 8 GB GDDR7, 145 W, $299; RTX 5050 8 GB GDDR6, 130 W, $249.
RTX 40: 4090 24 GB; 4080, 4080 Super and 4070 Ti Super 16 GB; 4070 Ti, 4070 Super and 4070 12 GB; 4060 Ti 16 or 8 GB; 4060 8 GB.
Not released: RTX 50 SUPER (rumoured for early 2027) and any RTX 60 card.
DLSS upscaling works on every RTX card, Frame Generation on RTX 40 and 50, Multi Frame Generation only on RTX 50. DLSS 5 (September 2026) is RTX 50 only for now.""",

    "radeon": """AMD Radeon RX 9000 (2025) is the newest desktop series, all GDDR6. Memory, power, launch price:
RX 9070 XT 16 GB, 304 W, $599; RX 9070 16 GB, 220 W, $549; RX 9070 GRE 12 GB, 220 W, $549 (worldwide since June 2026); RX 9060 XT 16 GB or 8 GB, 160 or 150 W, $349 or $299; RX 9060 8 GB, only in ready-built PCs; RX 9050, $279, only in Asia-Pacific, Japan and Latin America.
The RX 9070 XT is the top of the range: there is no RX 9080 or RX 9090.
RX 7000: 7900 XTX 24 GB; 7900 XT 20 GB; 7900 GRE, 7800 XT and 7600 XT 16 GB; 7700 XT 12 GB; 7600 8 GB.
FSR 4 upscaling works on RX 9000 and, since mid-2026, on RX 7000 desktop cards.""",

    "arc": """Intel Arc desktop cards: B580 12 GB, $249; B570 10 GB, 150 W, $219; the older A770, A750, A580 and A380. The B770 gaming card never came out. The Arc Pro B70 and B65 (32 GB, 2026) are workstation cards, not gaming cards.""",

    "gpu_speed": """Graphics card speed in games at 1440p without ray tracing, fastest first (~ means about equal): RTX 5090, RTX 4090, RTX 5080, RX 7900 XTX, RTX 5070 Ti ~ RX 9070 XT ~ RTX 4080, RX 7900 XT, RX 9070 ~ RTX 4070 Ti Super, RTX 5070, RTX 4070 Super, RX 9070 GRE ~ RX 7800 XT, RTX 3080, RTX 4070, RTX 5060 Ti 16 GB, RX 9060 XT 16 GB ~ RTX 3070 Ti, RTX 5060 ~ RTX 4060 Ti, RTX 3070, Arc B580 ~ RTX 3060 Ti, RTX 4060 ~ RX 7600 ~ RTX 5050, RTX 3060, RTX 3050.
The RX 9070 XT is roughly 15-20% faster than the RTX 5070 and has 16 GB against 12 GB. With heavy ray tracing NVIDIA gains ground: the RTX 5070 Ti is then clearly ahead of the RX 9070 XT.
8 GB is tight for new games above 1080p; prefer 12 or 16 GB. A sensible pick: 1080p RTX 5060 or RX 9060 XT 16 GB; 1440p RX 9070 XT, RX 9070 or RTX 5070 Ti; 4K RTX 5080 or 5090.
Because of the memory shortage most cards sell above their launch price.""",

    "ryzen": """AMD Ryzen 9000 (Zen 5, socket AM5, DDR5) is the newest desktop series. Cores, top speed, launch price:
Ryzen 7 9850X3D 8 cores, 5.6 GHz, $499 (January 2026); Ryzen 7 9800X3D 8 cores, 5.2 GHz, $479; Ryzen 9 9950X3D2 16 cores, 192 MB L3 cache, 200 W, $899 (April 2026); Ryzen 9 9950X3D 16 cores, $699; Ryzen 9 9900X3D 12 cores, $599; Ryzen 9 9950X 16 cores, $649; Ryzen 9 9900X 12 cores, $499; Ryzen 7 9700X 8 cores, $359; Ryzen 5 9600X 6 cores, $279. All have two threads per core.
Desktop Ryzen 8000 are the 8000G chips with strong built-in graphics (8700G, 8600G). There is no Ryzen 9 8950X3D or any other 8000X3D.
Zen 6 desktop chips are not on sale; they are expected in 2027, on AM5.""",

    "intel": """Intel Core Ultra 200S (socket LGA1851, DDR5 only) is the newest desktop series: Core Ultra 9 285K 24 cores; Core Ultra 7 270K Plus 24 cores, $299 (March 2026); Core Ultra 7 265K 20 cores; Core Ultra 5 250K Plus 18 cores, $199 (March 2026); Core Ultra 5 245K 14 cores. They have no Hyper-Threading, so threads equal cores.
Before it came 14th-gen Core (i9-14900K, i7-14700K, i5-14600K, socket LGA1700). Intel changed the names after that: there is no 15th-gen Core i, so no i9-15900K.
13th and 14th-gen desktop chips had a voltage fault that can damage them; they need an up-to-date BIOS.
Nova Lake, the next desktop series, is not on sale; it is expected in 2027 with a new socket (LGA1954).""",

    "cpu_speed": """Processor speed in games, fastest first: Ryzen 7 9850X3D, 9800X3D (about 3% behind, often the better value), Ryzen 9 9950X3D, 9900X3D ~ Ryzen 7 7800X3D (about 14% behind), Ryzen 5 7600X3D, then Core i9-14900K ~ Core Ultra 7 270K Plus ~ Ryzen 9 9950X (about 22% behind), Core Ultra 5 250K Plus ~ Core i5-14600K ~ Ryzen 5 9600X, Core Ultra 9 285K.
For heavy work (rendering, compiling) the 16-core Ryzen 9 chips and the 24-core Core Ultra 7 270K Plus lead; the 270K Plus and 250K Plus are the best value. At 1440p and 4K the graphics card matters far more than the processor.""",

    "boards": """What fits what: AM5 (Ryzen 7000, 8000G, 9000) takes DDR5 only, and AMD supports it with new chips until 2029. AM4 (Ryzen 5000 and older) takes DDR4 only. LGA1851 (Core Ultra 200S) takes DDR5 only. LGA1700 (12th, 13th and 14th-gen Core) takes DDR4 or DDR5 depending on the motherboard, never both at once. A processor only fits its own socket, and an older board may need a BIOS update first. Any PCIe graphics card works in any PCIe x16 slot, older or newer.""",

    "memory": """RAM: DDR4 and DDR5 don't fit each other's slots, and DDR6 is not on sale. For games 16 GB is the minimum and 32 GB is comfortable. Use two matching sticks, and turn on EXPO or XMP in the BIOS. DDR5-6000 is the sweet spot for Ryzen 7000 and 9000. RAM prices rose steeply in 2026 because of demand from AI: a 32 GB DDR5 kit that was $100-200 in late 2025 is about $400 or more.""",

    "storage": """Storage, typical top speed: hard disk 0.2 GB/s, SATA SSD 0.55 GB/s, NVMe SSD on PCIe 3.0 3.5 GB/s, PCIe 4.0 7 GB/s, PCIe 5.0 14 GB/s. Games and Windows feel nearly the same on any NVMe drive, so PCIe 4.0 is enough for almost everyone. SSD prices also rose steeply in 2026.""",

    "power": """Power supply for the whole PC. NVIDIA's minimum: RTX 5090 1000 W, RTX 5080 850 W, RTX 5070 Ti 750 W, RTX 5070 650 W, RTX 5060 Ti 600 W, RTX 5060 and 5050 550 W. For AMD, 750 W suits an RX 9070 XT and 650 W an RX 9070. RTX 5070 and faster use the 16-pin 12V-2x6 plug, which must be pushed in fully.""",

    "laptop": """Laptop graphics are slower than desktop cards of the same name and often have less memory: RTX 5090 Laptop 24 GB, 5080 Laptop 16 GB, 5070 Ti Laptop 12 GB, 5070 Laptop 8 or 12 GB, 5060 and 5050 Laptop 8 GB. The power limit the maker sets matters as much as the name.
New laptop processors in 2026: Intel Core Ultra Series 3 (Panther Lake), AMD Ryzen AI 400, Qualcomm Snapdragon X2 and NVIDIA RTX Spark. The last two are Arm chips: some Windows games and drivers don't run on them.""",

    "apple": """Apple: the M6 (12 processor cores: 2 super, 4 performance, 6 efficiency) came out in September 2026 in the Mac mini, then in the 14-inch MacBook Pro. The M5 Ultra is in the Mac Studio, and the M5 Pro and M5 Max are above the M5. There is no M6 Pro or M6 Max.""",

    "server": """AI and server chips: NVIDIA H100 80 GB, H200 141 GB, B200 192 GB, B300 288 GB; its next platform, Vera Rubin, began shipping to cloud companies in the second half of 2026. AMD Instinct MI300X 192 GB, MI325X 256 GB, MI355X 288 GB; the MI455X has 432 GB. None of these are for gaming: they have no display outputs.""",
}

# --- what a message is about ------------------------------------------------
# Turkish beside English, as the same people ask in both. Turkish endings are
# left open (ekran kartı, kartım, kartları).

_I = re.IGNORECASE

_GEFORCE = re.compile(r"\b(?:nvidia|geforce|dlss|[rg]tx\s?-?\d{0,4})\b|\b[rg]tx\s?-?\d{3,4}", _I)
_RADEON = re.compile(r"\b(?:radeon|fsr\s?\d?|rx\s?-?\d{3,4})\b|\brx\s?-?\d{4}", _I)
_ARC = re.compile(r"\bintel arc\b|\barc\s(?:pro\s)?[ab]\d{2,3}\b|\bb5[78]0\b", _I)
_GPU = re.compile(
    r"\bgpu(?:s|'?\w{0,5})?\b|\b(?:graphics?|video) cards?\b|\bekran kart\w*|\bvram\b|\bframe gen\w*", _I)
_RYZEN = re.compile(r"\bryzen\b|\bthreadripper\b|\bzen\s?[3-7]\b|\b\d{4}x3d2?\b|\bx3d\b", _I)
_INTEL = re.compile(
    r"\bcore ultra\b|\b(?:core )?i[3579][\s-]?\d{4,5}\w*|\bcore i[3579]\b|\bintel\b"
    r"|\b(?:arrow|nova|raptor|alder|panther) lake\b", _I)
_CPU = re.compile(r"\bcpu(?:s|'?\w{0,5})?\b|(?<!food )(?<!word )(?<!payment )\bprocessors?\b|\bişlemci\w*", _I)
_BOARD = re.compile(
    r"\bmotherboards?\b|\bmainboards?\b|\banakart\w*|\bam[45]\b|\blga\s?\d{4}\b|\bchipsets?\b|\bcpu socket\b", _I)
_DDR = re.compile(r"\bddr\s?[3-6]\b|\b(?:expo|xmp)\b.*\bbios\b", _I)
# "RAM" is also a sheep and a name, so in small letters it needs company.
_RAM = re.compile(r"\bRAM(?:'?\w{1,4})?\b")
_RAM_NEAR = re.compile(
    r"\bram\b.*\b(?:gb|pc|laptop|computer|upgrade|enough|need|sticks?|speed|bilgisayar\w*|yeter\w*|lazım)\b"
    r"|\b(?:gb|pc|laptop|computer|upgrade|much|more|bilgisayar\w*|kaç)\b.*\bram\b", _I)
_STORAGE = re.compile(r"\bssds?\b|\bnvme\b|\bhard (?:drive|disk)s?\b|\bhdds?\b|\bsabit disk\w*|\bm\.2\b", _I)
_POWER = re.compile(r"\bpsus?\b|\bpower suppl(?:y|ies)\b|\bgüç kayna\w*|\b12v-?2x6\b|\b12vhpwr\b", _I)
_LAPTOP = re.compile(r"\blaptops?\b|\bnotebooks?\b|\bdizüstü\b|\bsnapdragon x\w*|\brtx spark\b|\bryzen ai\b", _I)
_SHOPPING = re.compile(
    r"\b(?:best|which|buy|buying|recommend\w*|good for|should i|for (?:gaming|school|coding|students?|university)"
    r"|budget|under|hangi\w*|öner\w*|tavsiye\w*|en iyi|alma\w*|alay\w*|al[ıi]n\w*|oyun\w*|okul\w*)\b", _I)
_APPLE = re.compile(
    r"\bmac ?books?\b|\bimac\b|\bmac (?:mini|studio|pro)\b|\bapple silicon\b"
    r"|\bapple(?:'s)? m[1-9]\b|\bm[1-9] (?:chip|pro|max|ultra)\b", _I)
_SERVER = re.compile(
    r"\b(?:h100|h200|b200|b300|gb200|a100|mi\s?\d{3}x?|instinct|vera rubin|dgx)\b"
    r"|\b(?:ai|server|data ?cent(?:er|re)) (?:gpus?|chips?|accelerators?)\b", _I)
_BUILD = re.compile(
    r"\b(?:gaming|custom) (?:pc|computer|rig)\b|\b(?:build|building|upgrade|upgrading)\b.{0,20}\b(?:pc|computer|rig)\b"
    r"|\bpc (?:build|parts?|specs?)\b|\b(?:pc|sistem|bilgisayar) topla\w*|\boyun(?:cu)? (?:bilgisayar\w*|pc\w*)"
    r"|\bbottleneck\w*|\bdarboğaz\w*", _I)

# A short message that leans on the one before it: "and which is cheaper?"
_FOLLOW_UP = re.compile(
    r"^\s*(?:and|or|but|so|what about|how about|ok(?:ay)? (?:and|but)|which|why|how much|how many|is it|does it|is that"
    r"|peki|ya|ve|hangi\w*|neden|kaç|ne kadar|o zaman)\b"
    r"|\b(?:it|its|they|them|these|those|that one|the other|cheaper|faster|slower|better|worth"
    r"|daha (?:iyi|ucuz|hızlı)|onun|bunun|bunlar\w*|ikisi\w*)\b", _I)
FOLLOW_UP_CHARS = 90
LOOK_BACK = 3
# A long message is a document or code with a part named in it, not a question
# about the part.
MAX_CHARS = 2000


def topics(text: str) -> list[str]:
    """The sections a message needs, in the order they are sent."""
    text = text or ""
    if not text.strip() or len(text) > MAX_CHARS:
        return []
    want: set[str] = set()
    build = bool(_BUILD.search(text))
    laptop = bool(_LAPTOP.search(text))

    brands = {name for name, pattern in (("geforce", _GEFORCE), ("radeon", _RADEON), ("arc", _ARC))
              if pattern.search(text)}
    server = bool(_SERVER.search(text))
    if server:
        want.add("server")
    if brands:
        want |= brands | {"gpu_speed"}
    elif _GPU.search(text) and not server:
        want |= {"geforce", "radeon", "arc", "gpu_speed"}

    chips = {name for name, pattern in (("ryzen", _RYZEN), ("intel", _INTEL)) if pattern.search(text)}
    if chips == {"intel"} and "arc" in brands and not _CPU.search(text):
        chips = set()  # "Intel Arc" is a graphics card
    if chips:
        want |= chips | {"cpu_speed"}
    elif _CPU.search(text):
        want |= {"ryzen", "intel", "cpu_speed"}

    if _BOARD.search(text):
        want.add("boards")
    if _DDR.search(text) or _RAM.search(text) or _RAM_NEAR.search(text):
        want |= {"memory", "boards"}
    if _STORAGE.search(text):
        want.add("storage")
    if _POWER.search(text):
        want.add("power")
    if _APPLE.search(text):
        want.add("apple")
    # "My laptop is slow" is not a question about which laptop to buy.
    if laptop and (want or _SHOPPING.search(text)):
        want.add("laptop")
    if build:
        want |= {"gpu_speed", "cpu_speed", "boards", "memory", "power"}
    return [name for name in SECTIONS if name in want]


def _topics_with_history(text: str, earlier=()) -> list[str]:
    found = topics(text)
    if found or len(text or "") > FOLLOW_UP_CHARS or not _FOLLOW_UP.search(text or ""):
        return found
    for before in list(earlier)[-LOOK_BACK:][::-1]:
        if isinstance(before, str) and (found := topics(before)):
            return found
    return []


def facts_for(text: str, earlier=()) -> str:
    """The facts to add for this message, or '' when it isn't about hardware.

    `earlier` is the user's own previous messages, oldest first, so that "and
    which is cheaper?" still knows which two cards it is about.
    """
    names = _topics_with_history(text, earlier)
    if not names:
        return ""
    when = f"{CHECKED:%B %Y}"
    return "\n\n".join([RULES.format(when=when), *(SECTIONS[name] for name in names)])


# --- when to look on the web as well ----------------------------------------

_PRICE = re.compile(
    r"\bprices?\b|\bhow much (?:is|are|does|do|for)\b|\bcosts?\b|\bcheapest\b|\bin stock\b|\bdeals?\b"
    r"|\bfiyat\w*|\bkaç (?:tl|lira|para|dolar|euro)\b|\ben ucuz\b|\bne kadar(?:a|dır)?\b", _I)
_COMING = re.compile(
    r"\b(?:rtx\s?)?\d{4}(?:\s?ti)?\s?super\b|\brtx\s?60\d0\b|\brx\s?10\d{3}\b|\bzen\s?[67]\b|\bnova lake\b|\bddr6\b"
    r"|\bcore ultra (?:series )?4\w*|\bb770\b|\bm[67] (?:pro|max|ultra)\b|\bm7\b|\bdlss\s?[5-9]\b|\bfsr\s?[5-9]\b"
    r"|\b(?:upcoming|next[- ]gen(?:eration)?|coming out|come out|çıkacak\w*|yeni nesil|ne zaman)\b", _I)
_RELEASED_SUPER = re.compile(r"\b(?:16[56]0|20[678]0|40[78]0)(?:\s?ti)?\s?super\b", _I)
_BEST = re.compile(r"\b(?:best|fastest|top|strongest|recommend\w*|should i (?:buy|get)|en iyi|en hızlı|en güçlü|öner\w*"
                   r"|tavsiye\w*)\b", _I)
_QUESTION = re.compile(
    r"\?|^\s*(?:who|what|when|where|which|how|is|are|did|does|do|has|will|can|should|tell me|give me|show me|any)\b"
    r"|\b(?:hangi\w*|nedir|kaç|ne kadar\w*|ne zaman|m[ıiuü]|öner\w*|söyle)\b", _I)

# Series JARVIS can speak for. A number outside them is new, or made up.
_NUMBERED = (
    (re.compile(r"\brtx\s?-?(\d{4})\b", _I), re.compile(r"[2-5]0[5-9]0")),
    (re.compile(r"\brx\s?-?(\d{4})\b", _I), re.compile(r"(?:5[3-7]|6[3-9]|7[6-9])[05]0|90[567]0")),
    (re.compile(r"\bryzen\s?(?:[3579]\s)?(\d{4,5})", _I), re.compile(r"[1-57-9]\d{3}")),
)


def _unknown_part(text: str) -> bool:
    return any(not known.fullmatch(number)
               for pattern, known in _NUMBERED for number in pattern.findall(text))


def needs_web(text: str, today: datetime.date | None = None) -> bool:
    """A hardware question whose answer may have changed since CHECKED.

    Prices, parts that weren't out yet, model numbers this sheet has never
    heard of, and "what's the best" once the sheet is getting old.
    """
    text = text or ""
    if not _QUESTION.search(text) or not topics(text):
        return False
    coming = _COMING.search(_RELEASED_SUPER.sub(" ", text))
    if _PRICE.search(text) or coming or _unknown_part(text):
        return True
    age = ((today or datetime.date.today()) - CHECKED).days
    return age > FRESH_DAYS and bool(_BEST.search(text))
