"""HTTP request bodies. Responses are plain dicts built in service.py."""
from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator


class CartLineIn(BaseModel):
    line_id: str = Field(min_length=1, max_length=64)
    sku: str = Field(min_length=1, max_length=64)
    category: str = Field(min_length=1, max_length=64)
    qty: int = Field(ge=1, le=1000)
    price_minor: int = Field(ge=0, le=100_000_000)


class CustomerIn(BaseModel):
    customer_id: Optional[str] = Field(default=None, max_length=100)
    channel: Literal["app", "till", "web"] = "app"
    branch: Optional[str] = Field(default=None, max_length=64)


class QuoteIn(BaseModel):
    lines: list[CartLineIn] = Field(min_length=1, max_length=200)
    customer: CustomerIn = CustomerIn()

    @field_validator("lines")
    @classmethod
    def unique_line_ids(cls, v):
        ids = [l.line_id for l in v]
        if len(ids) != len(set(ids)):
            raise ValueError("line_id values must be unique")
        return v


class OrderIn(BaseModel):
    quote_id: int


class ReturnIn(BaseModel):
    line_id: str
    qty: int = Field(default=1, ge=1)


class RuleSetIn(BaseModel):
    rules: list[dict]
    note: Optional[str] = Field(default=None, max_length=500)


class SimulateIn(BaseModel):
    since: Optional[datetime] = None   # default: 7 days before `until`
    until: Optional[datetime] = None   # default: now
    limit: int = Field(default=5000, ge=1, le=50_000)
