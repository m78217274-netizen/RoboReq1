"""Authentication, password hashing, JWT tokens, and RBAC decorators."""

from datetime import datetime, timedelta, timezone
from functools import wraps
from typing import Iterable

import jwt
from flask import g, jsonify, request
from werkzeug.security import check_password_hash, generate_password_hash

from config import Config
from database import get_session
from models.entities import User

ROLE_MAP_TO_DB = {
    "administrator": "admin",
    "admin": "admin",
    "procurement lead": "project_manager",
    "project_manager": "project_manager",
    "team lead": "team_lead",
    "team_lead": "team_lead",
    "finance reviewer": "approver",
    "approver": "approver",
    "member": "member",
    "team member": "member",
}

ROLE_DISPLAY = {
    "admin": "Administrator",
    "project_manager": "Procurement Lead",
    "team_lead": "Team Lead",
    "approver": "Finance Reviewer",
    "member": "Team Member",
}

APPROVER_ROLES = {"admin", "approver", "project_manager"}
ADMIN_OR_LEAD_ROLES = {"admin", "project_manager", "team_lead", "approver"}


def normalize_role(role_input: str | None) -> str:
    """Convert UI or API role string into schema.sql ENUM role."""
    if not role_input:
        return "member"
    return ROLE_MAP_TO_DB.get(role_input.strip().lower(), "member")


def display_role(db_role: str | None) -> str:
    """Convert schema.sql ENUM role into user-friendly display label."""
    return ROLE_DISPLAY.get(db_role or "member", "Team Member")


def hash_password(raw_password: str) -> str:
    return generate_password_hash(raw_password)


def verify_password(raw_password: str, password_hash: str) -> bool:
    return check_password_hash(password_hash, raw_password)


def create_access_token(user: User) -> str:
    """Issue signed JWT containing user identity, organization scope, and role."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.user_id),
        "email": user.email,
        "role": user.role,
        "org_id": user.organization_id,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=Config.JWT_EXPIRY_HOURS)).timestamp()),
    }
    return jwt.encode(payload, Config.JWT_SECRET_KEY, algorithm="HS256")


def decode_access_token(token: str) -> dict:
    return jwt.decode(token, Config.JWT_SECRET_KEY, algorithms=["HS256"])


def _extract_token() -> str | None:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.lower().startswith("bearer "):
        return auth_header.split(" ", 1)[1].strip()
    return request.args.get("token")


def require_auth(fn):
    """Protect an endpoint with JWT authentication and populate g.current_user."""
    @wraps(fn)
    def wrapper(*args, **kwargs):
        token = _extract_token()
        if not token:
            return jsonify({"error": "Authentication required", "code": "AUTH_REQUIRED"}), 401
        try:
            payload = decode_access_token(token)
            user_id = int(payload["sub"])
        except Exception:
            return jsonify({"error": "Invalid or expired authentication token", "code": "INVALID_TOKEN"}), 401

        db = get_session()
        try:
            user = db.query(User).filter(User.user_id == user_id).first()
            if not user or not user.is_active:
                return jsonify({"error": "User account not found or inactive", "code": "USER_INACTIVE"}), 401
            g.db = db
            g.current_user = user
            return fn(*args, **kwargs)
        finally:
            db.close()

    return wrapper


def require_roles(allowed_roles: Iterable[str]):
    """Require the authenticated user to hold one of the permitted DB roles."""
    allowed = set(allowed_roles)

    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            user = getattr(g, "current_user", None)
            if not user:
                return jsonify({"error": "Authentication required", "code": "AUTH_REQUIRED"}), 401
            if user.role not in allowed:
                return (
                    jsonify({
                        "error": f"Insufficient permissions. Required role: {', '.join(sorted(allowed))}",
                        "code": "FORBIDDEN",
                    }),
                    403,
                )
            return fn(*args, **kwargs)

        return wrapper

    return decorator
