"""A versioned view of files read from one authorized source root."""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
import hashlib
import os
import re
import sqlite3

import pymupdf
from pathlib import Path

from .model import compact
from .paths import PocketError, checked_path, name_key, read_regular


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def short_id(prefix: str, *parts: str) -> str:
    return prefix + digest(compact(parts).encode())[:24]


@dataclass(frozen=True)
class Passage:
    evidence_id: str
    document_id: str
    version: str
    path: str
    locator: str
    text: str


class Corpus:
    retriever = "fts5-porter-bm25-v1"
    parser = "utf8-pymupdf-1600c-180c-v1"

    def __init__(self, source: Path):
        self.source = source
        self.docs: dict[str, dict] = {}
        self.chunks: dict[str, Passage] = {}
        total = 0
        names: set[str] = set()
        if not source.is_dir():
            raise PocketError("Missing workspace/source directory")

        def walk_error(error):
            raise PocketError("Cannot inventory all source files") from error

        for parent, dirs, files in os.walk(source, onerror=walk_error, followlinks=False):
            dirs.sort()
            for name in sorted(dirs + files):
                rel = (Path(parent) / name).relative_to(source).as_posix()
                path = checked_path(source, rel)
                key = name_key(rel)
                if key in names or len(names) >= 512:
                    raise PocketError("Source name collision or inventory limit reached")
                names.add(key)
                if name in dirs:
                    continue
                supported = path.suffix.lower() in {".txt", ".md", ".pdf"}
                apple_double_name = name.startswith("._")
                if not supported and not apple_double_name:
                    raise PocketError(f"Unsupported document extension: {path.suffix}")
                data = read_regular(path, 8_000_000)
                total += len(data)
                if total > 32_000_000:
                    raise PocketError("Corpus exceeds size limit")
                # macOS can generate AppleDouble metadata alongside documents on exFAT.
                if apple_double_name and data.startswith(b"\x00\x05\x16\x07"):
                    continue
                if not supported:
                    raise PocketError(f"Unsupported document extension: {path.suffix}")
                self.add(rel, data)
        self.revision = digest(compact([self.parser, sorted((k, d["version"]) for k,d in self.docs.items())]).encode())
        self.index = sqlite3.connect(":memory:")
        self.index.execute("CREATE VIRTUAL TABLE passages USING fts5(eid UNINDEXED, doc UNINDEXED, text, tokenize='porter unicode61')")
        self.index.executemany("INSERT INTO passages VALUES(?,?,?)",
                               [(p.evidence_id, p.document_id, p.text) for p in self.chunks.values()])
        self.index.commit()

    def close(self):
        self.index.close()

    def verify(self, document_id: str):
        doc = self.docs[document_id]
        data = read_regular(checked_path(self.source, doc["path"]), 8_000_000)
        if digest(data) != doc["version"]:
            raise PocketError("Source changed during use; resume to revalidate")

    def add(self, rel: str, data: bytes) -> None:
        doc_id, version = short_id("d", rel), digest(data)
        count = 0

        def split(text: str, page: int | None = None):
            nonlocal count
            if not text.strip():
                raise PocketError("Empty or image-only input; text extraction is required")
            if len(text) > 2_000_000:
                raise PocketError("Extracted text exceeds page/document limit")
            starts = [0, *(m.end() for m in re.finditer("\n", text))]
            start = 0
            while start < len(text):
                end = min(len(text), start + 1600)
                if end < len(text):
                    boundary = text.rfind("\n", start + 800, end)
                    if boundary >= 0:
                        end = boundary + 1
                excerpt = text[start:end]
                first, last = bisect_right(starts, start), bisect_right(starts, end-1)
                loc = (f"P{page}:" if page else "") + f"L{first}-L{last}"
                eid = short_id("e", self.parser, doc_id, version, loc, str(start), excerpt)
                self.chunks[eid] = Passage(eid, doc_id, version, rel, loc, excerpt)
                count += 1
                if len(self.chunks) > 8192:
                    raise PocketError("Corpus chunk limit reached")
                if end == len(text):
                    break
                start = end - 180

        pages = None
        if rel.lower().endswith(".pdf"):
            try:
                with pymupdf.open(stream=data, filetype="pdf") as pdf:
                    pages = len(pdf)
                    if pdf.needs_pass or not 1 <= pages <= 256:
                        raise PocketError("Encrypted, empty or oversized PDF")
                    for i in range(pages):
                        split(pdf[i].get_text("text"), i + 1)
            except (RuntimeError, ValueError) as exc:
                raise PocketError("Unreadable text PDF") from exc
        else:
            try:
                text = data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
            except UnicodeDecodeError as exc:
                raise PocketError("Expected a UTF-8 text document") from exc
            split(text)
        self.docs[doc_id] = {"document_id": doc_id, "path": rel, "version": version, "bytes": len(data),
                             "chunks":count, "pages":pages, "parser":self.parser}

    def select(self, query: str, top_k: int, document_id: str | None) -> list[Passage]:
        if document_id is not None and document_id not in self.docs:
            raise PocketError("Unknown document ID")
        words = list(dict.fromkeys(re.findall(r"[^\W_]+", query.casefold())))[:24]
        if not words:
            raise PocketError("Query contains no searchable words")
        match = " OR ".join(f'"{w}"' for w in words)
        rows = self.index.execute(
            "SELECT eid FROM passages WHERE passages MATCH ? AND (? IS NULL OR doc=?) ORDER BY bm25(passages),eid LIMIT ?",
            (match, document_id, document_id, top_k))
        return [self.chunks[r[0]] for r in rows]
