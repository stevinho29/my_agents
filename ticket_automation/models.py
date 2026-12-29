from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

OrderStatus = Literal["paid", "shipped", "delivered", "cancelled", "refunded"]
TicketStatus = Literal["open", "in_review", "resolved"]
RefundStatus = Literal["pending", "approved", "rejected", "paid"]


class Order(BaseModel):
    """Row of the table `orders`."""

    model_config = ConfigDict(from_attributes=True)

    order_id: str
    customer_email: str
    amount: float = Field(ge=0)
    status: OrderStatus = "paid"
    created_at: str | None = None
    delivered_at: str | None = None


class Ticket(BaseModel):
    """Row of the table `ticket`."""

    model_config = ConfigDict(from_attributes=True)

    ticket_id: str
    order_id: str | None = None
    customer_email: str
    subject: str
    body: str
    intent: Literal["refund", "information"] | None = None
    action: Literal["refund", "human_review", "auto"] | None = None
    status: TicketStatus = "open"
    received_at: str


class Refund(BaseModel):
    """Row of the table `refund`."""

    model_config = ConfigDict(from_attributes=True)

    refund_id: int | None = None  # None before insertion (AUTOINCREMENT)
    ticket_id: str
    order_id: str
    amount: float = Field(ge=0)
    reason: str | None = None
    status: RefundStatus = "pending"
    created_at: str | None = None
