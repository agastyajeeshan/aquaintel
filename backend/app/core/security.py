import os
import secrets
from datetime import datetime, timezone, timedelta
from typing import Optional, List
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session
from jose import jwt, JWTError
import bcrypt

from ..database import get_db
from ..models import User
from ..config import settings

oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.API_V1_STR}/auth/login", auto_error=False)

def hash_password(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode('utf-8'), salt).decode('utf-8')

def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        return bcrypt.checkpw(plain_password.encode('utf-8'), hashed_password.encode('utf-8'))
    except Exception:
        return False

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode.update({"exp": expire, "type": "access"})
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)

def create_password_reset_token(email: str) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=15)
    to_encode = {"sub": email, "type": "reset", "exp": expire}
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)

def verify_password_reset_token(token: str) -> Optional[str]:
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        if payload.get("type") != "reset":
            return None
        return payload.get("sub")
    except JWTError:
        return None

def get_current_user(token: Optional[str] = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    """
    Validates JWT token and retrieves the current authenticated user.
    When token is missing and DEMO_MODE is explicitly enabled (in non-production environments),
    falls back to a dedicated, read-only demo viewer user (DEMO_VIEWER) constrained strictly
    to the designated demo farm. Unauthenticated users NEVER receive ADMIN privileges.
    """
    if token:
        try:
            payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
            username: str = payload.get("sub")
            if username is None:
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token payload")
            user = db.query(User).filter(User.username == username).first()
            if user is None:
                if settings.DEMO_MODE and username == "demo_user":
                    return User(
                        id=9999,
                        username="demo_user",
                        email="demo@aquaintel.io",
                        hashed_password="",
                        full_name="AquaIntel Demo Sandbox Viewer",
                        role="DEMO_VIEWER",
                        is_active=True,
                        farm_id=getattr(settings, "DEMO_FARM_ID", 999),
                    )
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User not found")
            if not user.is_active:
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User account is deactivated")
            return user
        except JWTError:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Could not validate credentials")

    # In DEMO_MODE, provide dedicated restricted demo identity (DEMO_VIEWER)
    # Strictly isolated to DEMO_FARM_ID with zero administrative, user-management, or actuator access
    if settings.DEMO_MODE:
        if getattr(settings, "ENVIRONMENT", "").lower() == "production":
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Security configuration violation: DEMO_MODE is prohibited in production",
            )
        demo_user = db.query(User).filter(User.username == "demo_user").first()
        if not demo_user:
            demo_user = User(
                id=9999,
                username="demo_user",
                email="demo@aquaintel.io",
                hashed_password="",
                full_name="AquaIntel Demo Sandbox Viewer",
                role="DEMO_VIEWER",
                is_active=True,
                farm_id=getattr(settings, "DEMO_FARM_ID", 999),
            )
        return demo_user

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required",
        headers={"WWW-Authenticate": "Bearer"}
    )

def get_current_user_optional(token: Optional[str] = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> Optional[User]:
    """
    Optional user dependency: returns authenticated user if a valid token is provided, otherwise None.
    """
    if not token:
        return None
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
        username: str = payload.get("sub")
        if not username:
            return None
        user = db.query(User).filter(User.username == username).first()
        if user is None and settings.DEMO_MODE and username == "demo_user":
            return User(
                id=9999,
                username="demo_user",
                email="demo@aquaintel.io",
                hashed_password="",
                full_name="AquaIntel Demo Sandbox Viewer",
                role="DEMO_VIEWER",
                is_active=True,
                farm_id=getattr(settings, "DEMO_FARM_ID", 999),
            )
        return user
    except JWTError:
        return None

def is_demo_identity(user: Optional[User]) -> bool:
    """Explicit identity check separating virtual demo viewer accounts from commercial farm tenants."""
    return bool(user and getattr(user, "role", None) == "DEMO_VIEWER")


def has_platform_admin_authority(user: Optional[User]) -> bool:
    """
    Explicit platform-level administrator authorization predicate.
    Requires active non-demo account with role 'PLATFORM_ADMIN', OR role 'ADMIN' with
    explicitly granted `is_platform_admin=True`. Never inferred solely from `role=='ADMIN'`
    or `farm_id is None`.
    """
    if not user or not getattr(user, "is_active", False) or is_demo_identity(user):
        return False
    role = getattr(user, "role", None)
    if role == "PLATFORM_ADMIN":
        return True
    if role == "ADMIN" and bool(getattr(user, "is_platform_admin", False)):
        return True
    return False


def require_platform_admin(current_user: User = Depends(get_current_user)) -> User:
    """FastAPI dependency enforcing explicit platform-level administrator privileges."""
    if not current_user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is deactivated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not has_platform_admin_authority(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Explicit platform administrator authority required for this operation.",
        )
    return current_user


def require_roles(allowed_roles: List[str]):
    def role_checker(current_user: User = Depends(get_current_user)) -> User:
        is_allowed_admin = (
            current_user.role in {"ADMIN", "PLATFORM_ADMIN"}
            and ("ADMIN" in allowed_roles or "PLATFORM_ADMIN" in allowed_roles)
        )
        if current_user.role not in allowed_roles and not is_allowed_admin:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Operation not permitted. Required roles: {allowed_roles}"
            )
        return current_user
    return role_checker


