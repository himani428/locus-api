"""One error shape for the whole API: {"detail": str, "code": str, "errors": {field: [msgs]}}."""
from rest_framework import exceptions
from rest_framework.views import exception_handler as drf_handler


class WarehouseConflict(exceptions.APIException):
    """409: the request was valid but conflicts with current warehouse state."""

    status_code = 409

    def __init__(self, detail, code, field=None):
        super().__init__(detail, code)
        self.field = field


def _flatten(data):
    if isinstance(data, dict):
        return {k: [str(e) for e in (v if isinstance(v, list) else [v])] for k, v in data.items()}
    return {"non_field_errors": [str(e) for e in (data if isinstance(data, list) else [data])]}


def exception_handler(exc, context):
    response = drf_handler(exc, context)
    if response is None:
        return None
    if isinstance(exc, exceptions.ValidationError):
        response.data = {
            "detail": "Some fields need attention.",
            "code": "validation_error",
            "errors": _flatten(exc.detail),
        }
    elif isinstance(exc, WarehouseConflict):
        response.data = {
            "detail": str(exc.detail),
            "code": exc.detail.code,
            "errors": {exc.field: [str(exc.detail)]} if exc.field else {},
        }
    elif isinstance(exc, exceptions.APIException):
        response.data = {"detail": str(exc.detail), "code": exc.detail.code, "errors": {}}
    return response
