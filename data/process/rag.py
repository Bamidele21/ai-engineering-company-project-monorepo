"""Nexova RAG knowledge-base preparation and indexing (Milestone 7, Phase 1).

This module owns the first half of the RAG pipeline. Each responsibility is a
small, replaceable function so the retrieval/generation stage in
``data/pipelines/rag.py`` can evolve independently:

* :func:`load_documents` - read the four Nexova source documents.
* :func:`chunk_documents` - split each document into self-contained semantic
  chunks (never a rule or condition cut in half).
* :func:`embed` - turn one string into a vector with the 4Geeks embeddings
  model. The same function is reused for chunks and for the user question.
* :func:`setup` - create/recreate the Qdrant collection and upsert every chunk
  with its payload.

The collection is rebuilt idempotently: point ids are deterministic
(``uuid5`` of company + source document + chunk index), so re-running
``setup()`` overwrites the same points instead of duplicating them. Pass
``recreate=True`` to drop and rebuild the collection from scratch.

Rebuild from the repository root::

    python -m data.process.rag --recreate
"""

from __future__ import annotations

import json
import os
import re
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCS_DIR = REPO_ROOT / "docs" / "company-knowledge-base"

COMPANY = "nexova"
LANGUAGE = "en"
DEFAULT_COLLECTION_NAME = "nexova_knowledge"
DEFAULT_QDRANT_URL = "http://localhost:6333"

# Semantic chunking knobs. The corpus is small and rule-based, so these only
# decide when a list item is substantial enough to stand alone.
MIN_ITEM_CHARS = 80
MIN_CHUNK_CHARS = 40
UPSERT_BATCH_SIZE = 128

# Source-of-truth corpus. The dict order also fixes the indexing order.
SOURCE_DOCUMENTS: dict[str, str] = {
    "nexova-service-lines.en.md": "service-lines",
    "nexova-pricing-model.en.md": "pricing-model",
    "nexova-hiring-process-sla.en.md": "hiring-process-sla",
    "nexova-objection-handling.en.md": "objection-handling",
}

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_LIST_ITEM_RE = re.compile(r"^(\d+[.)]|[-*+])\s+")


@dataclass(frozen=True)
class Chunk:
    """One self-contained unit of knowledge ready to embed and store."""

    company: str
    source_document: str
    section: str
    language: str
    chunk_index: int
    text: str

    @property
    def point_id(self) -> str:
        """Deterministic id so re-indexing overwrites instead of duplicating."""

        return str(
            uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"{self.company}:{self.source_document}:{self.chunk_index}",
            )
        )

    def payload(self) -> dict[str, Any]:
        return {
            "company": self.company,
            "source_document": self.source_document,
            "section": self.section,
            "language": self.language,
            "chunk_index": self.chunk_index,
            "text": self.text,
        }


@dataclass(frozen=True)
class Settings:
    api_key: str
    base_url: str
    embedding_model: str
    llm_model: str
    qdrant_url: str
    qdrant_api_key: str | None
    collection: str
    min_score: float


def _clean(value: str | None) -> str:
    if value is None:
        return ""
    return value.strip().strip('"').strip("'")


def _require(name: str) -> str:
    value = _clean(os.getenv(name))
    if not value:
        raise RuntimeError(
            f"Missing required environment variable {name}. "
            "Add it to the repository-root .env before indexing or querying."
        )
    return value


def _load_environment() -> None:
    """Load the repository-root .env once (no-op if python-dotenv is absent)."""

    try:
        from dotenv import load_dotenv
    except ImportError:  # pragma: no cover - dotenv ships with the deployment
        return

    load_dotenv(REPO_ROOT / ".env")


def get_settings() -> Settings:
    _load_environment()
    base_url = _clean(
        os.getenv("4GEEKS_BASE_URL") or "https://llm.4geeks.ai"
    )
    try:
        min_score = float(_clean(os.getenv("RAG_MIN_SCORE")) or "0.35")
    except ValueError as error:
        raise RuntimeError("RAG_MIN_SCORE must be a number") from error

    return Settings(
        api_key=_require("4GEEKS_API_KEY"),
        base_url=base_url.rstrip("/"),
        embedding_model=_require("4GEEKS_EMBEDDING_MODEL"),
        llm_model=_require("4GEEKS_LLM"),
        qdrant_url=_clean(os.getenv("QDRANT_URL")) or DEFAULT_QDRANT_URL,
        qdrant_api_key=_clean(os.getenv("QDRANT_API_KEY")) or None,
        collection=_clean(os.getenv("RAG_COLLECTION"))
        or DEFAULT_COLLECTION_NAME,
        min_score=min_score,
    )


