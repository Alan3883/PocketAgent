"""Portable owner-selected roots and paths derived by the trusted runtime."""
from __future__ import annotations

import os
import re
import stat
import tempfile
from pathlib import Path, PurePosixPath
import unicodedata


class PocketError(Exception):
    """A recoverable input, policy, storage or configuration error."""


def checked_name(name: str) -> str:
    if (not name or name in {".", ".."} or len(name.encode("utf-8")) > 240
            or name.endswith((" ", ".")) or any(ord(c) < 32 or c in '<>:"/\\|?*' for c in name)
            or re.fullmatch(r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]",
                            name.split(".")[0].rstrip().upper())):
        raise PocketError("Unsafe or nonportable path component")
    return name


def checked_path(base: Path, rel: str) -> Path:
    parts = rel.split("/")
    if len(parts) > 24 or PurePosixPath(rel).is_absolute():
        raise PocketError("Path exceeds the portable scope")
    path = base
    reject_link(path)
    for part in parts:
        path = path / checked_name(part)
        reject_link(path)
    return path


def reject_link(path: Path) -> None:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise PocketError("Links and reparse points are outside the authorized scope")


def workspace_root(raw: Path) -> Path:
    path = raw.expanduser().absolute()
    reject_link(path)
    return path.resolve(strict=False)


def name_key(name: str) -> str:
    return unicodedata.normalize("NFC", name).casefold()


def read_regular(path: Path, limit: int) -> bytes:
    reject_link(path)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise PocketError("Expected a bounded regular file")
        data = stream.read(limit + 1)
        if len(data) > limit or len(data) != info.st_size:
            raise PocketError("File size changed or exceeded the read limit")
        return data

def probe_create_only(folder: Path) -> bool:
    """Probe exclusive creation in an internal scratch directory on this filesystem."""
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        probe = Path(temp)/"exclusive"
        with probe.open("xb") as stream:
            stream.write(b"original")
        try:
            with probe.open("xb"):
                pass
        except FileExistsError:
            return probe.read_bytes()==b"original"
        return False
