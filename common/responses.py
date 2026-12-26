from rest_framework import status
from rest_framework.response import Response


def api_response(
    success: bool = True,
    message: str = "",
    data=None,
    errors=None,
    status_code: int = status.HTTP_200_OK,
    extra: dict = None
) -> Response:
    """
    Standardized API response helper.
    """
    payload = {
        "success": success,
        "message": message,
    }
    if data is not None:
        payload["data"] = data
    if errors is not None:
        payload["errors"] = errors
    if extra:
        payload.update(extra)

    return Response(payload, status=status_code)