def _openai_base_url(base_url: str) -> str:
    """The 4Geeks gateway is a LiteLLM proxy: OpenAI SDK needs the /v1 path."""

    if base_url.endswith("/v1"):
        return base_url
    return f"{base_url}/v1"


def _openai_client() -> Any:
    from openai import OpenAI

    settings = get_settings()
    return OpenAI(
        api_key=settings.api_key,
        base_url=_openai_base_url(settings.base_url),
    )


def embed(text: str) -> list[float]:
    """Embed one string with the dedicated 4Geeks embeddings model.

    The exact same function is used at index time (for chunks) and at query
    time (for the user question), which keeps the vector space consistent.
    """

    cleaned = (text or "").strip()
    if not cleaned:
        raise ValueError("embed() received empty text")

    settings = get_settings()
    response = _openai_client().embeddings.create(
        model=settings.embedding_model,
        input=cleaned,
    )
    if not response.data or not response.data[0].embedding:
        raise RuntimeError("Embeddings model returned no vector")

    vector = [float(value) for value in response.data[0].embedding]
    if not vector:
        raise RuntimeError("Embeddings model returned an empty vector")
    return vector


def load_documents(docs_dir: Path | None = None) -> dict[str, str]:
    """Read the corpus, keyed by the BRIEFING ``source_document`` slug."""

    base = docs_dir or DOCS_DIR
    documents: dict[str, str] = {}
    missing: list[str] = []

    for filename, source_document in SOURCE_DOCUMENTS.items():
        path = base / filename
        if not path.is_file():
            missing.append(str(path))
            continue
        text = path.read_text(encoding="utf-8").strip()
        if not text:
            missing.append(f"{path} (empty)")
            continue
        documents[source_document] = text

    if missing:
        raise FileNotFoundError(
            "Knowledge-base source documents are missing or empty: "
            + ", ".join(missing)
        )
    return documents


def _split_blocks(body: str) -> list[str]:
    blocks = re.split(r"\n\s*\n", body)
    return [block.strip() for block in blocks if block.strip()]


def _is_list_block(block: str) -> bool:
    return bool(_LIST_ITEM_RE.match(block.strip()))


def _merge_labeled_lists(blocks: Sequence[str]) -> list[str]:
    """Attach a ``Label:`` block to the list block that follows it.

    In the SLA document the introductory ``Committed delivery times by search
    type:`` line is its own blank-line block before a bullet list; merging keeps
    the list's condition attached to the list itself.
    """

    merged: list[str] = []
    index = 0
    while index < len(blocks):
        current = blocks[index]
        if (
            current.rstrip().endswith(":")
            and index + 1 < len(blocks)
            and _is_list_block(blocks[index + 1])
        ):
            merged.append(f"{current}\n{blocks[index + 1]}".strip())
            index += 2
            continue
        merged.append(current)
        index += 1
    return merged


def _split_list_items(block: str) -> list[str]:
    """Split a multi-item list into independent items (only used when each item
    is substantial enough to be self-contained)."""

    lines = block.splitlines()
    items: list[list[str]] = []
    for line in lines:
        if _LIST_ITEM_RE.match(line.strip()) and items:
            items.append([line])
        elif _LIST_ITEM_RE.match(line.strip()):
            items.append([line])
        elif items:
            items[-1].append(line)
        else:
            items.append([line])

    return ["\n".join(item).strip() for item in items if item]


def _section_for(block: str, title: str) -> str:
    first_line = block.splitlines()[0].strip()
    if first_line.endswith(":") and len(block.splitlines()) > 1:
        return first_line.rstrip(":").strip() or title
    return title


def _format_text(title: str, section: str, body: str) -> str:
    header = title if section == title else f"{title} - {section}"
    return f"{header}\n\n{body.strip()}"


