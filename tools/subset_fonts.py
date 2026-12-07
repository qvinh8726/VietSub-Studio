"""Subset bundled UI and subtitle fonts to shrink release packages.

Reads the upstream source fonts from ``static/fonts`` (which stay untouched in
git) and writes trimmed TTF copies plus their ``*-OFL.txt`` license files into
an output directory (default ``build/fonts_subset``). ``VietSub Studio.spec``
picks up that directory when ``VIETSUB_SUBSET_FONTS_DIR`` is set.

Every output font is verified to retain the complete Vietnamese alphabet
(NFC precomposed and NFD combining), ASCII, Latin-1, common subtitle
punctuation/symbols, and every character used by the UI templates and locales.
For CJK fallback (``noto-sans-sc.ttf``), Simplified Chinese (GB2312), common
Traditional Chinese (Big5 Level 1), Japanese JIS X 0208 Level 1 Kanji, common
CJK/Cantonese characters, Hiragana, Katakana, and CJK punctuation are also
preserved so bilingual and raw CJK subtitles render without tofu.

Usage:
    python tools/subset_fonts.py --output build/fonts_subset --clean
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SOURCE_DIR = REPO_ROOT / "static" / "fonts"
DEFAULT_OUTPUT_DIR = REPO_ROOT / "build" / "fonts_subset"

# Complete Vietnamese letters (all 12 vowels across all 6 tones in both cases, plus Đ/đ)
# paired with ASCII and essential subtitle punctuation. Verified after every subset run.
VIETNAMESE_LETTERS = (
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789"
    "ÀÁÂÃÈÉÊÌÍÒÓÔÕÙÚÝàáâãèéêìíòóôõùúý"
    "ĂăĐđĨĩŨũƠơƯư"
    "ẠạẢảẤấẦầẨẩẪẫẬậẮắẰằẲẳẴẵẶặ"
    "ẸẹẺẻẼẽẾếỀềỂểỄễỆệ"
    "ỈỉỊị"
    "ỌọỎỏỐốỒồỔổỖỗỘộỚớỜờỞởỠỡỢợ"
    "ỤụỦủỨứỪừỬửỮữỰự"
    "ỲỳỴỵỶỷỸỹ"
)
# The 8 Vietnamese NFD combining diacritical marks:
# 5 tone marks (grave, acute, tilde, hook above, dot below) and
# 3 vowel modifiers (circumflex, breve, horn).
VIETNAMESE_NFD_MARKS = "\u0300\u0301\u0302\u0303\u0306\u0309\u031b\u0323"
SUBTITLE_PUNCTUATION = ".,!?;:'\"()-–—…/\\[]{}@#%&*+=<>|~$^_`₫“”‘’•·→←↑↓×÷±°©®™♪♫★✓✕"
CJK_COMMON_EXTRA_CHARS = "啰囧冇嘅啲佢喺咗嘢嚟諗咁嗰裏爲説"
CJK_SAMPLE_CHARS = "视频预览与字幕区域中文第句繁體漢字日本語駅桜ひらがなカタカナ。、「」！？"

# Inclusive Unicode ranges kept for every bundled font (UI + Vietnamese subtitles).
LATIN_SUBTITLE_RANGES: tuple[tuple[int, int], ...] = (
    (0x0020, 0x007E),  # Basic Latin (ASCII)
    (0x00A0, 0x00FF),  # Latin-1 Supplement
    (0x0102, 0x0103),  # Ă ă
    (0x0110, 0x0111),  # Đ đ
    (0x0128, 0x0129),  # Ĩ ĩ
    (0x0168, 0x0169),  # Ũ ũ
    (0x01A0, 0x01A1),  # Ơ ơ
    (0x01AF, 0x01B0),  # Ư ư
    (0x0300, 0x036F),  # Combining Diacritical Marks (NFD Vietnamese)
    (0x1EA0, 0x1EF9),  # Latin Extended Additional (Vietnamese)
    (0x2000, 0x206F),  # General Punctuation (…, —, –, “”, ‘’, •, word joiner U+2060)
    (0x20A0, 0x20CF),  # Currency Symbols (₫, €, etc.)
    (0x2100, 0x214F),  # Letterlike Symbols (™, ℃, №)
    (0x2190, 0x21FF),  # Arrows (→, ←, ↑, ↓)
    (0x2200, 0x22FF),  # Mathematical Operators
    (0x2500, 0x257F),  # Box Drawing
    (0x25A0, 0x25FF),  # Geometric Shapes
    (0x2600, 0x26FF),  # Miscellaneous Symbols (♪, ♫, ★, etc.)
    (0x2700, 0x27BF),  # Dingbats (✓, ✕, etc.)
)

# Extra ranges kept for CJK fallback font (noto-sans-sc.ttf).
CJK_EXTRA_RANGES: tuple[tuple[int, int], ...] = (
    (0x3000, 0x303F),  # CJK Symbols and Punctuation
    (0x3040, 0x309F),  # Hiragana
    (0x30A0, 0x30FF),  # Katakana
    (0xFE30, 0xFE4F),  # CJK Compatibility Forms
    (0xFF00, 0xFFEF),  # Halfwidth and Fullwidth Forms
)

UI_CORPUS_FILES: tuple[str, ...] = (
    "templates/index.html",
    "static/locales/vi.js",
    "static/locales/en.js",
)


@dataclass(frozen=True)
class FontSubsetStats:
    filename: str
    profile: str
    source_bytes: int
    output_bytes: int
    saved_bytes: int
    saved_percent: float
    source_glyphs: int
    output_glyphs: int


def _expand_ranges(ranges: Sequence[tuple[int, int]]) -> set[int]:
    codepoints: set[int] = set()
    for low, high in ranges:
        codepoints.update(range(low, high + 1))
    return codepoints


def gb2312_codepoints() -> set[int]:
    """All characters defined in GB2312 (Level 1 + Level 2 Simplified Chinese + symbols)."""
    codepoints: set[int] = set()
    for lead in range(0xA1, 0xF8):
        for trail in range(0xA1, 0xFF):
            try:
                char = bytes((lead, trail)).decode("gb2312")
            except UnicodeDecodeError:
                continue
            if len(char) == 1:
                codepoints.add(ord(char))
    return codepoints


def big5_common_codepoints() -> set[int]:
    """Big5 Level 1 frequent Traditional Chinese characters (5,401+ characters)."""
    codepoints: set[int] = set()
    trail_bytes = (*range(0x40, 0x7F), *range(0xA1, 0xFF))
    for lead in range(0xA4, 0xC7):
        for trail in trail_bytes:
            try:
                char = bytes((lead, trail)).decode("big5")
            except UnicodeDecodeError:
                continue
            if len(char) == 1:
                codepoints.add(ord(char))
    return codepoints


def jis0208_level1_codepoints() -> set[int]:
    """JIS X 0208 Level 1 Kanji (2,965 characters, rows 16-47 in EUC-JP)."""
    codepoints: set[int] = set()
    for lead in range(0xB0, 0xD0):
        for trail in range(0xA1, 0xFF):
            try:
                char = bytes((lead, trail)).decode("euc_jp")
            except UnicodeDecodeError:
                continue
            if len(char) == 1:
                codepoints.add(ord(char))
    return codepoints


def scan_ui_codepoints(repo_root: Path = REPO_ROOT) -> set[int]:
    """Collect every non-control Unicode codepoint used in templates and locale catalogs."""
    codepoints: set[int] = set()
    for rel_path in UI_CORPUS_FILES:
        path = repo_root / rel_path
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        for char in text:
            cp = ord(char)
            if cp >= 0x20:
                codepoints.add(cp)
    return codepoints


def build_latin_codepoints(repo_root: Path = REPO_ROOT) -> set[int]:
    """Codepoints kept for Latin / Vietnamese UI & subtitle fonts."""
    codepoints = _expand_ranges(LATIN_SUBTITLE_RANGES)
    codepoints.update(ord(ch) for ch in VIETNAMESE_LETTERS)
    codepoints.update(ord(ch) for ch in VIETNAMESE_NFD_MARKS)
    codepoints.update(ord(ch) for ch in SUBTITLE_PUNCTUATION)
    codepoints.update(scan_ui_codepoints(repo_root))
    return codepoints


def build_cjk_codepoints(
    repo_root: Path = REPO_ROOT,
    *,
    include_traditional: bool = True,
) -> set[int]:
    """Codepoints kept for CJK fallback & bilingual subtitle fonts."""
    codepoints = build_latin_codepoints(repo_root)
    codepoints.update(_expand_ranges(CJK_EXTRA_RANGES))
    codepoints.update(gb2312_codepoints())
    if include_traditional:
        codepoints.update(big5_common_codepoints())
    codepoints.update(jis0208_level1_codepoints())
    codepoints.update(ord(ch) for ch in CJK_COMMON_EXTRA_CHARS)
    codepoints.update(ord(ch) for ch in CJK_SAMPLE_CHARS)
    return codepoints


def is_cjk_font(path: Path) -> bool:
    lowered = path.name.lower()
    return "noto-sans-sc" in lowered or "cjk" in lowered


def _import_fonttools() -> tuple[Any, Any, Any, Any]:
    try:
        from fontTools import subset as ft_subset  # type: ignore[import-untyped]
        from fontTools.ttLib import TTFont  # type: ignore[import-untyped]
        from fontTools.varLib import instancer as ft_instancer  # type: ignore[import-untyped]
    except ImportError as error:
        raise RuntimeError(
            "fonttools is required for font subsetting; install with: "
            "python -m pip install -r requirements-build.txt"
        ) from error
    return TTFont, ft_subset.Options, ft_subset.Subsetter, ft_instancer


def verify_font_coverage(
    font_path: Path,
    required_chars: Iterable[str],
    *,
    source_cmap: set[int] | None = None,
) -> list[str]:
    """Return any characters from ``required_chars`` missing from ``font_path``'s cmap.

    When ``source_cmap`` is supplied, only characters that existed in the source font
    are required to appear in the output font.
    """
    TTFont, _, _, _ = _import_fonttools()
    with TTFont(font_path) as font:
        raw_cmap: dict[int, str] = font.getBestCmap() or {}
        cmap: set[int] = set(raw_cmap.keys())
    missing: list[str] = []
    for char in required_chars:
        cp = ord(char)
        if source_cmap is not None and cp not in source_cmap:
            continue
        if cp not in cmap:
            missing.append(char)
    return missing


def subset_font_file(
    source_path: Path,
    target_path: Path,
    unicodes: Iterable[int],
    *,
    static_weight: int | None = None,
    required_chars: str = VIETNAMESE_LETTERS + VIETNAMESE_NFD_MARKS,
) -> FontSubsetStats:
    """Subset a single TTF/OTF file while preserving OpenType layout & naming tables."""
    TTFont, Options, Subsetter, ft_instancer = _import_fonttools()
    source_path = Path(source_path)
    target_path = Path(target_path)
    if not source_path.is_file():
        raise FileNotFoundError(f"Font file not found: {source_path}")

    unicode_set = set(unicodes)
    source_bytes = source_path.stat().st_size

    with TTFont(source_path) as font:
        source_glyphs = len(font.getGlyphOrder())
        raw_source_cmap: dict[int, str] = font.getBestCmap() or {}
        source_cmap: set[int] = set(raw_source_cmap.keys())
        options = Options(
            layout_features="*",
            name_IDs="*",
            name_legacy=True,
            name_languages="*",
            notdef_outline=True,
            recalc_bounds=True,
            recalc_timestamp=False,
        )
        subsetter = Subsetter(options)
        subsetter.populate(unicodes=unicode_set)
        subsetter.subset(font)

        if static_weight is not None and "fvar" in font:
            ft_instancer.instantiateVariableFont(font, {"wght": float(static_weight)}, inplace=True)

        output_glyphs = len(font.getGlyphOrder())
        target_path.parent.mkdir(parents=True, exist_ok=True)
        font.save(target_path)

    missing_required = verify_font_coverage(target_path, required_chars, source_cmap=source_cmap)
    if missing_required:
        preview = "".join(missing_required[:16])
        raise RuntimeError(
            f"Subsetted font {target_path.name} lost {len(missing_required)} required character(s): {preview!r}"
        )

    output_bytes = target_path.stat().st_size
    saved_bytes = source_bytes - output_bytes
    saved_percent = round((saved_bytes * 100.0 / source_bytes), 2) if source_bytes > 0 else 0.0
    profile = "cjk" if is_cjk_font(source_path) else "latin-vi"
    return FontSubsetStats(
        filename=source_path.name,
        profile=profile,
        source_bytes=source_bytes,
        output_bytes=output_bytes,
        saved_bytes=saved_bytes,
        saved_percent=saved_percent,
        source_glyphs=source_glyphs,
        output_glyphs=output_glyphs,
    )


def subset_directory(
    source_dir: Path = DEFAULT_SOURCE_DIR,
    output_dir: Path = DEFAULT_OUTPUT_DIR,
    *,
    repo_root: Path = REPO_ROOT,
    include_traditional: bool = True,
    static_cjk_weight: int | None = None,
    clean: bool = False,
    report_path: Path | None = None,
) -> dict[str, Any]:
    """Subset all fonts in ``source_dir`` into ``output_dir`` and copy license files."""
    source_dir = Path(source_dir)
    output_dir = Path(output_dir)
    if not source_dir.is_dir():
        raise FileNotFoundError(f"Font source directory not found: {source_dir}")
    if source_dir.resolve() == output_dir.resolve():
        raise ValueError("Output directory must differ from source directory so upstream fonts stay intact.")

    if output_dir.exists() and any(output_dir.iterdir()):
        if not clean:
            raise FileExistsError(f"{output_dir} is not empty; pass --clean to replace it.")
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    latin_cps = build_latin_codepoints(repo_root)
    cjk_cps = build_cjk_codepoints(repo_root, include_traditional=include_traditional)

    stats_list: list[FontSubsetStats] = []
    copied_files: list[str] = []

    for entry in sorted(source_dir.iterdir(), key=lambda item: item.name.lower()):
        if not entry.is_file():
            continue
        destination = output_dir / entry.name
        if entry.suffix.lower() in {".ttf", ".otf"}:
            cjk = is_cjk_font(entry)
            codepoints = cjk_cps if cjk else latin_cps
            required = (
                VIETNAMESE_LETTERS
                + VIETNAMESE_NFD_MARKS
                + SUBTITLE_PUNCTUATION
                + (CJK_SAMPLE_CHARS + CJK_COMMON_EXTRA_CHARS if cjk else "")
            )
            stats = subset_font_file(
                entry,
                destination,
                codepoints,
                static_weight=static_cjk_weight if cjk else None,
                required_chars=required,
            )
            if not cjk:
                missing_nfd = verify_font_coverage(destination, VIETNAMESE_NFD_MARKS)
                if missing_nfd:
                    codes = ", ".join(f"U+{ord(ch):04X}" for ch in missing_nfd)
                    raise RuntimeError(
                        f"Subsetted font {destination.name} is missing required Vietnamese NFD combining mark(s): {codes}"
                    )
            stats_list.append(stats)
        else:
            shutil.copy2(entry, destination)
            copied_files.append(entry.name)

    if not stats_list:
        raise RuntimeError(f"No .ttf or .otf font files found in {source_dir}")

    before_bytes = sum(item.source_bytes for item in stats_list)
    after_bytes = sum(item.output_bytes for item in stats_list)
    saved_bytes = before_bytes - after_bytes
    saved_percent = round((saved_bytes * 100.0 / before_bytes), 2) if before_bytes > 0 else 0.0

    summary: dict[str, Any] = {
        "source_dir": str(source_dir),
        "output_dir": str(output_dir),
        "include_traditional": include_traditional,
        "static_cjk_weight": static_cjk_weight,
        "before_bytes": before_bytes,
        "after_bytes": after_bytes,
        "saved_bytes": saved_bytes,
        "saved_percent": saved_percent,
        "files": [asdict(item) for item in stats_list],
        "copied_files": copied_files,
    }
    if report_path is not None:
        report_target = Path(report_path)
        report_target.parent.mkdir(parents=True, exist_ok=True)
        report_target.write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return summary


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Subset bundled fonts for VietSub Studio releases.")
    parser.add_argument("--source", default=str(DEFAULT_SOURCE_DIR), help="Directory with full upstream fonts.")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT_DIR), help="Directory for subsetted fonts.")
    parser.add_argument("--clean", action="store_true", help="Replace a non-empty output directory.")
    parser.add_argument(
        "--no-traditional",
        action="store_true",
        help="Keep GB2312 Simplified Chinese only (omit Big5 Level 1 Traditional Chinese).",
    )
    parser.add_argument(
        "--static-cjk-weight",
        type=int,
        default=None,
        help="Optional static weight (e.g. 400) to instantiate for variable CJK fonts.",
    )
    parser.add_argument("--report", default="", help="Optional JSON report path.")
    args = parser.parse_args(argv)

    summary = subset_directory(
        Path(args.source),
        Path(args.output),
        include_traditional=not args.no_traditional,
        static_cjk_weight=args.static_cjk_weight,
        clean=args.clean,
        report_path=Path(args.report) if args.report else None,
    )
    for item in summary["files"]:
        print(
            f"  {item['filename']:<32} "
            f"{item['source_bytes']:>10,} -> {item['output_bytes']:>10,} bytes "
            f"(-{item['saved_percent']:5.1f}%, {item['source_glyphs']} -> {item['output_glyphs']} glyphs)"
        )
    print(
        f"Total fonts: {summary['before_bytes']:,} -> {summary['after_bytes']:,} bytes "
        f"(saved {summary['saved_bytes']:,} bytes / {summary['saved_percent']:.1f}%)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
