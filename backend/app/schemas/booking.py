from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class BookingCreate(BaseModel):
    tour_id: int = Field(..., gt=0)
    schedule_id: int = Field(..., gt=0)
    number_of_guests: int = Field(..., gt=0)


class BookingResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    tour_id: int
    schedule_id: int
    number_of_guests: int
    total_amount: Decimal
    status: str
    satisfaction: float | None = None
    created_at: datetime
    updated_at: datetime


class AdminBookingResponse(BookingResponse):
    customer_name: str
    customer_email: EmailStr
    tour_title: str
    departure_date: date | None
    tour_end_date: date | None
    payment_status: str | None
    payment_txn_ref: str | None


class BookingSatisfactionUpdate(BaseModel):
    satisfaction: float = Field(..., ge=1, le=5)
