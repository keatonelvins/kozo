"""What Kozo types, and what that keeps of Paper Mono's glyphs and features."""
from io import StringIO

from fontTools.feaLib import ast
from fontTools.feaLib.parser import Parser

KEYCAPS = (
    0x21A9, 0x21AA, 0x21B5, 0x21B9, 0x21E4, 0x21E5, 0x21E7, 0x21EA,  # ↩ ↪ ↵ ↹ ⇤ ⇥ ⇧ ⇪
    0x2303, 0x2318, 0x2325, 0x2326, 0x2327, 0x232B, 0x238B, 0x23CE,  # ⌃ ⌘ ⌥ ⌦ ⌧ ⌫ ⎋ ⏎
)

CHARACTERS = (
    range(0x0020, 0x007F),  # ASCII
    range(0x00A0, 0x0180),  # Latin-1 and Latin Extended-A
    (0x0218, 0x0219, 0x021A, 0x021B, 0x0237, 0x03A9, 0x03BB, 0x03BC, 0x03C0, 0x1E9E),  # Ș ș Ț ț ȷ Ω λ μ π ẞ
    range(0x1E80, 0x1E86),  # Ẁ ẁ Ẃ ẃ Ẅ ẅ
    (0x1EF2, 0x1EF3),  # Ỳ ỳ
    range(0x02C6, 0x02DE),  # accents standing alone
    range(0x0300, 0x0370),  # accents that combine
    (0x2013, 0x2014, 0x2018, 0x2019, 0x201A, 0x201C, 0x201D, 0x201E),  # – — ‘ ’ ‚ “ ” „
    (0x2020, 0x2021, 0x2022, 0x2026, 0x2030, 0x2032, 0x2033, 0x2039, 0x203A),  # † ‡ • … ‰ ′ ″ ‹ ›
    (0x20AC, 0x2122, 0x2202, 0x2206, 0x220F, 0x2211, 0x2212, 0x221A, 0x221E, 0x222B, 0x2248, 0x2260, 0x2264, 0x2265),
    range(0x2190, 0x219A),  # ← ↑ → ↓ ↔ ↕ ↖ ↗ ↘ ↙
    KEYCAPS,
    range(0x2500, 0x2580),  # box drawing
    range(0x2580, 0x25A0),  # block elements
    (
        0x25A0, 0x25A1, 0x25AA, 0x25AB,  # ■ □ ▪ ▫
        0x25B2, 0x25B3, 0x25B4, 0x25B5,  # ▲ △ ▴ ▵
        0x25B6, 0x25B7, 0x25B8, 0x25B9,  # ▶ ▷ ▸ ▹
        0x25BC, 0x25BD, 0x25BE, 0x25BF,  # ▼ ▽ ▾ ▿
        0x25C0, 0x25C1, 0x25C2, 0x25C3,  # ◀ ◁ ◂ ◃
        0x25C6, 0x25C7, 0x25CA, 0x25CB, 0x25CF,  # ◆ ◇ ◊ ○ ●
        0x25E2, 0x25E3, 0x25E4, 0x25E5, 0x25E6,  # ◢ ◣ ◤ ◥ ◦
    ),
    (0x2713, 0x2715, 0x2717),  # ✓ ✕ ✗
    range(0x2800, 0x2900),  # Braille patterns
)
# Soft hyphen, small figures, and overlay strokes Paper Mono only draws as internal bar/slash parts.
EXCLUDED = (0x00AD, 0x00B2, 0x00B3, 0x00B9, 0x00BC, 0x00BD, 0x00BE, 0x0335, 0x0336, 0x0337, 0x0338)

# Characters Paper Mono lacks, and the glyph each is typed with, so no line leaves the grid.
STAND_INS = {
    "space": (*range(0x2000, 0x200B), 0x202F, 0x205F),
    "hyphen": (0x2010, 0x2011),
}

FEATURES = ("ccmp", "locl", "zero")  # accents that compose, language forms, and optional slashed zero
# Drop unused fi/fl decomposition and Catalan l·l ligature (turns 3 cells into 2, breaking the monospace grid).
_DROPPED_LOOKUPS = frozenset({"ccmp_latn_1", "locl_latn_3"})
_DROPPED_LANGUAGES = frozenset({"CAT "})


def keeps_codepoint(code: int) -> bool:
    if code in EXCLUDED:
        return False
    return any(code in characters for characters in (*CHARACTERS, *STAND_INS.values()))


