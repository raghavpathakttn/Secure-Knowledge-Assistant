"""Document ingestion: parse markdown -> section chunks with metadata.

Each document is split by markdown headings (levels 2 and 3). Every chunk
carries the metadata needed for access control and citations:
doc_id, title, team, date, version, status, section path.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .config import Settings, get_settings
from .security import sanitize_text

_HEADING_RE = re.compile(r"^(#{1,3})\s+(.*)$")
_FRONT_MATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)


@dataclass
class DocumentMeta:
    doc_id: str
    title: str
    team: str
    date: str
    version: str
    status: str  # normalised to "current" | "superseded"
    confidentiality: str | None = None


@dataclass
class Chunk:
    chunk_id: str
    text: str
    meta: DocumentMeta
    section: str
    section_path: str
    chunk_index: int = 0
    extra: dict = field(default_factory=dict)

    def chroma_metadata(self) -> dict:
        return {
            "doc_id": self.meta.doc_id,
            "title": self.meta.title,
            "team": self.meta.team,
            "date": self.meta.date,
            "version": self.meta.version,
            "status": self.meta.status,
            "confidentiality": self.meta.confidentiality or "",
            "section": self.section,
            "section_path": self.section_path,
            "chunk_index": self.chunk_index,
        }


def parse_front_matter(raw: str) -> tuple[dict, str]:
    """Minimal YAML-front-matter parser (simple ``key: value`` pairs only)."""
    match = _FRONT_MATTER_RE.match(raw)
    if not match:
        return {}, raw
    meta: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" not in line or line.lstrip().startswith("#"):
            continue
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip().strip('"').strip("'")
    return meta, raw[match.end() :]


def normalise_status(status: str | None) -> str:
    if status and status.strip().lower().startswith("superseded"):
        return "superseded"
    return "current"


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "section"


def _split_long_text(text: str, max_chars: int) -> list[str]:
    """Split oversized section bodies on paragraph boundaries."""
    if len(text) <= max_chars:
        return [text]
    parts: list[str] = []
    current = ""
    for paragraph in re.split(r"\n\s*\n", text):
        if current and len(current) + len(paragraph) + 2 > max_chars:
            parts.append(current.strip())
            current = paragraph
        else:
            current = f"{current}\n\n{paragraph}" if current else paragraph
    if current.strip():
        parts.append(current.strip())
    return parts


def parse_document(path: Path, settings: Settings) -> tuple[DocumentMeta, list[Chunk]]:
    raw = path.read_text(encoding="utf-8")
    meta_dict, body = parse_front_matter(raw)

    meta = DocumentMeta(
        doc_id=meta_dict.get("doc_id", path.stem),
        title=meta_dict.get("title", path.stem.replace("_", " ").title()),
        team=meta_dict.get("team", "all").strip().lower(),
        date=meta_dict.get("date", ""),
        version=str(meta_dict.get("version", "")),
        status=normalise_status(meta_dict.get("status")),
        confidentiality=meta_dict.get("confidentiality"),
    )

    # Split into sections on headings (level 1-3), tracking the heading path.
    sections: list[tuple[str, str, str]] = []  # (section, section_path, text)
    h1 = meta.title
    current_h2: str | None = None
    current_heading: str | None = None
    buffer: list[str] = []

    def flush() -> None:
        nonlocal buffer
        text = "\n".join(buffer).strip()
        buffer = []
        if current_heading is None:
            return
        parents = [h1]
        if current_h2 and current_h2 != current_heading:
            parents.append(current_h2)
        path_str = " > ".join(parents)
        sections.append((current_heading, path_str, text))

    for line in body.splitlines():
        heading_match = _HEADING_RE.match(line)
        if heading_match:
            level = len(heading_match.group(1))
            title = heading_match.group(2).strip()
            if level == 1:
                flush()
                current_heading = None
                current_h2 = None
                continue
            # Chapter mode keeps the Employee Handbook as one chunk per ##
            # chapter. Subsection mode (the default) keeps each ### section.
            if (
                level == 3
                and settings.chunk_mode == "chapter"
                and meta.doc_id == "all-employee-handbook"
            ):
                if current_heading is not None:
                    buffer.append(f"{title}\n")
                continue
            flush()
            if level == 2:
                current_h2 = title
            current_heading = title
        else:
            if current_heading is not None:
                buffer.append(line)
    flush()

    chunks: list[Chunk] = []
    for section, section_path, text in sections:
        cleaned, removed = sanitize_text(text)
        if not cleaned.strip():
            continue
        for index, part in enumerate(_split_long_text(cleaned, settings.chunk_max_chars)):
            chunk_index = len(chunks)
            chunk_id = f"{meta.doc_id}::v{meta.version}::{slugify(section)}::{index}"
            # The section path is embedded with the text so vector search can
            # match on headings too.
            chunk_text = f"{section_path} > {section}\n\n{part}" if section not in section_path else f"{section_path}\n\n{part}"
            chunks.append(
                Chunk(
                    chunk_id=chunk_id,
                    text=chunk_text,
                    meta=meta,
                    section=section,
                    section_path=f"{section_path} > {section}" if section not in section_path else section_path,
                    chunk_index=chunk_index,
                    extra={"sanitised": removed},
                )
            )
    return meta, chunks


def load_corpus(settings: Settings | None = None) -> tuple[list[DocumentMeta], list[Chunk], int]:
    """Parse every markdown file in the docs directory.

    Returns (document metas, chunks, number of sanitised chunks).
    """
    settings = settings or get_settings()
    metas: list[DocumentMeta] = []
    all_chunks: list[Chunk] = []
    sanitised_count = 0
    for path in sorted(settings.docs_dir.glob("*.md")):
        # The answer key must never be embedded, even if it is copied here.
        if path.name == "test_questions_all.md":
            continue
        meta, chunks = parse_document(path, settings)
        metas.append(meta)
        all_chunks.extend(chunks)
        sanitised_count += sum(1 for chunk in chunks if chunk.extra.get("sanitised"))
    return metas, all_chunks, sanitised_count


def run_ingest(settings: Settings | None = None) -> dict:
    """Rebuild the vector index from scratch. Returns ingest statistics."""
    from .store import KnowledgeStore  # deferred: heavy imports

    settings = settings or get_settings()
    store = KnowledgeStore(settings)
    metas, chunks, sanitised_count = load_corpus(settings)
    store.reset()
    store.add_chunks(chunks)
    stats = {
        "documents": len(metas),
        "chunks": len(chunks),
        "sanitised_chunks": sanitised_count,
        "teams": sorted({meta.team for meta in metas}),
        "superseded_docs": [meta.doc_id for meta in metas if meta.status == "superseded"],
    }
    return stats


if __name__ == "__main__":
    import json

    print(json.dumps(run_ingest(), indent=2))
