"""FastAPI routes for durable agentic evidence runtime state."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .contracts import AssertionState, DecisionAction, ReviewState
from .persistence import EvidenceRuntimeRepository
from .provenance import utc_now_iso
from .security import require_review_decision_role


class ReviewResolutionRequest(BaseModel):
    action: DecisionAction
    reason: Optional[str] = None
    properties: Dict[str, Any] = Field(default_factory=dict)


def build_runtime_router(repository: EvidenceRuntimeRepository, auth_manager: Any) -> APIRouter:
    router = APIRouter()

    @router.get("/runtime/runs")
    async def list_runs(project_id: Optional[str] = None, user=Depends(auth_manager.require_user)):
        return {"status": "success", "runs": [item.to_dict() for item in repository.list_runs(project_id)]}

    @router.get("/runtime/runs/{run_id}")
    async def get_run(run_id: str, user=Depends(auth_manager.require_user)):
        run = repository.get_run(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
        return {"status": "success", "run": run.to_dict(), "steps": _steps(repository, run.step_ids)}

    @router.get("/runtime/review-queue")
    async def review_queue(project_id: Optional[str] = None, user=Depends(auth_manager.require_user)):
        items = [
            _review_item_payload(repository, item.review_item_id)
            for item in repository.list_review_items(project_id)
            if item.state == ReviewState.OPEN
        ]
        return {"status": "success", "at_a_glance": {"open_count": len(items)}, "items": items}

    @router.get("/runtime/review-items/{review_item_id}")
    async def get_review_item(review_item_id: str, user=Depends(auth_manager.require_user)):
        payload = _review_item_payload(repository, review_item_id)
        if payload is None:
            raise HTTPException(status_code=404, detail=f"Review item not found: {review_item_id}")
        return {"status": "success", "review_item": payload}

    @router.post("/runtime/review-items/{review_item_id}/resolve")
    async def resolve_review_item(
        review_item_id: str,
        request: ReviewResolutionRequest,
        user=Depends(auth_manager.require_user),
    ):
        require_review_decision_role(user)
        item = repository.get_review_item(review_item_id)
        if item is None:
            raise HTTPException(status_code=404, detail=f"Review item not found: {review_item_id}")
        _resolve_assertions(repository, item.assertion_ids, request, user.user_id)
        item.state = ReviewState.RESOLVED
        item.decision = request.action
        item.reason = request.reason
        item.resolved_by = user.user_id
        item.resolved_at = utc_now_iso()
        repository.save_review_item(item)
        return {"status": "success", "review_item": _review_item_payload(repository, review_item_id)}

    @router.get("/runtime/source-excerpts/{excerpt_id}")
    async def get_source_excerpt(excerpt_id: str, user=Depends(auth_manager.require_user)):
        excerpt = repository.get_excerpt(excerpt_id)
        if excerpt is None:
            raise HTTPException(status_code=404, detail=f"Source excerpt not found: {excerpt_id}")
        return {"status": "success", "source_excerpt": excerpt.to_dict()}

    return router


def _steps(repository: EvidenceRuntimeRepository, step_ids: list[str]) -> list[Dict[str, Any]]:
    return [step.to_dict() for step_id in step_ids if (step := repository.get_step(step_id))]


def _review_item_payload(
    repository: EvidenceRuntimeRepository,
    review_item_id: str,
) -> Optional[Dict[str, Any]]:
    item = repository.get_review_item(review_item_id)
    if item is None:
        return None
    assertions = [assertion.to_dict() for assertion in _assertions(repository, item.assertion_ids)]
    excerpts = [excerpt.to_dict() for excerpt in _excerpts(repository, item.excerpt_ids)]
    return {**item.to_dict(), "assertions": assertions, "source_excerpts": excerpts}


def _assertions(repository: EvidenceRuntimeRepository, assertion_ids: list[str]) -> list[Any]:
    return [assertion for item_id in assertion_ids if (assertion := repository.get_assertion(item_id))]


def _excerpts(repository: EvidenceRuntimeRepository, excerpt_ids: list[str]) -> list[Any]:
    return [excerpt for item_id in excerpt_ids if (excerpt := repository.get_excerpt(item_id))]


def _resolve_assertions(
    repository: EvidenceRuntimeRepository,
    assertion_ids: list[str],
    request: ReviewResolutionRequest,
    reviewer: str,
) -> None:
    target_state = {
        DecisionAction.ACCEPT: AssertionState.ACCEPTED,
        DecisionAction.AUTO_ACCEPT: AssertionState.ACCEPTED,
        DecisionAction.EDIT: AssertionState.ACCEPTED,
        DecisionAction.REJECT: AssertionState.REJECTED,
        DecisionAction.NOT_ASSESSED: AssertionState.NOT_ASSESSED,
    }[request.action]
    for assertion in _assertions(repository, assertion_ids):
        if request.properties:
            assertion.properties.update(request.properties)
        assertion.state = target_state
        assertion.confirmed_by = reviewer
        assertion.updated_at = utc_now_iso()
        repository.save_assertion(assertion)
