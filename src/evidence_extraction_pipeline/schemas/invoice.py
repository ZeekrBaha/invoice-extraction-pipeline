from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class InvoiceLineItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: str = Field(min_length=1)
    qty: float = Field(gt=0)
    unit_price: float = Field(ge=0)
    total: float = Field(ge=0)

    @model_validator(mode="after")
    def validate_line_total(self) -> "InvoiceLineItem":
        expected = round(self.qty * self.unit_price, 2)
        actual = round(self.total, 2)
        if abs(expected - actual) > 0.01:
            raise ValueError("line item qty * unit_price must equal total")
        return self


class Invoice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["1.0.0"] = "1.0.0"
    vendor: str = Field(min_length=1)
    vendor_address: str | None = None
    invoice_number: str = Field(min_length=1)
    issue_date: date
    due_date: date | None = None
    line_items: list[InvoiceLineItem] = Field(default_factory=list)
    subtotal: float = Field(ge=0)
    tax: float = Field(ge=0)
    total: float = Field(ge=0)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    payment_terms: str | None = None

    @model_validator(mode="after")
    def validate_totals(self) -> "Invoice":
        expected = round(self.subtotal + self.tax, 2)
        actual = round(self.total, 2)
        if abs(expected - actual) > 0.01:
            raise ValueError("subtotal + tax must equal total")
        return self
