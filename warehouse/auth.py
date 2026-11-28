import hashlib
import secrets
from datetime import timedelta

from django.conf import settings
from django.utils import timezone
from rest_framework import exceptions
from rest_framework.authentication import BaseAuthentication, get_authorization_header

from .models import AuthToken


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def issue_token(user):
    """Create a new token for `user`. Returns (raw_key, AuthToken). The raw key is never stored."""
    AuthToken.objects.filter(expires_at__lt=timezone.now()).delete()  # opportunistic cleanup
    key = secrets.token_hex(32)
    token = AuthToken.objects.create(
        key_hash=_hash(key),
        user=user,
        expires_at=timezone.now() + timedelta(hours=settings.TOKEN_TTL_HOURS),
    )
    return key, token


def revoke_user_tokens(user):
    AuthToken.objects.filter(user=user).delete()


class BearerTokenAuthentication(BaseAuthentication):
    """`Authorization: Bearer <token>`. Rejects expired tokens and deactivated users on every request."""

    keyword = b"bearer"

    def authenticate(self, request):
        parts = get_authorization_header(request).split()
        if not parts or parts[0].lower() != self.keyword:
            return None
        if len(parts) != 2:
            raise exceptions.AuthenticationFailed("Invalid authorization header.")
        try:
            token = AuthToken.objects.select_related("user").get(key_hash=_hash(parts[1].decode()))
        except (AuthToken.DoesNotExist, UnicodeDecodeError):
            raise exceptions.AuthenticationFailed("Your session is no longer valid. Please sign in again.")
        if token.expires_at < timezone.now():
            token.delete()
            raise exceptions.AuthenticationFailed("Your session has expired. Please sign in again.")
        if not token.user.is_active:
            raise exceptions.AuthenticationFailed("This account no longer has access.")
        return token.user, token

    def authenticate_header(self, request):
        return "Bearer"  # makes DRF answer 401 (not 403) for missing/invalid credentials
