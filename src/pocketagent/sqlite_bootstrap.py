"""Prepare empty SQLite files on macOS before opening a durable connection."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import sys

from .paths import PocketError, checked_path


def prepare_database(path: Path) -> None:
    """Seed a new file under the caller's owner lock. Leave existing databases alone."""
    if sys.platform != "darwin" or path.exists():
        return
    for suffix in ("-journal", "-wal", "-shm"):
        if checked_path(path.parent, path.name + suffix).exists():
            raise PocketError("Missing SQLite database with remaining journal files")

    # macOS exFAT can change a file's inode when its first blocks are allocated.
    # Persist a valid empty page before SQLite records the file's identity.
    with closing(sqlite3.connect(":memory:")) as seed:
        seed.execute("VACUUM")
        image = seed.serialize()
    with path.open("xb") as stream:
        stream.write(image)
        stream.flush()
        os.fsync(stream.fileno())
