"""HTTP endpoints for managing Operator Experts ('Brains')."""

from fastapi import APIRouter, HTTPException, Depends
from typing import List

from app.auth.dependencies import require_session

from .models import Brain, BrainCreateRequest
from . import service

router = APIRouter(
    prefix="/v1/brains",
    tags=["brains"],
    # Operator personas are part of the operator's own desk state.
    dependencies=[Depends(require_session)],
)


@router.get("", response_model=List[Brain])
async def list_experts():
    """List all registered expert brains (personas)."""
    return service.list_brains()


@router.get("/{name}", response_model=Brain)
async def get_expert(name: str):
    """Retrieve an expert profile by name."""
    b = service.get_brain(name)
    if not b:
        raise HTTPException(status_code=404, detail="Expert brain not found")
    return b


@router.post("", response_model=Brain)
async def create_or_update_expert(req: BrainCreateRequest):
    """Create or update an expert profile."""
    try:
        return service.create_or_update_brain(req.name, req.angle, req.method)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.delete("/{name}")
async def delete_expert(name: str):
    """Delete an expert profile."""
    deleted = service.delete_brain(name)
    if not deleted:
        raise HTTPException(status_code=404, detail="Expert brain not found")
    return {"ok": True, "name": name, "message": "Expert profile deleted"}


mcp_router = APIRouter(tags=["mcp"], dependencies=[Depends(require_session)])


@mcp_router.post("/v1/mcp")
async def mcp_endpoint(message: dict):
    """MCP (JSON-RPC 2.0) over HTTP: the operator's experts as tools for an external agent."""
    from . import mcp

    return mcp.handle(message)
