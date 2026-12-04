"""Bounded, simulation-only policy for the public academic deployment."""
import asyncio
from collections import deque
from time import monotonic

from jose import JWTError, jwt
from sqlalchemy import select
from starlette.responses import JSONResponse

from ..config import settings
from ..database import SessionLocal
from ..models import Farm, User
from ..seed_data import seed_database
from .security import hash_password, verify_password

FACULTY_USERNAME = "faculty"
READINESS_PATHS = {"/health", "/ready", "/version"}
INFERENCE_PATHS = {"/cv/analyze", "/cv/disease-classify", "/disease/combined-intelligence"}
ADVISORY_PATHS = {
    "/auth/logout", "/feeding/calculate", "/disease/evaluate", "/roi/calculate",
    "/ai/disease-risk/evaluate", "/ai/water-quality/forecast",
    "/ai/feeding/recommend", "/ai/growth/analyze",
}


def initialize_hosted_demo() -> None:
    with SessionLocal.begin() as db:
        # Render can overlap an old and new container during deployment.
        db.connection().exec_driver_sql("SELECT pg_advisory_xact_lock(43720814)")
        users = db.scalars(select(User)).all()
        farms = db.scalars(select(Farm)).all()
        if any(user.username != FACULTY_USERNAME or user.role != "VIEWER" or user.is_platform_admin
               for user in users) or (farms and (len(farms) != 1 or farms[0].name != "AquaIntel Academic Demo Farm")):
            raise RuntimeError("Hosted demo requires a dedicated, sanitized database.")
        seed_database(db, hosted_demo=True)
        farm = db.scalars(select(Farm)).one()
        password = settings.HOSTED_DEMO_PASSWORD
        if not users:
            db.add(User(username=FACULTY_USERNAME, email="faculty@example.invalid",
                        hashed_password=hash_password(password), full_name="Faculty Demo Viewer",
                        role="VIEWER", farm_id=farm.id, is_platform_admin=False))
        elif not verify_password(password, users[0].hashed_password):
            users[0].hashed_password = hash_password(password)


class HostedDemoGuard:
    def __init__(self, app):
        self.app = app
        self.login_requests = deque()
        self.inference_requests = deque()
        self.inference = asyncio.Lock()
        self.websockets = 0

    @staticmethod
    def within_limit(history, limit: int) -> bool:
        now = monotonic()
        while history and history[0] <= now - 60:
            history.popleft()
        if len(history) >= limit:
            return False
        history.append(now)
        return True

    @staticmethod
    def is_faculty(headers) -> bool:
        scheme, _, token = headers.get(b"authorization", b"").partition(b" ")
        if scheme.lower() != b"bearer":
            return False
        try:
            claims = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        except JWTError:
            return False
        return claims.get("sub") == FACULTY_USERNAME and claims.get("type") == "access"

    async def __call__(self, scope, receive, send):
        if scope["type"] not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return
        headers = dict(scope["headers"])
        if scope["type"] == "websocket":
            origin = headers.get(b"origin", b"").decode("latin1")
            if origin not in settings.FRONTEND_ORIGINS or self.websockets >= 8:
                await send({"type": "websocket.close", "code": 1008})
                return
            self.websockets += 1
            try:
                await self.app(scope, receive, send)
            finally:
                self.websockets -= 1
            return

        path = scope["path"].rstrip("/").removeprefix("/api/v1/").removeprefix("/api/")
        path = "/" + path.lstrip("/")
        method = scope["method"]
        inference = method == "POST" and path in INFERENCE_PATHS
        login = method == "POST" and path == "/auth/login"
        public = method == "GET" and path in READINESS_PATHS
        error = None
        if login and not self.within_limit(self.login_requests, 20):
            error = (429, "Too many sign-in attempts. Try again in a minute.")
        elif not (public or login) and not self.is_faculty(headers):
            error = (401, "Sign in with the restricted demo account.")
        elif method not in {"GET", "HEAD"} and not (inference or login or
                                                     method == "POST" and path in ADVISORY_PATHS):
            error = (403, "This action is disabled in the hosted simulation.")
        elif method == "POST":
            size = headers.get(b"content-length", b"")
            if not size.isdigit():
                error = (411, "Content-Length is required.")
            elif int(size) > (11 * 1024 * 1024 if inference else 64 * 1024):
                error = (413, "Request exceeds the demo upload limit.")
            elif inference and (self.inference.locked() or not self.within_limit(self.inference_requests, 12)):
                error = (429, "Inference is busy. Try again shortly.")

        if error:
            code, detail = error
            await JSONResponse({"detail": detail}, status_code=code)(scope, receive, send)
        elif inference:
            async with self.inference:
                await self.app(scope, receive, send)
        else:
            await self.app(scope, receive, send)
