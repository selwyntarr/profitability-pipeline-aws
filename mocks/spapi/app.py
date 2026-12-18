"""Mock Amazon Seller API (SP-API subset).

POST /products/fees/v0/feesEstimate   -> referral + FBA fee estimate
GET  /listings/restrictions?ident=...   -> gating check
Deterministic per identifier via marketsim.
"""

import os
import sys

from fastapi import FastAPI
from pydantic import BaseModel

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import marketsim  # noqa: E402

app = FastAPI(title="mock-spapi")


class FeesRequest(BaseModel):
    ident: str
    price_gbp: float
    weight_kg: float = 0.5


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/products/fees/v0/feesEstimate")
def fees_estimate(req: FeesRequest):
    return marketsim.fees_estimate(req.ident, req.price_gbp, req.weight_kg)


@app.get("/listings/restrictions")
def restrictions(ident: str):
    restricted = marketsim.is_restricted(ident)
    return {
        "ident": ident,
        "restricted": restricted,
        "reason": "requires_approval" if restricted else None,
    }