def _strip_dropped(block: ast.FeatureBlock) -> list[ast.Statement]:
    """Filter dropped lookups and languages out of a feature block."""
    kept: list[ast.Statement] = []
    for child in block.statements:
        if isinstance(child, ast.LookupBlock) and child.name in _DROPPED_LOOKUPS:
            continue
        if isinstance(child, ast.LookupReferenceStatement) and child.lookup.name in _DROPPED_LOOKUPS:
            continue
        if isinstance(child, ast.LanguageStatement) and child.language in _DROPPED_LANGUAGES:
            continue
        kept.append(child)
    # Drop trailing or consecutive bare ScriptStatements left empty after removing lookups/languages.
    cleaned: list[ast.Statement] = []
    for child in kept:
        if isinstance(child, ast.ScriptStatement) and cleaned and isinstance(cleaned[-1], ast.ScriptStatement):
            cleaned[-1] = child
        else:
            cleaned.append(child)
    if cleaned and isinstance(cleaned[-1], ast.ScriptStatement):
        cleaned.pop()
    return cleaned


def _feature_glyphs(doc: ast.FeatureFile, glyph_names: set[str]) -> set[str]:
    """Glyph names referenced inside the kept feature blocks."""
    found: set[str] = set()

    def walk(node) -> None:
        if isinstance(node, str):
            found.add(node)
        elif isinstance(node, ast.GlyphName):
            found.add(node.glyph)
        elif isinstance(node, (ast.GlyphClass, ast.GlyphClassDefinition)):
            found.update(node.glyphSet())
        elif hasattr(node, "statements"):
            for child in node.statements:
                walk(child)
        else:
            for attr in ("glyph", "glyphs", "replacement", "replacements", "prefix", "suffix", "markFilteringSet"):
                val = getattr(node, attr, None)
                if isinstance(val, list):
                    for item in val:
                        walk(item)
                elif val is not None:
                    walk(val)

    for statement in doc.statements:
        if isinstance(statement, ast.FeatureBlock) and statement.name in FEATURES:
            for child in _strip_dropped(statement):
                walk(child)
    return found & glyph_names


def kept_glyphs(font, *, feature_doc: ast.FeatureFile | None = None) -> set[str]:
    """The glyphs Kozo types, those its kept features reach, and the parts its composites need."""
    names = set(font.keys())
    kept = {".notdef"} & names
    kept |= {glyph.name for glyph in font if any(map(keeps_codepoint, glyph.unicodes))}
    if feature_doc is not None:
        kept |= _feature_glyphs(feature_doc, names)
    elif font.features.text:
        kept |= _feature_glyphs(parse_features(font.features.text, names), names)
    parts = set(kept)
    while parts := {component.baseGlyph for name in parts for component in font[name].components} - kept:
        kept |= parts
    return kept


def add_stand_ins(font) -> None:
    """Let the glyphs in `STAND_INS` answer for their extra characters."""
    for name, codes in STAND_INS.items():
        font[name].unicodes = [*font[name].unicodes, *codes]


def prune_features(doc: ast.FeatureFile, kept: set[str]) -> str:
    """Paper Mono's feature code, keeping only `FEATURES` (minus dropped lookups/languages) and filtering classes."""
    used_classes: set[str] = set()
    kept_blocks: list[ast.FeatureBlock] = []
    for statement in doc.statements:
        if isinstance(statement, ast.FeatureBlock):
            if statement.name not in FEATURES:
                continue
            statement.statements = _strip_dropped(statement)
            kept_blocks.append(statement)
            for child in statement.statements:
                for sub in getattr(child, "statements", (child,)):
                    for attr in ("glyphs", "replacement", "prefix", "suffix", "markFilteringSet"):
                        val = getattr(sub, attr, None)
                        items = val if isinstance(val, list) else [val]
                        for item in items:
                            if isinstance(item, ast.GlyphClassName):
                                used_classes.add(item.glyphclass.name)
    out = []
    for statement in doc.statements:
        if isinstance(statement, ast.LanguageSystemStatement) and statement.language in _DROPPED_LANGUAGES:
            continue
        if isinstance(statement, ast.FeatureBlock):
            if statement in kept_blocks:
                out.append(statement)
        elif isinstance(statement, ast.GlyphClassDefinition):
            if statement.name in used_classes:
                statement.glyphs = ast.GlyphClass([g for g in statement.glyphSet() if g in kept])
                out.append(statement)
        else:
            out.append(statement)
    doc.statements = out
    return doc.asFea()


def parse_features(feature_text: str, glyph_names) -> ast.FeatureFile:
    return Parser(StringIO(feature_text), glyphNames=set(glyph_names)).parse()
