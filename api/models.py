"""API request/response models"""
from typing import Optional, Literal
from pydantic import BaseModel, Field


class CartLineRequest(BaseModel):
    line_id: str
    sku: str
    category: str
    quantity: int = Field(gt=0)
    price_minor: int = Field(ge=0)


class CustomerContextRequest(BaseModel):
    customer_id: Optional[str] = None
    channel: Literal["app", "till"] = "app"
    branch: Optional[str] = None
    visit_count_this_month: int = 0


class QuoteRequest(BaseModel):
    cart_lines: list[CartLineRequest]
    customer: CustomerContextRequest


class QuoteResponse(BaseModel):
    quote_id: int
    total_minor: int
    gross_minor: int
    discount_minor: int
    ruleset_version: int
    trace: dict
    result_hash: str


class OrderRequest(BaseModel):
    quote_id: int


class OrderResponse(BaseModel):
    order_id: int
    status: str
    total_minor: int


class RuleSetRequest(BaseModel):
    rules: list[dict]


class RuleSetResponse(BaseModel):
    version: int
    status: str
    rule_count: int


class ReturnRequest(BaseModel):
    order_id: int
    line_id: str
    unit_index: int
