"""Browser authentication and CSRF checks for the single-origin demo."""

import hashlib
import hmac
import os

from fastapi import Request, Response
from fastapi.responses import JSONResponse

from app.storage import SESSION_TTL, SessionUnavailable


COOKIE = "nagrik_session"
LOCAL_ORIGINS = {f"http://{host}:{port}" for host in ("localhost", "127.0.0.1", "[::1]") for port in (3000, 8000)}


def csrf_token(secret: str) -> str:
    # A browser may read this proof, but cannot recover the HttpOnly credential from it.
    return hmac.new(secret.encode(), b"nagrik-saathi:csrf:v1", hashlib.sha256).hexdigest()


def session_secret(request: Request) -> str:
    secret = request.cookies.get(COOKIE)
    if not secret:
        raise SessionUnavailable("A current session cookie is required")
    return secret


def request_rejection(request: Request) -> JSONResponse | None:
    origin = request.headers.get("origin")
    configured = os.environ.get("PUBLIC_ORIGIN", "").rstrip("/")
    origins = {configured} if configured else LOCAL_ORIGINS
    writing = request.method not in {"GET", "HEAD", "OPTIONS"}
    if (writing or origin is not None) and origin not in origins:
        return JSONResponse({"detail": "Request origin is not allowed"}, status_code=403)
    if request.headers.get("sec-fetch-site") == "cross-site":
        return JSONResponse({"detail": "Cross-site request is not allowed"}, status_code=403)
    if not writing:
        return None
    creating = request.method == "POST" and request.url.path in {"/v1/sessions", "/sessions"}
    expected = b"create"
    if not creating:
        secret = request.cookies.get(COOKIE)
        if not secret:
            return JSONResponse({"detail": "A current session cookie is required"}, status_code=401)
        expected = csrf_token(secret).encode()
    if not hmac.compare_digest(expected, request.headers.get("x-csrf-token", "").encode()):
        return JSONResponse({"detail": "CSRF token is missing or invalid"}, status_code=403)
    return None


def set_session_cookie(response: Response, request: Request, secret: str | None) -> None:
    # Only the explicitly allowed loopback HTTP origins are eligible for a non-Secure cookie.
    secure = request.headers.get("origin") not in LOCAL_ORIGINS
    response.set_cookie(COOKIE, secret or "", path="/", httponly=True, secure=secure, samesite="strict",
                        max_age=0 if secret is None else int(SESSION_TTL.total_seconds()),
                        expires=0 if secret is None else None)
