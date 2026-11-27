"""Pydantic schemas for extracted fields and output rows."""

from datetime import datetime
import json
from typing import Any, Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator


class ExtractedFields(BaseModel):
    """Extracted fields from business documents."""
    model_config = ConfigDict(extra="forbid")

    doc_type: Literal["invoice", "contract", "email"]
    date: str
    total_amount: float
    counterparty: str
    reference: str

    @field_validator("date")
    @classmethod
    def validate_date(cls, v: str) -> str:
        """Validate date string is in YYYY-MM-DD format and represents a real calendar date."""
        if not isinstance(v, str):
            raise ValueError("date must be a string")
        parts = v.split("-")
        if len(parts) != 3 or len(parts[0]) != 4 or len(parts[1]) != 2 or len(parts[2]) != 2:
            raise ValueError("date must match format YYYY-MM-DD")
        try:
            datetime.strptime(v, "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError(f"Invalid calendar date '{v}': must be a valid YYYY-MM-DD date") from exc
        return v

    @field_validator("counterparty")
    @classmethod
    def validate_counterparty(cls, v: str) -> str:
        """Ensure counterparty is a non-empty string."""
        if not v or not v.strip():
            raise ValueError("counterparty cannot be empty")
        return v

    @field_validator("reference")
    @classmethod
    def validate_reference(cls, v: str) -> str:
        """Ensure reference is a non-empty string."""
        if not v or not v.strip():
            raise ValueError("reference cannot be empty")
        return v


class OutputRow(BaseModel):
    """Final output row schema with exact key ordering."""
    model_config = ConfigDict(extra="forbid")

    id: str
    doc_type: Literal["invoice", "contract", "email"]
    date: str
    total_amount: float
    counterparty: str
    reference: str
    cheap_calls: int = Field(default=0, ge=0)
    expensive_calls: int = Field(default=0, ge=0)

    @field_validator("date")
    @classmethod
    def validate_date(cls, v: str) -> str:
        """Validate date matches YYYY-MM-DD and is a real calendar date."""
        parts = v.split("-")
        if len(parts) != 3 or len(parts[0]) != 4 or len(parts[1]) != 2 or len(parts[2]) != 2:
            raise ValueError("date must match format YYYY-MM-DD")
        try:
            datetime.strptime(v, "%Y-%m-%d")
        except ValueError as exc:
            raise ValueError(f"Invalid calendar date '{v}': must be a valid YYYY-MM-DD date") from exc
        return v

    @field_validator("counterparty")
    @classmethod
    def validate_counterparty(cls, v: str) -> str:
        """Ensure counterparty is a non-empty string."""
        if not v or not v.strip():
            raise ValueError("counterparty cannot be empty")
        return v

    @field_validator("reference")
    @classmethod
    def validate_reference(cls, v: str) -> str:
        """Ensure reference is a non-empty string."""
        if not v or not v.strip():
            raise ValueError("reference cannot be empty")
        return v

    def to_ordered_dict(self) -> dict[str, Any]:
        """Return dict with exact required key order."""
        return {
            "id": self.id,
            "doc_type": self.doc_type,
            "date": self.date,
            "total_amount": self.total_amount,
            "counterparty": self.counterparty,
            "reference": self.reference,
            "cheap_calls": self.cheap_calls,
            "expensive_calls": self.expensive_calls,
        }

    def to_json(self) -> str:
        """Dump JSON string with exact required key order."""
        return json.dumps(self.to_ordered_dict(), ensure_ascii=False)
