import secrets
from .models import SplitBillSession


def generate_qr_token() -> str:
    """Generate a cryptographically secure URL-safe QR token."""
    return secrets.token_urlsafe(32)


def get_session_by_qr_token(qr_token: str) -> SplitBillSession | None:
    """Look up a SplitBillSession by its unique qr_token."""
    return SplitBillSession.objects.filter(qr_token=qr_token).select_related('host').first()


def get_qr_resolve_url(session: SplitBillSession, request=None) -> str:
    """Returns the absolute or relative QR resolve URL for a session."""
    relative_path = f"/api/split-bill/qr/{session.qr_token}/"
    if request:
        return request.build_absolute_uri(relative_path)
    return relative_path
