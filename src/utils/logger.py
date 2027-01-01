"""Python logging으로 앱 로그와 COM 예외 및 HRESULT를 기록한다."""

import logging
import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class LogEntry:
    time: str
    level: str
    message: str
    detail: str


_HEADER = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d{3} "
                     r"(DEBUG|INFO|WARNING|ERROR|CRITICAL) \S+ (.*)$", re.MULTILINE)
_MAX_BYTES = 512 * 1024
_MAX_ENTRIES = 300


def recent_logs(directory: Path, mode: str) -> tuple[list[LogEntry], bool]:
    """파일 끝에서만 읽고 여러 줄의 예외 추적을 원래 메시지와 함께 반환한다."""
    path = directory / ("launcher.log" if mode == "startup" else "app.log")
    try:
        with path.open("rb") as stream:
            offset = max(0, stream.seek(0, 2) - _MAX_BYTES)
            stream.seek(offset)
            text = stream.read(_MAX_BYTES).decode("utf-8", errors="replace").replace("\r\n", "\n")
    except FileNotFoundError:
        return [], False
    if mode == "startup":
        detail = text.strip()
        return ([LogEntry("—", "ERROR", "시작 로그", detail)] if detail else []), bool(offset)
    entries = []
    end = len(text)
    for match in reversed(list(_HEADER.finditer(text))):
        timestamp, level, message = match.groups()
        if mode == "all" or level in ("WARNING", "ERROR", "CRITICAL"):
            if len(entries) == _MAX_ENTRIES:
                return entries, True
            entries.append(LogEntry(timestamp, level, message, text[match.start():end].rstrip()))
        end = match.start()
    return entries, bool(offset)


def configure_logging(log_directory: Path) -> None:
    log_directory.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=[logging.FileHandler(log_directory / "app.log", encoding="utf-8"),
                  logging.StreamHandler()],
    )
