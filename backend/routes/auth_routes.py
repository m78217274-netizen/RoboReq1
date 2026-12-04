"""Authentication, registration, password reset, and organization endpoints."""

from flask import Blueprint, g, jsonify, request

from config import Config
from database import get_session
from models.entities import AgentLog, Organization, Project, User
from services.serializers import serialize_user
from utils.auth import (
    create_access_token,
    hash_password,
    normalize_role,
    require_auth,
    require_roles,
    verify_password,
)

auth_bp = Blueprint("auth", __name__, url_prefix="/api")


@auth_bp.post("/register")
def register():
    data = request.get_json(silent=True) or {}
    full_name = (data.get("name") or data.get("full_name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""
    role_input = data.get("role") or "Administrator"
    org_name = (data.get("org") or data.get("organization") or "RoboReq Workspace").strip()
    org_type = (data.get("organization_type") or "Organization").strip()

    if not full_name:
        return jsonify({"error": "Full name is required"}), 400
    if not email or "@" not in email:
        return jsonify({"error": "Valid email address is required"}), 400
    if len(password) < 6:
        return jsonify({"error": "Password must be at least 6 characters"}), 400

    db = get_session()
    try:
        existing = db.query(User).filter(User.email == email).first()
        if existing:
            return jsonify({"error": "An account with this email already exists"}), 409

        org = db.query(Organization).filter(Organization.name == org_name).first()
        if not org:
            org = Organization(name=org_name, organization_type=org_type)
            db.add(org)
            db.flush()

        user = User(
            organization_id=org.organization_id,
            full_name=full_name,
            email=email,
            password_hash=hash_password(password),
            role=normalize_role(role_input),
            is_active=True,
        )
        db.add(user)
        db.flush()

        # Log registration on first project if one exists for this org
        first_project = db.query(Project).filter(Project.organization_id == org.organization_id).first()
        if first_project:
            db.add(
                AgentLog(
                    project_id=first_project.project_id,
                    user_id=user.user_id,
                    action_type="user_registered",
                    input_data={"email": email, "role": user.role},
                    output_data={"message": f"New member registered: {full_name} ({user.role})"},
                    status="succeeded",
                    model_name="auth-service",
                )
            )
        db.commit()
        db.refresh(user)
        db.refresh(org)

        token = create_access_token(user)
        return jsonify({"token": token, "user": serialize_user(user, org)}), 201
    except Exception as exc:
        db.rollback()
        return jsonify({"error": f"Registration failed: {exc}"}), 500
    finally:
        db.close()


@auth_bp.post("/login")
def login():
    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    if not email or not password:
        return jsonify({"error": "Email and password are required"}), 400

    db = get_session()
    try:
        user = db.query(User).filter(User.email == email).first()
        if not user or not verify_password(password, user.password_hash):
            return jsonify({"error": "Invalid email or password"}), 401
        if not user.is_active:
            return jsonify({"error": "Account is disabled"}), 403

        token = create_access_token(user)
        return jsonify({"token": token, "user": serialize_user(user, user.organization)}), 200
    finally:
        db.close()


@auth_bp.post("/logout")
@require_auth
def logout():
    return jsonify({"message": "Signed out successfully"}), 200


@auth_bp.get("/me")
@require_auth
def me():
    user = g.current_user
    return jsonify({"user": serialize_user(user, user.organization)}), 200


@auth_bp.post("/auth/reset-password")
def reset_password():
    if not Config.ALLOW_DIRECT_PASSWORD_RESET:
        return jsonify({
            "error": "Direct password reset is disabled in production. Contact your workspace administrator.",
            "code": "RESET_DISABLED",
        }), 403

    data = request.get_json(silent=True) or {}
    email = (data.get("email") or "").strip().lower()
    new_password = data.get("new_password") or ""
    if not email or len(new_password) < 6:
        return jsonify({"error": "Registered email and a new password (min 6 chars) are required"}), 400

    db = get_session()
    try:
        user = db.query(User).filter(User.email == email).first()
        if not user:
            return jsonify({"error": "No account found for that email"}), 404
        user.password_hash = hash_password(new_password)
        db.commit()
        return jsonify({"message": "Password updated. You can sign in now."}), 200
    finally:
        db.close()


@auth_bp.get("/organizations")
@require_auth
def get_organization():
    org = g.current_user.organization
    return jsonify({
        "organization": {
            "organization_id": org.organization_id,
            "name": org.name,
            "organization_type": org.organization_type,
            "email": org.email,
            "phone": org.phone,
            "address": org.address,
            "created_at": org.created_at.isoformat() if org.created_at else None,
        }
    }), 200


@auth_bp.put("/organizations/current")
@require_auth
@require_roles(["admin", "project_manager"])
def update_organization():
    data = request.get_json(silent=True) or {}
    db = g.db
    org = db.query(Organization).filter(Organization.organization_id == g.current_user.organization_id).first()
    if not org:
        return jsonify({"error": "Organization not found"}), 404

    if "name" in data and str(data["name"]).strip():
        org.name = str(data["name"]).strip()[:150]
    if "organization_type" in data:
        org.organization_type = str(data["organization_type"]).strip()[:60]
    if "email" in data:
        org.email = str(data["email"]).strip()[:150] or None
    if "phone" in data:
        org.phone = str(data["phone"]).strip()[:30] or None
    if "address" in data:
        org.address = str(data["address"]).strip() or None

    db.commit()
    return jsonify({
        "organization": {
            "organization_id": org.organization_id,
            "name": org.name,
            "organization_type": org.organization_type,
            "email": org.email,
            "phone": org.phone,
            "address": org.address,
        }
    }), 200
