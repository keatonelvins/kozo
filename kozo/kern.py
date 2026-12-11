"""Contextual smart kerning (`calt`): nudge each letter inside its fixed cell toward the more open side."""
import unicodedata
from collections.abc import Iterable

# Horizontal shifts by |right_tier(left) - left_tier(right)|; tight letters are capped to prevent Bold collisions.
FREE_SHIFTS = (0, 18, 30, 44)
TIGHT_SHIFTS = (0, 12, 18, 24)

# Per-side optical openness tiers measured in Kozo's x-height band: (left_tier, right_tier),
# where 0 = very open, 1 = normal, 2 = tight, 3 = widest.
_SIDE_GROUPS: dict[tuple[int, int], str] = {
    (0, 0): "ITVXYZfijlrstvxyz",
    (0, 1): "JSa",
    (1, 0): "FLk",
    (1, 1): "Aceou",
    (1, 2): "dghq",
    (2, 0): "CEKP",
    (2, 1): "BRbnp",
    (2, 2): "DGHNOQU",
    (3, 3): "MWmw",
}
LETTER_TIERS: dict[str, tuple[int, int]] = {
    ch: pair for pair, chars in _SIDE_GROUPS.items() for ch in chars
}

# Bases and glyphs capped at TIGHT_SHIFTS: tight Bold sidebearings plus serifed/arm-overhanging i, l, r.
TIGHT_BASES = frozenset("ACGKMOPQRTVWXYiklmrtvwxy")
TIGHT_GLYPHS = frozenset(
    {
        "Eth", "Oslash", "ae", "Dcroat", "dcroat", "hcircumflex", "Hbar", "hbar",
        "IJ", "jcircumflex", "Lcaron", "lcaron", "tcaron", "Lslash", "lslash", "Tbar", "tbar",
        "Germandbls", "idotless", "idotaccent", "lcommaaccent.loclMAH", "Omega", "pi",
    }
)

# Non-decomposing Latin letters, caron forms whose apostrophe fills the right side, and localized alternates.
EXTRA_LETTERS: dict[str, tuple[int, int]] = {
    "idotless": (0, 0),
    "jdotless": (0, 0),
    "idotaccent": (0, 0),
    "jacute": (0, 0),
    "lslash": (0, 0),
    "tbar": (0, 0),
    "Tbar": (0, 0),
    "ij": (0, 0),
    "ldot": (0, 1),
    "lcaron": (0, 1),
    "tcaron": (0, 1),
    "Jacute": (0, 1),
    "Ldot": (1, 0),
    "Lslash": (1, 0),
    "Lcommaaccent.loclMAH": (1, 0),
    "lcommaaccent.loclMAH": (0, 0),
    "oslash": (1, 1),
    "dcroat": (1, 2),
    "eth": (1, 2),
    "hbar": (1, 2),
    "Thorn": (2, 1),
    "germandbls": (2, 1),
    "Germandbls": (2, 1),
    "thorn": (2, 1),
    "eng": (2, 1),
    "ncommaaccent.loclMAH": (2, 1),
    "ae": (2, 2),
    "Dcroat": (2, 2),
    "Eth": (2, 2),
    "Hbar": (2, 2),
    "Oslash": (2, 2),
    "Eng": (2, 2),
    "IJ": (2, 2),
    "micro": (2, 2),
    "Omega": (2, 2),
    "pi": (2, 2),
    "lambda": (1, 1),
    "Ncommaaccent.loclMAH": (2, 2),
}

# Neighbours that participate in context without shifting themselves:
# - Space and prose punctuation sit in tier 1 so word-edge letters stay anchored to their own word.
# - Wide letters (AE, OE, oe, dcaron) stay centered to prevent Bold overlaps.
# - Underscore is omitted: it spans the full cell.
EXTRA_CONTEXT: dict[str, tuple[int, int]] = {
    **dict.fromkeys(
        (
            "space", "nbspace", "period", "comma", "colon", "semicolon", "hyphen",
            "endash", "emdash", "ellipsis", "exclam", "question", "exclamdown", "questiondown", "bar",
            "quotesingle", "quotedbl", "grave", "acute", "quoteleft", "quoteright",
            "quotedblleft", "quotedblright", "quotesinglbase", "quotedblbase",
            "guillemetleft", "guillemetright", "guilsinglleft", "guilsinglright",
            "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
            "parenleft", "parenright", "bracketleft", "bracketright", "braceleft", "braceright",
            "slash", "backslash", "plus", "equal", "less", "greater", "asterisk",
        ),
        (1, 1),
    ),
    **dict.fromkeys(("zero", "zero.zero", "ampersand"), (2, 2)),
    "AE": (2, 1),
    "OE": (3, 1),
    "oe": (3, 2),
    "dcaron": (3, 1),
    "at": (3, 3),
}


def feature(font, kept: Iterable[str]) -> str:
    """OpenType GPOS `calt` feature code shifting each letter inside its 600-unit cell."""
    kept_set = set(kept)
    missing = (set(EXTRA_LETTERS) | set(EXTRA_CONTEXT) | TIGHT_GLYPHS) - kept_set
    assert not missing, f"smart kerning references unknown glyphs: {sorted(missing)}"

    letter_tiers: dict[str, tuple[int, int]] = {}
    free_letters: list[str] = []
    tight_letters: list[str] = []

    for name in sorted(kept_set):
        if name in EXTRA_CONTEXT:
            continue
        base: str | None = None
        if name in EXTRA_LETTERS:
            tiers = EXTRA_LETTERS[name]
        else:
            codes = font[name].unicodes
            if not codes:
                continue
            ch = chr(codes[0])
            if not unicodedata.category(ch).startswith("L"):
                continue
            base = unicodedata.normalize("NFD", ch)[0]
            if base not in LETTER_TIERS:
                continue
            tiers = LETTER_TIERS[base]
        letter_tiers[name] = tiers
        (tight_letters if base in TIGHT_BASES or name in TIGHT_GLYPHS else free_letters).append(name)

    # Backtrack looks at the left neighbour's RIGHT side; lookahead looks at the right neighbour's LEFT side.
    left_side: list[list[str]] = [[], [], [], []]
    right_side: list[list[str]] = [[], [], [], []]
    for name, (lt, rt) in {**EXTRA_CONTEXT, **letter_tiers}.items():
        left_side[lt].append(name)
        right_side[rt].append(name)

    lines = [
        f"@sk_free = [{' '.join(free_letters)}];",
        f"@sk_tight = [{' '.join(tight_letters)}];",
        *(f"@sk_l{tier} = [{' '.join(sorted(names))}];" for tier, names in enumerate(left_side)),
        *(f"@sk_r{tier} = [{' '.join(sorted(names))}];" for tier, names in enumerate(right_side)),
        "",
        "feature calt {",
        "    lookup smart_kerning {",
        "        lookupflag IgnoreMarks;",
    ]
    for target, shifts in (("@sk_free", FREE_SHIFTS), ("@sk_tight", TIGHT_SHIFTS)):
        for diff in (3, 2, 1):
            for left in range(4 - diff):
                right = left + diff
                lines.append(f"        pos @sk_r{left} {target}' @sk_l{right} <-{shifts[diff]} 0 0 0>;")
        for diff in (3, 2, 1):
            for right in range(4 - diff):
                left = right + diff
                lines.append(f"        pos @sk_r{left} {target}' @sk_l{right} <{shifts[diff]} 0 0 0>;")
    lines += [
        "    } smart_kerning;",
        "} calt;",
    ]
    return "\n".join(lines)