def resolve_mlops_farm(
    current_user: User,
    db: Session,
    requested_farm_id: Optional[int] = None,
    pond_id: Optional[int] = None,
    require_explicit_farm_for_admin: bool = True,
) -> int:
    """
    Strict MLOps tenant resolution:
    - Never treats DEMO_VIEWER as owner of commercial Farm ID 999.
    - Separates platform administrators from farm-scoped administrators.
    - Eliminates implicit first-farm fallback.
    """
    from ..models import Farm, Pond

    if is_demo_identity(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demo viewer cannot access or query commercial farm MLOps resources.",
        )

    if current_user.role in {"ADMIN", "PLATFORM_ADMIN"}:
        if has_platform_admin_authority(current_user):
            if requested_farm_id is not None:
                farm = db.query(Farm).filter(Farm.id == requested_farm_id).first()
                if not farm:
                    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Farm {requested_farm_id} not found")
                effective_farm_id = requested_farm_id
            elif pond_id is not None:
                pond = db.query(Pond).filter(Pond.id == pond_id).first()
                if not pond:
                    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Pond {pond_id} not found")
                effective_farm_id = pond.farm_id
            elif current_user.farm_id is not None:
                effective_farm_id = current_user.farm_id
            elif require_explicit_farm_for_admin:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Explicit farm_id is required for platform administrator operations without a farm assignment.",
                )
            else:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Explicit farm_id is required.",
                )
        else:
            # Farm-scoped ADMIN (without platform_admin authority): strictly confined to assigned farm_id
            if current_user.farm_id is None:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Administrator account lacks platform authority and farm assignment.",
                )
            if requested_farm_id is not None and requested_farm_id != current_user.farm_id:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Access denied: farm administrator is not authorized for requested farm.",
                )
            effective_farm_id = current_user.farm_id

        if pond_id is not None:
            pond = db.query(Pond).filter(Pond.id == pond_id, Pond.farm_id == effective_farm_id).first()
            if not pond:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Pond {pond_id} not found on authorized farm",
                )
        return effective_farm_id

    return resolve_and_verify_farm(current_user, db, requested_farm_id=requested_farm_id, pond_id=pond_id)


def get_current_active_user(current_user: User = Depends(get_current_user)) -> User:
    """
    Enforces that the current authenticated user account is active.
    """
    if not current_user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is deactivated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return current_user


def resolve_and_verify_farm(
    current_user: User,
    db: Session,
    requested_farm_id: Optional[int] = None,
    pond_id: Optional[int] = None,
) -> int:
    """
    Resolves the effective farm_id for the authenticated user and verifies tenant permissions.
    - If current_user.role != 'ADMIN', the user is strictly restricted to current_user.farm_id.
    - If user specifies a farm_id that differs from current_user.farm_id, raises 403 Forbidden.
    - If non-admin user has no farm_id assigned, raises 403 Forbidden.
    - If pond_id is provided, verifies that the pond belongs to the resolved farm_id.
      If not, raises 404 Not Found (avoids leaking whether a pond exists in another tenant's farm).
    """
    from ..models import Farm, Pond

    if current_user.role == "ADMIN":
        if requested_farm_id is not None:
            farm = db.query(Farm).filter(Farm.id == requested_farm_id).first()
            if not farm:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Farm {requested_farm_id} not found")
            effective_farm_id = requested_farm_id
        elif pond_id is not None:
            pond = db.query(Pond).filter(Pond.id == pond_id).first()
            if not pond:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Pond {pond_id} not found")
            effective_farm_id = pond.farm_id
        elif current_user.farm_id is not None:
            effective_farm_id = current_user.farm_id
        else:
            first_farm = db.query(Farm).first()
            effective_farm_id = first_farm.id if first_farm else 1
    else:
        if current_user.farm_id is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User account is not associated with any farm tenant"
            )
        if requested_farm_id is not None and requested_farm_id != current_user.farm_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied: user is not authorized for requested farm"
            )
        effective_farm_id = current_user.farm_id

    if pond_id is not None:
        pond = db.query(Pond).filter(Pond.id == pond_id, Pond.farm_id == effective_farm_id).first()
        if not pond:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Pond {pond_id} not found on authorized farm"
            )

    return effective_farm_id

