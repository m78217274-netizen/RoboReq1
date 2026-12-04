"""SQLAlchemy ORM models matching database/schema.sql and migration 001."""

from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CHAR,
    Column,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import BIGINT as MYSQL_BIGINT
from sqlalchemy.orm import relationship

from database import Base

# Use UNSIGNED BIGINT on MySQL (matching schema.sql) and plain INTEGER on SQLite for autoincrement PKs
PKType = BigInteger().with_variant(MYSQL_BIGINT(unsigned=True), "mysql").with_variant(Integer, "sqlite")


def utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Organization(Base):
    __tablename__ = "organizations"

    organization_id = Column(PKType, primary_key=True, autoincrement=True)
    name = Column(String(150), nullable=False)
    organization_type = Column(String(60), nullable=True)
    email = Column(String(150), nullable=True, unique=True)
    phone = Column(String(30), nullable=True)
    address = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow_naive)

    users = relationship("User", back_populates="organization")
    projects = relationship("Project", back_populates="organization")
    suppliers = relationship("Supplier", back_populates="organization")


class User(Base):
    __tablename__ = "users"

    user_id = Column(PKType, primary_key=True, autoincrement=True)
    organization_id = Column(PKType, ForeignKey("organizations.organization_id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=False)
    full_name = Column(String(120), nullable=False)
    email = Column(String(150), nullable=False, unique=True)
    password_hash = Column(String(255), nullable=False)
    role = Column(
        Enum("admin", "project_manager", "team_lead", "member", "approver", name="user_role_enum"),
        nullable=False,
        default="member",
    )
    is_active = Column(Boolean, nullable=False, default=True)
    created_at = Column(DateTime, nullable=False, default=utcnow_naive)
    updated_at = Column(DateTime, nullable=False, default=utcnow_naive, onupdate=utcnow_naive)

    organization = relationship("Organization", back_populates="users")


class Project(Base):
    __tablename__ = "projects"

    project_id = Column(PKType, primary_key=True, autoincrement=True)
    organization_id = Column(PKType, ForeignKey("organizations.organization_id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=False)
    project_name = Column(String(160), nullable=False)
    description = Column(Text, nullable=True)
    project_type = Column(String(80), nullable=True)
    status = Column(
        Enum("draft", "active", "completed", "archived", name="project_status_enum"),
        nullable=False,
        default="draft",
    )
    start_date = Column(Date, nullable=True)
    end_date = Column(Date, nullable=True)
    created_by = Column(PKType, ForeignKey("users.user_id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=False)
    created_at = Column(DateTime, nullable=False, default=utcnow_naive)
    updated_at = Column(DateTime, nullable=False, default=utcnow_naive, onupdate=utcnow_naive)

    organization = relationship("Organization", back_populates="projects")
    teams = relationship("Team", back_populates="project", cascade="all, delete-orphan")
    requisitions = relationship("Requisition", back_populates="project")


class Team(Base):
    __tablename__ = "teams"
    __table_args__ = (UniqueConstraint("project_id", "team_name", name="uq_team_name_per_project"),)

    team_id = Column(PKType, primary_key=True, autoincrement=True)
    project_id = Column(PKType, ForeignKey("projects.project_id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False)
    team_name = Column(String(120), nullable=False)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow_naive)

    project = relationship("Project", back_populates="teams")
    members = relationship("TeamMember", back_populates="team", cascade="all, delete-orphan")
    requirements = relationship("Requirement", back_populates="team")


class TeamMember(Base):
    __tablename__ = "team_members"
    __table_args__ = (UniqueConstraint("team_id", "user_id", name="uq_team_user"),)

    team_member_id = Column(PKType, primary_key=True, autoincrement=True)
    team_id = Column(PKType, ForeignKey("teams.team_id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False)
    user_id = Column(PKType, ForeignKey("users.user_id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False)
    team_role = Column(Enum("lead", "member", name="team_role_enum"), nullable=False, default="member")
    joined_at = Column(DateTime, nullable=False, default=utcnow_naive)

    team = relationship("Team", back_populates="members")
    user = relationship("User")


class Requirement(Base):
    __tablename__ = "requirements"

    requirement_id = Column(PKType, primary_key=True, autoincrement=True)
    team_id = Column(PKType, ForeignKey("teams.team_id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=False)
    submitted_by = Column(PKType, ForeignKey("users.user_id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=False)
    item_name = Column(String(180), nullable=False)
    description = Column(Text, nullable=True)
    reference_note = Column(String(500), nullable=True)
    specifications = Column(JSON, nullable=True)
    ai_analysis = Column(JSON, nullable=True)
    quantity = Column(Numeric(12, 2), nullable=False, default=1)
    unit = Column(String(30), nullable=False, default="unit")
    priority = Column(Enum("low", "normal", "high", "urgent", name="req_priority_enum"), nullable=False, default="normal")
    needed_by = Column(Date, nullable=True)
    status = Column(
        Enum("submitted", "under_review", "consolidated", "rejected", "fulfilled", name="req_status_enum"),
        nullable=False,
        default="submitted",
    )
    workflow_status = Column(String(60), nullable=False, default="pending_analysis")
    created_at = Column(DateTime, nullable=False, default=utcnow_naive)
    updated_at = Column(DateTime, nullable=False, default=utcnow_naive, onupdate=utcnow_naive)

    team = relationship("Team", back_populates="requirements")
    submitter = relationship("User")


class Supplier(Base):
    __tablename__ = "suppliers"

    supplier_id = Column(PKType, primary_key=True, autoincrement=True)
    organization_id = Column(PKType, ForeignKey("organizations.organization_id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=False)
    supplier_name = Column(String(160), nullable=False)
    contact_name = Column(String(120), nullable=True)
    email = Column(String(150), nullable=True)
    phone = Column(String(30), nullable=True)
    website = Column(String(255), nullable=True)
    address = Column(Text, nullable=True)
    verification_status = Column(
        Enum("unverified", "pending", "verified", "rejected", name="supplier_verif_enum"),
        nullable=False,
        default="unverified",
    )
    created_at = Column(DateTime, nullable=False, default=utcnow_naive)

    organization = relationship("Organization", back_populates="suppliers")
    products = relationship("Product", back_populates="supplier")


class Product(Base):
    __tablename__ = "products"

    product_id = Column(PKType, primary_key=True, autoincrement=True)
    supplier_id = Column(PKType, ForeignKey("suppliers.supplier_id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=False)
    product_name = Column(String(180), nullable=False)
    category = Column(String(100), nullable=True)
    description = Column(Text, nullable=True)
    specifications = Column(JSON, nullable=True)
    product_url = Column(String(500), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow_naive)

    supplier = relationship("Supplier", back_populates="products")
    quotations = relationship("Quotation", back_populates="product")


class Quotation(Base):
    __tablename__ = "quotations"

    quotation_id = Column(PKType, primary_key=True, autoincrement=True)
    product_id = Column(PKType, ForeignKey("products.product_id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=False)
    requirement_id = Column(PKType, ForeignKey("requirements.requirement_id", onupdate="CASCADE", ondelete="SET NULL"), nullable=True)
    unit_price = Column(Numeric(14, 2), nullable=False)
    currency = Column(CHAR(3), nullable=False, default="PKR")
    available_quantity = Column(Numeric(12, 2), nullable=True)
    availability_status = Column(
        Enum("in_stock", "limited", "out_of_stock", "unknown", name="avail_status_enum"),
        nullable=False,
        default="unknown",
    )
    shipping_cost = Column(Numeric(14, 2), nullable=True)
    source_url = Column(String(500), nullable=True)
    quoted_at = Column(DateTime, nullable=False, default=utcnow_naive)
    valid_until = Column(Date, nullable=True)
    notes = Column(Text, nullable=True)

    product = relationship("Product", back_populates="quotations")
    requirement = relationship("Requirement")


class Requisition(Base):
    __tablename__ = "requisitions"

    requisition_id = Column(PKType, primary_key=True, autoincrement=True)
    project_id = Column(PKType, ForeignKey("projects.project_id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=False)
    requisition_code = Column(String(40), nullable=False, unique=True)
    created_by = Column(PKType, ForeignKey("users.user_id", onupdate="CASCADE", ondelete="RESTRICT"), nullable=False)
    approved_by = Column(PKType, ForeignKey("users.user_id", onupdate="CASCADE", ondelete="SET NULL"), nullable=True)
    status = Column(
        Enum("draft", "pending_approval", "approved", "rejected", "ordered", "completed", "cancelled", name="reqn_status_enum"),
        nullable=False,
        default="draft",
    )
    currency = Column(CHAR(3), nullable=False, default="PKR")
    estimated_total = Column(Numeric(14, 2), nullable=False, default=0)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow_naive)
    updated_at = Column(DateTime, nullable=False, default=utcnow_naive, onupdate=utcnow_naive)
    approved_at = Column(DateTime, nullable=True)

    project = relationship("Project", back_populates="requisitions")
    creator = relationship("User", foreign_keys=[created_by])
    approver = relationship("User", foreign_keys=[approved_by])
    items = relationship("RequisitionItem", back_populates="requisition", cascade="all, delete-orphan")


class RequisitionItem(Base):
    __tablename__ = "requisition_items"

    requisition_item_id = Column(PKType, primary_key=True, autoincrement=True)
    requisition_id = Column(PKType, ForeignKey("requisitions.requisition_id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False)
    product_id = Column(PKType, ForeignKey("products.product_id", onupdate="CASCADE", ondelete="SET NULL"), nullable=True)
    selected_quotation_id = Column(PKType, ForeignKey("quotations.quotation_id", onupdate="CASCADE", ondelete="SET NULL"), nullable=True)
    requirement_id = Column(PKType, ForeignKey("requirements.requirement_id", onupdate="CASCADE", ondelete="SET NULL"), nullable=True)
    item_name_snapshot = Column(String(180), nullable=False)
    description = Column(Text, nullable=True)
    source_requirements = Column(JSON, nullable=True)
    quantity = Column(Numeric(12, 2), nullable=False, default=1)
    unit = Column(String(30), nullable=False, default="unit")
    unit_price = Column(Numeric(14, 2), nullable=True)
    currency = Column(CHAR(3), nullable=False, default="PKR")
    line_total = Column(Numeric(14, 2), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow_naive)

    requisition = relationship("Requisition", back_populates="items")
    product = relationship("Product")
    quotation = relationship("Quotation")


class AgentLog(Base):
    __tablename__ = "agent_logs"

    agent_log_id = Column(PKType, primary_key=True, autoincrement=True)
    project_id = Column(PKType, ForeignKey("projects.project_id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False)
    user_id = Column(PKType, ForeignKey("users.user_id", onupdate="CASCADE", ondelete="SET NULL"), nullable=True)
    action_type = Column(String(100), nullable=False)
    input_data = Column(JSON, nullable=True)
    output_data = Column(JSON, nullable=True)
    status = Column(Enum("started", "succeeded", "failed", "needs_review", name="agent_log_status_enum"), nullable=False, default="started")
    model_name = Column(String(100), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow_naive)

    project = relationship("Project")
    user = relationship("User")


class Consolidation(Base):
    __tablename__ = "consolidations"

    consolidation_id = Column(PKType, primary_key=True, autoincrement=True)
    project_id = Column(PKType, ForeignKey("projects.project_id", onupdate="CASCADE", ondelete="CASCADE"), nullable=False)
    normalized_item = Column(String(180), nullable=False)
    specifications = Column(JSON, nullable=True)
    combined_quantity = Column(Numeric(12, 2), nullable=False, default=1)
    unit = Column(String(30), nullable=False, default="unit")
    selected_product_id = Column(PKType, ForeignKey("products.product_id", onupdate="CASCADE", ondelete="SET NULL"), nullable=True)
    selected_quotation_id = Column(PKType, ForeignKey("quotations.quotation_id", onupdate="CASCADE", ondelete="SET NULL"), nullable=True)
    estimated_unit_price = Column(Numeric(14, 2), nullable=True)
    estimated_total = Column(Numeric(14, 2), nullable=True)
    currency = Column(CHAR(3), nullable=False, default="PKR")
    team_breakdown = Column(JSON, nullable=False)
    compatibility_status = Column(
        Enum("compatible", "warning", "incompatible", name="compat_status_enum"),
        nullable=False,
        default="compatible",
    )
    warnings = Column(JSON, nullable=True)
    created_by = Column(PKType, ForeignKey("users.user_id", onupdate="CASCADE", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime, nullable=False, default=utcnow_naive)
