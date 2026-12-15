from pydantic import BaseModel, Field
from typing import List, Optional
from datetime import date

class Contingency(BaseModel):
    type: str = Field(..., description="Type of contingency, e.g., 'Financing', 'Inspection', 'Sale of Home'")
    duration_days: int = Field(..., description="Number of days the contingency is active")
    details: Optional[str] = Field(None, description="Specific terms or conditions")

class RealEstateOffer(BaseModel):
    property_address: str = Field(..., description="The full address of the property")
    purchase_price: float = Field(..., description="The offered purchase price in CAD/USD")
    deposit_amount: float = Field(..., description="The earnest money deposit amount")
    closing_date: str = Field(..., description="The target closing date (YYYY-MM-DD or descriptive like '30 days')")
    contingencies: List[Contingency] = Field(default_factory=list, description="List of contingencies attached to the offer")
    buyer_names: List[str] = Field(..., description="Names of the buyers")
    special_clauses: List[str] = Field(default_factory=list, description="Any additional special clauses requested by the buyer")
