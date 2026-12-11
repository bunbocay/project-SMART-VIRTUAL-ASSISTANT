"""Domain error raised by V3 services; routers map it to an HTTP status.

Kept separate from HTTPException so services stay independent of FastAPI.
"""


class ServiceError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


class StaleSubmit(ServiceError):
    """Raised when evidence or catalog changed while the AI was running; the router releases the form."""
