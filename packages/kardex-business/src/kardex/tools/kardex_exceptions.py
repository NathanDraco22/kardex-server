class KardexException(Exception):
    pass


class TenantContextMissingError(KardexException):
    """Se lanza cuando se intenta acceder a Mongo sin tenant resuelto.

    ``MongoService`` y ``BaseMongoCollection`` ya no usan ``DB_NAME`` como
    fallback: si no hay nickname explicito ni ``kardexCtx`` con negocio, el
    acceso a la base de datos es un error de programacion.
    """

    def __init__(self, message: str = "No tenant in context"):
        super().__init__(message)


class InvalidTenantNickname(KardexException):
    """Nickname que no cumple el patron o esta en la lista de reservados."""

    def __init__(self, message: str, nickname: str | None = None):
        self.nickname = nickname
        super().__init__(message)


class TenantIndexBuildError(KardexException):
    """Fallo al construir los indices de un tenant (datos duplicados, etc.)."""

    def __init__(self, message: str, nickname: str | None = None):
        self.nickname = nickname
        super().__init__(message)


class InsufficientBalanceError(KardexException):
    def __init__(self, message: str, product_id: str | None = None,
                 product_name: str | None = None):
        self.product_id = product_id
        self.product_name = product_name
        super().__init__(message)


class BranchNotFound(KardexException):
    def __init__(self, message: str, branch_id: str | None = None):
        self.branch_id = branch_id
        super().__init__(message)


class BranchOperationForbidden(KardexException):
    def __init__(self, message: str, branch_id: str | None = None):
        self.branch_id = branch_id
        super().__init__(message)


class DocumentAlreadyExists(KardexException):
    def __init__(self, message: str, doc_number: str | None = None):
        self.doc_number = doc_number
        super().__init__(message)


class ProductNotFound(KardexException):
    def __init__(self, message: str, product_id: str | None = None):
        self.product_id = product_id
        super().__init__(message)


class ClientNotFound(KardexException):
    def __init__(self, message: str, client_id: str | None = None):
        self.client_id = client_id
        super().__init__(message)


class ReceiptNotFound(KardexException):
    def __init__(self, message: str, receipt_id: str | None = None):
        self.receipt_id = receipt_id
        super().__init__(message)


class ReceiptAlreadyDeleted(KardexException):
    pass


class SameBranchTransferError(KardexException):
    def __init__(self, message: str, branch_id: str | None = None):
        self.branch_id = branch_id
        super().__init__(message)


class InvalidOperation(KardexException):
    def __init__(self, message: str, detail: str | None = None):
        self.detail = detail
        super().__init__(message)


class DirectStockAdjustmentBlocked(KardexException):
    def __init__(self, message: str):
        super().__init__(message)


class MongoMigrationException(KardexException):
    def __init__(self, message: str):
        super().__init__(message)


class ActiveShiftAlreadyExistsError(KardexException):
    def __init__(self, message: str, user_id: str | None = None):
        self.user_id = user_id
        super().__init__(message)


class ShiftNotFound(KardexException):
    def __init__(self, message: str, shift_id: str | None = None):
        self.shift_id = shift_id
        super().__init__(message)


class CashMovementNotFound(KardexException):
    def __init__(self, message: str, movement_id: str | None = None):
        self.movement_id = movement_id
        super().__init__(message)


class CashMovementDeletionForbidden(KardexException):
    def __init__(self, message: str, movement_id: str | None = None):
        self.movement_id = movement_id
        super().__init__(message)


class ShiftNotOpen(KardexException):
    def __init__(self, message: str, shift_id: str | None = None):
        self.shift_id = shift_id
        super().__init__(message)


class InvoiceCancellationRequestNotFound(KardexException):
    def __init__(self, message: str, request_id: str | None = None):
        self.request_id = request_id
        super().__init__(message)


class ReceiptCancellationRequestNotFound(KardexException):
    def __init__(self, message: str, request_id: str | None = None):
        self.request_id = request_id
        super().__init__(message)


class FiscalAuthorizationNotFound(KardexException):
    def __init__(self, message: str, authorization_id: str | None = None):
        self.authorization_id = authorization_id
        super().__init__(message)


class FiscalRangeUnavailableError(KardexException):
    def __init__(
        self,
        message: str,
        branch_id: str | None = None,
        document_type: str | None = None,
    ):
        self.branch_id = branch_id
        self.document_type = document_type
        super().__init__(message)


class FiscalValidationError(KardexException):
    def __init__(self, message: str):
        super().__init__(message)


class FiscalAuthorizationConflictError(KardexException):
    def __init__(self, message: str):
        super().__init__(message)
