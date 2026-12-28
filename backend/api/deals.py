from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from memory.store import get_all_deals, update_deal_stage
from visitor import get_owner

router = APIRouter()

STAGES = ["Lead", "Contacted", "Qualified", "Proposal", "Closed Won", "Closed Lost"]


class StageUpdate(BaseModel):
    stage: str


@router.get("/")
def list_deals(owner: str = Depends(get_owner)):
    return get_all_deals(owner)


@router.patch("/{deal_id}/stage")
def move_deal(deal_id: int, body: StageUpdate, owner: str = Depends(get_owner)):
    if body.stage not in STAGES:
        raise HTTPException(400, f"Invalid stage. Choose from: {STAGES}")
    if not update_deal_stage(deal_id, body.stage, owner):
        raise HTTPException(404, "Deal not found")
    return {"status": "updated", "deal_id": deal_id, "stage": body.stage}


@router.get("/stages")
def get_stages():
    return STAGES
