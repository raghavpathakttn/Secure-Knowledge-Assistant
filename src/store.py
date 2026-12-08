"""Vector store + retrieval with server-side team filtering and reranking.

* Embeddings: BGE-small-en-v1.5 (local, ONNX via fastembed).
* Reranker: BGE-reranker-base cross-encoder (local, ONNX via fastembed).
* Store: Chroma persistent collection with cosine distance.

Access control is a metadata filter on every query (``team`` in the caller's
allowed set and ``status == current``) - it cannot be bypassed by phrasing
the question differently.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from .config import Settings, get_settings
from .ingest import Chunk
from .security import GENERIC_NOT_FOUND, allowed_doc_teams

COLLECTION_NAME = "knowledge_sections"


@dataclass
class RetrievedChunk:
    chunk_id: str
    text: str
    doc_id: str
    title: str
    section: str
    section_path: str
    version: str
    date: str
    team: str
    distance: float
    rerank_score: float

    def citation(self) -> dict:
        return {
            "doc_id": self.doc_id,
            "title": self.title,
            "document": self.title,
            "section": self.section,
            "version": self.version,
            "date": self.date,
        }

    def snippet(self, limit: int = 320) -> str:
        text = self.text.replace("\n", " ").strip()
        return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _team_filter(team: str) -> dict:
    return {
        "$and": [
            {"team": {"$in": allowed_doc_teams(team)}},
            {"status": {"$eq": "current"}},
        ]
    }


class KnowledgeStore:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()
        os.environ.setdefault("FASTEMBED_CACHE_PATH", str(self.settings.model_cache_dir))

        import chromadb
        from fastembed import TextEmbedding
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self.settings.chroma_dir.mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(path=str(self.settings.chroma_dir))
        self._collection = self._client.get_or_create_collection(
            name=COLLECTION_NAME,
            metadata={"hnsw:space": "cosine"},
        )
        self._embedder = TextEmbedding(model_name=self.settings.embedding_model)
        self._reranker = TextCrossEncoder(model_name=self.settings.reranker_model)

    # ------------------------------------------------------------------ index
    def reset(self) -> None:
        self._client.delete_collection(COLLECTION_NAME)
        self._collection = self._client.get_or_create_collection(
            name=COLLECTION_NAME,
            metadata={"hnsw:space": "cosine"},
        )

    def count(self) -> int:
        return self._collection.count()

    def add_chunks(self, chunks: list[Chunk]) -> None:
        if not chunks:
            return
        embeddings = [vec.tolist() for vec in self._embedder.embed([c.text for c in chunks])]
        self._collection.add(
            ids=[c.chunk_id for c in chunks],
            embeddings=embeddings,
            documents=[c.text for c in chunks],
            metadatas=[c.chroma_metadata() for c in chunks],
        )

    # --------------------------------------------------------------- retrieval
    def search(
        self,
        query: str,
        team: str,
        top_k: int | None = None,
        candidate_k: int | None = None,
    ) -> list[RetrievedChunk]:
        """Semantic search restricted to ``team`` + reranked by cross-encoder."""
        top_k = top_k or self.settings.top_k
        candidate_k = candidate_k or self.settings.candidate_k

        query_vec = list(self._embedder.embed([query]))[0].tolist()
        result = self._collection.query(
            query_embeddings=[query_vec],
            n_results=min(candidate_k, max(self.count(), 1)),
            where=_team_filter(team),
            include=["documents", "metadatas", "distances"],
        )
        ids = result.get("ids", [[]])[0]
        if not ids:
            return []

        documents = result["documents"][0]
        metadatas = result["metadatas"][0]
        distances = result["distances"][0]

        scores = list(self._reranker.rerank(query, documents))
        ranked = sorted(
            zip(ids, documents, metadatas, distances, scores),
            key=lambda item: item[4],
            reverse=True,
        )
        chunks = [
            RetrievedChunk(
                chunk_id=chunk_id,
                text=document,
                doc_id=metadata["doc_id"],
                title=metadata["title"],
                section=metadata["section"],
                section_path=metadata["section_path"],
                version=metadata["version"],
                date=metadata["date"],
                team=metadata["team"],
                distance=float(distance),
                rerank_score=float(score),
            )
            for chunk_id, document, metadata, distance, score in ranked[:top_k]
        ]
        return chunks

    # --------------------------------------------------------------- documents
    def get_document(self, doc_id: str, team: str) -> dict | None:
        """Return a full document (grouped sections) if visible to ``team``.

        Returns None both for documents that do not exist and for documents
        the team may not see - callers must not distinguish the two.
        """
        result = self._collection.get(
            where={
                "$and": [
                    {"doc_id": {"$eq": doc_id}},
                    {"team": {"$in": allowed_doc_teams(team)}},
                    {"status": {"$eq": "current"}},
                ]
            },
            include=["documents", "metadatas"],
        )
        if not result["ids"]:
            return None
        sections: dict[str, dict] = {}
        meta: dict = {}
        for document, metadata in sorted(
            zip(result["documents"], result["metadatas"]),
            key=lambda item: item[1]["chunk_index"],
        ):
            meta = metadata
            entry = sections.setdefault(metadata["section"], {"section": metadata["section"], "text": []})
            entry["text"].append(document)
        return {
            "doc_id": meta["doc_id"],
            "title": meta["title"],
            "team": meta["team"],
            "date": meta["date"],
            "version": meta["version"],
            "sections": [
                {"section": item["section"], "text": "\n\n".join(item["text"])}
                for item in sections.values()
            ],
        }

    def list_sources(self, team: str) -> list[dict]:
        """List documents visible to ``team`` (metadata only, no content)."""
        result = self._collection.get(where=_team_filter(team), include=["metadatas"])
        docs: dict[str, dict] = {}
        for metadata in result["metadatas"]:
            entry = docs.setdefault(
                metadata["doc_id"],
                {
                    "doc_id": metadata["doc_id"],
                    "title": metadata["title"],
                    "team": metadata["team"],
                    "date": metadata["date"],
                    "version": metadata["version"],
                    "sections": [],
                },
            )
            if metadata["section"] not in entry["sections"]:
                entry["sections"].append(metadata["section"])
        return sorted(docs.values(), key=lambda item: item["doc_id"])


__all__ = ["KnowledgeStore", "RetrievedChunk", "GENERIC_NOT_FOUND"]
