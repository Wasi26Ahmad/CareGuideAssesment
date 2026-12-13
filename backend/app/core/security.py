import hashlib
import secrets
import time
from collections import defaultdict, deque
from fastapi import Depends, HTTPException, Request, Security, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
import jwt

from app.core.config import Settings, get_settings

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)
bearer_scheme = HTTPBearer(auto_error=False)

_rate_buckets: dict[str, deque[float]] = defaultdict(deque)


def require_auth(
    api_key: str | None = Security(api_key_header),
    bearer: HTTPAuthorizationCredentials | None = Security(bearer_scheme),
    settings: Settings = Depends(get_settings),
) -> str:
    """Authenticate via X-API-Key header or Bearer JWT."""
    if api_key and secrets.compare_digest(api_key, settings.api_key):
        return "api-key-user"

    if bearer and bearer.credentials:
        try:
            payload = jwt.decode(
                bearer.credentials, settings.jwt_secret, algorithms=["HS256"]
            )
            return str(payload.get("sub", "jwt-user"))
        except jwt.PyJWTError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid bearer token",
            ) from exc

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Missing or invalid authentication credentials",
    )


def check_rate_limit(bucket_name: str, limit_per_min: int):
    """Simple in-memory sliding-window rate limiter per client IP + bucket."""

    def _dependency(request: Request) -> None:
        client_ip = request.client.host if request.client else "unknown"
        key = f"{bucket_name}:{client_ip}"
        now = time.monotonic()
        window = _rate_buckets[key]
        while window and now - window[0] > 60.0:
            window.popleft()
        if len(window) >= limit_per_min:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded",
            )
        window.append(now)

    return _dependency


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
