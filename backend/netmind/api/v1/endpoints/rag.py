"""
RAG endpoints.

Security fix: `user_roles` used to be supplied in the request body, so any caller could
ask for `["admin"]` and read restricted postmortems. Roles are now derived from the
authenticated principal (JWT -> DB user -> role mapping) or from an authenticated
internal service, and the body can no longer influence the filter.
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from netmind.api.dependencies import Principal, get_principal, rag_roles_for
from netmind.rag.generator import KnowledgeGenerator
from netmind.rag.ingest import KnowledgeIngestor
from netmind.rag.retriever import KnowledgeRetriever

router = APIRouter()
ingestor = None
retriever = None
generator = None


def get_ingestor():
    global ingestor
    if not ingestor:
        ingestor = KnowledgeIngestor()
    return ingestor


def get_retriever():
    global retriever
    if not retriever:
        retriever = KnowledgeRetriever()
    return retriever


def get_generator():
    global generator
    if not generator:
        generator = KnowledgeGenerator()
    return generator


class IngestRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=200_000)
    metadata: dict = Field(default_factory=dict)
    allowed_roles: list[str] = Field(
        default_factory=lambda: ["viewer"],
        description="Document roles permitted to retrieve this content",
    )


class QueryRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=4_000)
    top_k: int = Field(default=5, ge=1, le=20)


@router.post("/ingest")
async def ingest_document(req: IngestRequest, principal: Principal = Depends(get_principal)):
    """
    Ingest a document. Requires an authenticated caller.

    Only admin-class callers may create admin/engineer-restricted documents; anything
    else is normalised to `viewer` so a caller cannot mint a document above their own
    clearance (which would otherwise let them probe for other teams' content).
    """
    roles = req.allowed_roles
    if not principal.is_service:
        caller_roles = set(rag_roles_for(principal.user))
        if not set(roles).issubset(caller_roles):
            roles = sorted(caller_roles)

    i = get_ingestor()
    # Embedding is CPU-bound; the async wrapper keeps it off the event loop.
    chunks = await i.ingest_document_async(req.text, req.metadata, roles)
    return {"status": "success", "chunks_ingested": chunks, "allowed_roles": roles}


@router.post("/query")
async def query_knowledge(req: QueryRequest, principal: Principal = Depends(get_principal)):
    """Retrieve authorised context and answer from it."""
    r = get_retriever()
    g = get_generator()

    user_roles = (
        rag_roles_for(principal.user)
        if not principal.is_service
        else [
            "admin",
            "engineer",
            "viewer",
        ]
    )

    # 1. Retrieve context (RBAC applied inside the vector search)
    results = r.retrieve(req.query, user_roles, req.top_k)

    # 2. Generate answer grounded in that context
    gen_result = await g.generate_answer(req.query, results)

    return {
        "status": "success",
        "retrieved_documents": results,
        "answer": gen_result["answer"],
        "citations": gen_result["citations"],
        "model": gen_result["model"],
        "fallback_active": gen_result.get("fallback_active", False),
        "effective_roles": user_roles,
    }
