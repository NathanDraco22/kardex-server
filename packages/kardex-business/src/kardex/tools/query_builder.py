class QueryResult:
    def __init__(self, query: dict, offset: int, limit: int):
        self.query = query
        self.offset = offset
        self.limit = limit


def build_query(date_field: str, **kargs) -> QueryResult:
    branch_ids = kargs.get("branchIds")
    branch_filter = kargs.get("branchId")
    if branch_filter is None and isinstance(branch_ids, list) and branch_ids:
        branch_filter = {"$in": branch_ids}

    query = {
        "clientId": kargs.get("clientId"),
        "supplierId": kargs.get("supplierId"),
        "branchId": branch_filter,
        "status": kargs.get("status"),
        "shiftId": kargs.get("shiftId"),
    }

    offset = int(kargs.get("offset") or 0)
    limit = int(kargs.get("limit") or 0)
    if kargs.get("startDate") and kargs.get("endDate"):
        query[date_field] = {
            "$gte": kargs.get("startDate"),
            "$lte": kargs.get("endDate"),
        }

    if kargs.get("createdBy"):
        query["createdBy.id"] = kargs.get("createdBy")

    query = {k: v for k, v in query.items() if v is not None}

    return QueryResult(query, offset, limit)
