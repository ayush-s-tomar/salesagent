from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from memory.feedback import MAX_REASON, VALID_RATINGS, feedback_stats, get_feedback, save_feedback
from memory.store import get_lead

router = APIRouter()


class FeedbackIn(BaseModel):
    rating: str
    reason: Optional[str] = None


@router.post("/leads/{lead_id}/feedback")
def post_feedback(lead_id: int, body: FeedbackIn):
    rating = body.rating.strip().lower()
    if rating not in VALID_RATINGS:
        raise HTTPException(400, "rating must be 'up' or 'down'")
    if body.reason and len(body.reason) > MAX_REASON:
        raise HTTPException(400, f"reason is too long (max {MAX_REASON} characters)")
    lead = get_lead(lead_id)
    if not lead:
        raise HTTPException(404, "Lead not found")
    return save_feedback(lead_id, rating, body.reason, lead.get("email_draft"))


@router.get("/leads/{lead_id}/feedback")
def read_feedback(lead_id: int):
    return get_feedback(lead_id)


@router.get("/feedback/summary")
def read_summary():
    return feedback_stats()