def chunk_document(source_document: str, raw_text: str) -> list[Chunk]:
    """Split one Markdown document into self-contained semantic chunks."""

    lines = raw_text.strip().splitlines()
    if not lines:
        return []

    title = source_document
    body_start = 0
    heading = _HEADING_RE.match(lines[0].strip())
    if heading:
        title = heading.group(2).strip()
        body_start = 1

    body = "\n".join(lines[body_start:]).strip()
    blocks = _merge_labeled_lists(_split_blocks(body))

    units: list[str] = []
    for block in blocks:
        if (
            _is_list_block(block)
            and not block.splitlines()[0].rstrip().endswith(":")
            and len(_split_list_items(block)) > 1
            and all(
                len(item) >= MIN_ITEM_CHARS
                for item in _split_list_items(block)
            )
        ):
            units.extend(_split_list_items(block))
        else:
            units.append(block)

    chunks: list[Chunk] = []
    for unit in units:
        if len(unit) < MIN_CHUNK_CHARS:
            continue
        section = _section_for(unit, title)
        chunks.append(
            Chunk(
                company=COMPANY,
                source_document=source_document,
                section=section,
                language=LANGUAGE,
                chunk_index=len(chunks),
                text=_format_text(title, section, unit),
            )
        )
    return chunks


def chunk_documents(documents: dict[str, str]) -> list[Chunk]:
    chunks: list[Chunk] = []
    for source_document, raw_text in documents.items():
        chunks.extend(chunk_document(source_document, raw_text))
    return chunks


def _get_client() -> Any:
    from qdrant_client import QdrantClient

    settings = get_settings()
    url = settings.qdrant_url
    if url.startswith("http://") or url.startswith("https://"):
        return QdrantClient(url=url, api_key=settings.qdrant_api_key)
    # Embedded/local mode (a filesystem path or ":memory:"): useful for offline
    # verification when the Docker daemon is unavailable.
    return QdrantClient(path=url)


def _collection_exists(client: Any, name: str) -> bool:
    exists = getattr(client, "collection_exists", None)
    if callable(exists):
        return bool(exists(name))
    try:  # pragma: no cover - older qdrant-client versions
        client.get_collection(name)
        return True
    except Exception:
        return False


def _ensure_collection(
    client: Any,
    name: str,
    vector_size: int,
    *,
    recreate: bool,
) -> bool:
    from qdrant_client.models import Distance, VectorParams

    exists = _collection_exists(client, name)
    if exists and recreate:
        client.delete_collection(name)
        exists = False

    if not exists:
        client.create_collection(
            collection_name=name,
            vectors_config=VectorParams(
                size=vector_size,
                distance=Distance.COSINE,
            ),
        )
        return True
    return False


def _batched(items: Sequence[Any], size: int) -> Iterable[Sequence[Any]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def setup(
    *,
    recreate: bool = False,
    client: Any | None = None,
    docs_dir: Path | None = None,
) -> dict[str, Any]:
    """Build the Qdrant knowledge base and index every chunk.

    Idempotent for development: deterministic point ids plus ``upsert`` mean a
    second run replaces the same points. ``recreate=True`` drops the collection
    first, which is the safe way to recover from a schema/chunking change.
    """

    from qdrant_client.models import PointStruct

    documents = load_documents(docs_dir)
    chunks = chunk_documents(documents)
    if not chunks:
        raise RuntimeError("Chunking produced no chunks; refusing to index")

    qdrant = client or _get_client()
    settings = get_settings()

    vectors = [embed(chunk.text) for chunk in chunks]
    vector_size = len(vectors[0])
    if vector_size == 0:
        raise RuntimeError("Embeddings model returned an empty vector")
    if any(len(vector) != vector_size for vector in vectors):
        raise RuntimeError(
            "Embeddings model returned inconsistent vector dimensions"
        )

    created = _ensure_collection(
        qdrant,
        settings.collection,
        vector_size,
        recreate=recreate,
    )

    points = [
        PointStruct(
            id=chunk.point_id,
            vector=vector,
            payload=chunk.payload(),
        )
        for chunk, vector in zip(chunks, vectors)
    ]
    for batch in _batched(points, UPSERT_BATCH_SIZE):
        qdrant.upsert(
            collection_name=settings.collection,
            points=list(batch),
            wait=True,
        )

    chunks_per_document: dict[str, int] = {}
    for chunk in chunks:
        chunks_per_document[chunk.source_document] = (
            chunks_per_document.get(chunk.source_document, 0) + 1
        )

    return {
        "collection": settings.collection,
        "documents": len(documents),
        "chunks": len(chunks),
        "chunks_per_document": chunks_per_document,
        "vector_size": vector_size,
        "created": created,
        "recreated": recreate,
    }


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    recreate = "--recreate" in args
    summary = setup(recreate=recreate)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
