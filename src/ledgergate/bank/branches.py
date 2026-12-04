"""Synthetic branch data for the Section 1 preview server. No real bank, no real place."""

from pydantic import BaseModel, Field


class BranchHours(BaseModel):
    branch_code: str = Field(description="Branch code, for example LG-001")
    name: str = Field(description="Branch name")
    city: str = Field(description="City of the branch")
    opens: str = Field(description="Weekday opening time, 24-hour clock")
    closes: str = Field(description="Weekday closing time, 24-hour clock")
    open_saturday: bool = Field(description="True when the branch opens on Saturday")


BRANCHES: dict[str, BranchHours] = {
    b.branch_code: b
    for b in [
        BranchHours(branch_code="LG-001", name="Harbour Street", city="Northbridge",
                    opens="09:00", closes="17:00", open_saturday=True),
        BranchHours(branch_code="LG-002", name="Calder Quay", city="Elmfield",
                    opens="09:30", closes="16:30", open_saturday=False),
        BranchHours(branch_code="LG-003", name="Mill Lane", city="Westmoor",
                    opens="08:30", closes="17:30", open_saturday=True),
    ]
}
