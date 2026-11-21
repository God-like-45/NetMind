import logging
from typing import List, Dict, Any

from qdrant_client import QdrantClient
from qdrant_client.http.models import Distance, VectorParams, PointStruct
from sentence_transformers import SentenceTransformer
from starlette.concurrency import run_in_threadpool
import uuid

from netmind.rag.config import QDRANT_HOST, QDRANT_PORT, COLLECTION_NAME, EMBEDDING_MODEL

logger = logging.getLogger(__name__)


class KnowledgeIngestor:
    def __init__(self):
        self.qdrant = QdrantClient(host=QDRANT_HOST, port=QDRANT_PORT)
        self.embedder = SentenceTransformer(EMBEDDING_MODEL)
        self._ensure_collection()

    def _ensure_collection(self):
        collections = self.qdrant.get_collections().collections
        if not any(c.name == COLLECTION_NAME for c in collections):
            self.qdrant.create_collection(
                collection_name=COLLECTION_NAME,
                vectors_config=VectorParams(size=384, distance=Distance.COSINE),
            )

    def chunk_text(self, text: str, chunk_size: int = 500, overlap: int = 50) -> List[str]:
        """
        Character-window chunking with overlap.

        The step is guaranteed to advance: `overlap >= chunk_size` would otherwise make
        `start` non-increasing and loop forever, so it is clamped to chunk_size - 1.
        """
        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")
        overlap = max(0, min(overlap, chunk_size - 1))
        step = chunk_size - overlap

        chunks: List[str] = []
        start = 0
        while start < len(text):
            chunk = text[start : start + chunk_size]
            if chunk.strip():
                chunks.append(chunk)
            start += step
        return chunks

    def ingest_document(
        self, text: str, metadata: Dict[str, Any], allowed_roles: List[str]
    ) -> int:
        """
        Ingest a document with security rules (allowed_roles).

        Embedding is CPU-bound and blocking, so it runs in the threadpool to avoid
        stalling the event loop for every concurrent request.
        """
        chunks = self.chunk_text(text)
        if not chunks:
            return 0

        vectors = self.embedder.encode(chunks)

        points = [
            PointStruct(
                id=str(uuid.uuid4()),
                vector=vector.tolist(),
                payload={
                    "text": chunk,
                    "allowed_roles": allowed_roles,
                    **metadata,
                    "chunk_index": i,
                },
            )
            for i, (chunk, vector) in enumerate(zip(chunks, vectors))
        ]

        self.qdrant.upsert(collection_name=COLLECTION_NAME, points=points)
        logger.info(
            "Ingested document",
            extra={"chunks": len(points), "source": metadata.get("source")},
        )
        return len(points)

    async def ingest_document_async(
        self, text: str, metadata: Dict[str, Any], allowed_roles: List[str]
    ) -> int:
        """Async wrapper: keeps the event loop free while embedding runs."""
        return await run_in_threadpool(
            self.ingest_document, text, metadata, allowed_roles
        )
