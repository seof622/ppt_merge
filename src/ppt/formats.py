"""Supported source formats and the corresponding native work modes."""

from pathlib import Path

POWERPOINT_SUFFIXES = (".pptx", ".pptm")
SHOW_SUFFIXES = (".show",)
SOURCE_SUFFIXES = POWERPOINT_SUFFIXES + SHOW_SUFFIXES


def presentation_mode(path: str | Path) -> str | None:
    suffix = Path(path).suffix.lower()
    if suffix in POWERPOINT_SUFFIXES:
        return "ppt"
    if suffix in SHOW_SUFFIXES:
        return "show"
    return None
