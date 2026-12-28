from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from memory.outcomes import (
    MAX_NOTE, VALID_STATUSES, _KEEP, delete_outcome, get_outcome, outcome_stats, save_outcome,
)
from memory.store import get_lead

router = APIRouter()


class OutcomeIn(BaseModel):
    status: str
    note: Optional[str] = None


@router.post("/leads/{lead_id}/outcome")
def post_outcome(lead_id: int, body: OutcomeIn):
    status = body.status.strip().lower()
    if status not in VALID_STATUSES:
        raise HTTPException(400, f"status must be one of: {', '.join(VALID_STATUSES)}")
    if body.note and len(body.note) > MAX_NOTE:
        raise HTTPException(400, f"note is too long (max {MAX_NOTE} characters)")
    lead = get_lead(lead_id)
    if not lead:
        raise HTTPException(404, "Lead not found")
    # Leaving "note" out keeps the existing note; sending it (even blank) replaces it.
    note = body.note if "note" in body.model_fields_set else _KEEP
    return save_outcome(lead_id, status, note, lead.get("email_draft"))


@router.get("/leads/{lead_id}/outcome")
def read_outcome(lead_id: int):
    return get_outcome(lead_id)


@router.delete("/leads/{lead_id}/outcome")
def remove_outcome(lead_id: int):
    return {"deleted": delete_outcome(lead_id)}


@router.get("/outcomes/summary")
def read_summary():
    return outcome_stats()