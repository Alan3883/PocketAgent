"""Allowlisted read operations used by the teaching loop and the production graph."""
from dataclasses import asdict

from pydantic import Field

from .documents import Corpus
from .paths import PocketError
from .schemas import Action, Key, Strict, Text


class Empty(Strict):
    pass


class FilesPage(Strict):
    offset: int = Field(default=0,ge=0,le=512)
    limit: int = Field(default=12,ge=1,le=48)


class Search(Strict):
    query: Text
    top_k: int = Field(default=4, ge=1, le=10)
    document_id: Key | None = None


class Read(Strict):
    document_id: Key
    chunk: int = Field(default=1, ge=1, le=10000)


READ_TOOLS = {"list_files": FilesPage, "read_document": Read, "search_documents": Search}


def describe(registry: dict) -> dict:
    return {name: input_type.model_json_schema() for name, input_type in registry.items()}


def execute_read(corpus: Corpus, action: Action) -> dict:
    arg_type = READ_TOOLS.get(action.tool)
    if arg_type is None:
        raise PocketError("Unknown or unauthorized document tool")
    args = arg_type.model_validate(action.arguments)
    if isinstance(args, FilesPage):
        docs=list(corpus.docs.values())
        end=args.offset+args.limit
        return {"files":docs[args.offset:end], "document_count":len(docs),
                "next_offset":end if end<len(docs) else None}
    if isinstance(args, Search):
        found = corpus.select(args.query, args.top_k, args.document_id)
    else:
        if args.document_id not in corpus.docs:
            raise PocketError("Unknown document ID")
        chunks = [p for p in corpus.chunks.values() if p.document_id == args.document_id]
        if args.chunk > len(chunks):
            raise PocketError("Chunk is out of range")
        found = [chunks[args.chunk - 1]]
    for doc_id in {p.document_id for p in found}:
        corpus.verify(doc_id)
    return {"outcome": "found" if found else "empty", "passages": [asdict(p) for p in found],
            "corpus_revision": corpus.revision}
