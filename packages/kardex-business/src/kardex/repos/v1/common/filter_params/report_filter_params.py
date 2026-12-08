from pydantic import BaseModel

class ReportFilterParams(BaseModel):
    startDate: int
    endDate: int

class TotalsFilterParams(BaseModel):
    branchId: str | None = None
    branchIds: str | None = None
    startDate: int
    endDate: int
    userId: str | None = None
    includeBranchBreakdown: bool = False
