"""Database engine, session lifecycle, schema initialization, and demo seeding."""

from contextlib import contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import declarative_base, sessionmaker
from werkzeug.security import generate_password_hash

from config import Config

Base = declarative_base()

_engine = None
_SessionLocal = None


def get_engine(database_url: str | None = None):
    """Create or return the SQLAlchemy engine."""
    global _engine, _SessionLocal
    url = database_url or Config.DATABASE_URL
    if _engine is not None and str(_engine.url) == url:
        return _engine

    connect_args = {}
    engine_kwargs = {"pool_pre_ping": True, "echo": Config.SQLALCHEMY_ECHO}
    if url.startswith("sqlite"):
        connect_args["check_same_thread"] = False
    else:
        engine_kwargs["pool_recycle"] = 1800

    _engine = create_engine(url, connect_args=connect_args, **engine_kwargs)

    if url.startswith("sqlite"):
        @event.listens_for(_engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    _SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=_engine)
    return _engine


def get_session():
    """Return a new SQLAlchemy session."""
    if _SessionLocal is None:
        get_engine()
    return _SessionLocal()


@contextmanager
def session_scope():
    """Provide a transactional scope around a series of operations."""
    session = get_session()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def init_db(database_url: str | None = None, seed_demo: bool | None = None) -> None:
    """Initialize tables if absent and optionally seed demo records."""
    import models.entities  # noqa: F401 - register all ORM models

    engine = get_engine(database_url)
    Base.metadata.create_all(bind=engine)

    # Ensure additive columns exist on pre-existing MySQL databases created from schema.sql alone
    _ensure_additive_columns(engine)

    should_seed = Config.AUTO_SEED_DEMO if seed_demo is None else seed_demo
    if should_seed:
        seed_demo_data()


def _ensure_additive_columns(engine) -> None:
    """Safely add non-destructive enhancement columns if running against raw schema.sql."""
    dialect = engine.dialect.name
    if dialect != "mysql":
        return

    checks = [
        (
            "quotations",
            "requirement_id",
            "ALTER TABLE quotations ADD COLUMN requirement_id BIGINT UNSIGNED NULL AFTER product_id, "
            "ADD KEY idx_quotations_requirement (requirement_id)",
        ),
        (
            "requirements",
            "workflow_status",
            "ALTER TABLE requirements ADD COLUMN workflow_status VARCHAR(60) NOT NULL DEFAULT 'pending_analysis' AFTER status, "
            "ADD COLUMN ai_analysis JSON NULL AFTER specifications, "
            "ADD COLUMN reference_note VARCHAR(500) NULL AFTER description",
        ),
        (
            "requisition_items",
            "requirement_id",
            "ALTER TABLE requisition_items ADD COLUMN requirement_id BIGINT UNSIGNED NULL AFTER selected_quotation_id, "
            "ADD COLUMN source_requirements JSON NULL AFTER description",
        ),
    ]
    with engine.begin() as conn:
        for table_name, col_name, alter_sql in checks:
            exists = conn.execute(
                text(
                    "SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS "
                    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = :tbl AND COLUMN_NAME = :col"
                ),
                {"tbl": table_name, "col": col_name},
            ).scalar()
            if not exists:
                conn.execute(text(alter_sql))


def seed_demo_data() -> None:
    """Populate initial demo organization, users, and sample Sumo Robot competition data if DB is empty."""
    from models.entities import (
        AgentLog,
        Organization,
        Product,
        Project,
        Quotation,
        Requirement,
        Requisition,
        RequisitionItem,
        Supplier,
        Team,
        TeamMember,
        User,
    )

    with session_scope() as db:
        if db.query(Organization).count() > 0:
            return

        org = Organization(
            name="RoboReq Workspace",
            organization_type="Educational / Robotics Lab",
            email="procurement@roboreq.pk",
            phone="+92-51-111-7626",
            address="Islamabad, Pakistan",
        )
        db.add(org)
        db.flush()

        admin_user = User(
            organization_id=org.organization_id,
            full_name="Workspace Admin",
            email="admin@roboreq.pk",
            password_hash=generate_password_hash("password123"),
            role="admin",
            is_active=True,
        )
        lead_user = User(
            organization_id=org.organization_id,
            full_name="Bilal Ahmed",
            email="lead@roboreq.pk",
            password_hash=generate_password_hash("password123"),
            role="project_manager",
            is_active=True,
        )
        reviewer_user = User(
            organization_id=org.organization_id,
            full_name="Ayesha Khan",
            email="finance@roboreq.pk",
            password_hash=generate_password_hash("password123"),
            role="approver",
            is_active=True,
        )
        db.add_all([admin_user, lead_user, reviewer_user])
        db.flush()

        project = Project(
            organization_id=org.organization_id,
            project_name="School Sumo Robot Competition 2026",
            description="Consolidated robotics procurement for participating Sumo Robot teams.",
            project_type="Robotics Competition",
            status="active",
            start_date=date(2026, 12, 1),
            end_date=date(2026, 12, 22),
            created_by=admin_user.user_id,
        )
        db.add(project)
        db.flush()

        team_a = Team(project_id=project.project_id, team_name="Team A — MechaStriker", description="Heavyweight Sumo bot")
        team_b = Team(project_id=project.project_id, team_name="Team B — TitanBots", description="High-torque Sumo bot")
        team_c = Team(project_id=project.project_id, team_name="Team C — ApexDrive", description="Autonomous sensor Sumo bot")
        db.add_all([team_a, team_b, team_c])
        db.flush()

        db.add_all([
            TeamMember(team_id=team_a.team_id, user_id=lead_user.user_id, team_role="lead"),
            TeamMember(team_id=team_b.team_id, user_id=lead_user.user_id, team_role="member"),
            TeamMember(team_id=team_c.team_id, user_id=admin_user.user_id, team_role="lead"),
        ])

        req_a1 = Requirement(
            team_id=team_a.team_id,
            submitted_by=lead_user.user_id,
            item_name="12V DC Gear Motor (300 RPM)",
            description="High torque 12V DC gear motor for Sumo robot wheel drive",
            specifications={"voltage": "12V", "rpm": "300 RPM", "intended_use": "Sumo robot drive"},
            quantity=Decimal("2.00"),
            unit="units",
            priority="high",
            status="submitted",
            workflow_status="pending_analysis",
        )
        req_b1 = Requirement(
            team_id=team_b.team_id,
            submitted_by=lead_user.user_id,
            item_name="12V 300RPM DC Geared Motor",
            description="4-wheel drive Sumo robot motors, 12V 300 RPM",
            specifications={"voltage": "12V", "rpm": "300 RPM", "intended_use": "Sumo robot drive"},
            quantity=Decimal("4.00"),
            unit="units",
            priority="high",
            status="submitted",
            workflow_status="pending_analysis",
        )
        req_c1 = Requirement(
            team_id=team_c.team_id,
            submitted_by=admin_user.user_id,
            item_name="DC Gear Motor 12V 300 RPM",
            description="Drive motors for autonomous Sumo bot",
            specifications={"voltage": "12V", "rpm": "300 RPM", "intended_use": "Sumo robot drive"},
            quantity=Decimal("2.00"),
            unit="units",
            priority="normal",
            status="submitted",
            workflow_status="pending_analysis",
        )
        req_a2 = Requirement(
            team_id=team_a.team_id,
            submitted_by=lead_user.user_id,
            item_name="BTS7960 43A Motor Driver",
            description="High-current dual H-bridge motor driver module",
            specifications={"current_rating": "43A", "voltage": "6V-27V"},
            quantity=Decimal("1.00"),
            unit="units",
            priority="normal",
            status="under_review",
            workflow_status="research_completed",
        )
        db.add_all([req_a1, req_b1, req_c1, req_a2])
        db.flush()

        sup_hallroad = Supplier(
            organization_id=org.organization_id,
            supplier_name="HallRoad.org",
            contact_name="Sales Desk",
            email="sales@hallroad.org",
            phone="+92-42-37240000",
            website="https://hallroad.org",
            address="Hall Road, Lahore, Pakistan",
            verification_status="pending",
        )
        sup_evselectro = Supplier(
            organization_id=org.organization_id,
            supplier_name="EVS Electro",
            contact_name="Support Team",
            email="info@evselectro.com",
            phone="+92-300-8450000",
            website="https://evselectro.com",
            address="Lahore, Pakistan",
            verification_status="pending",
        )
        sup_digilog = Supplier(
            organization_id=org.organization_id,
            supplier_name="Digilog.pk",
            contact_name="Procurement Desk",
            email="orders@digilog.pk",
            phone="+92-321-4000000",
            website="https://digilog.pk",
            address="Lahore, Pakistan",
            verification_status="verified",
        )
        db.add_all([sup_hallroad, sup_evselectro, sup_digilog])
        db.flush()

        prod_motor_hr = Product(
            supplier_id=sup_hallroad.supplier_id,
            product_name="12V 300RPM High Torque DC Gear Motor",
            category="Motors & Actuators",
            description="Metal gear DC motor suitable for Sumo robotics",
            specifications={"voltage": "12V", "rpm": "300 RPM", "shaft": "6mm D-shaft"},
            product_url="https://hallroad.org/search?q=12V+300RPM+DC+gear+motor",
        )
        prod_driver_dl = Product(
            supplier_id=sup_digilog.supplier_id,
            product_name="BTS7960B 43A High Power Motor Driver Module",
            category="Motor Drivers",
            description="43A H-Bridge motor driver compatible with Arduino PWM",
            specifications={"voltage": "5.5V-27V", "max_current": "43A"},
            product_url="https://digilog.pk/?s=BTS7960",
        )
        db.add_all([prod_motor_hr, prod_driver_dl])
        db.flush()

        now = datetime.now(timezone.utc).replace(tzinfo=None)
        quo_motor = Quotation(
            product_id=prod_motor_hr.product_id,
            requirement_id=req_a1.requirement_id,
            unit_price=Decimal("2450.00"),
            currency="PKR",
            available_quantity=Decimal("25.00"),
            availability_status="in_stock",
            shipping_cost=Decimal("250.00"),
            source_url="https://hallroad.org/search?q=12V+300RPM+DC+gear+motor",
            quoted_at=now,
            notes="Catalog listing observation; verify bulk stock before PO.",
        )
        quo_driver = Quotation(
            product_id=prod_driver_dl.product_id,
            requirement_id=req_a2.requirement_id,
            unit_price=Decimal("1850.00"),
            currency="PKR",
            available_quantity=Decimal("15.00"),
            availability_status="in_stock",
            shipping_cost=Decimal("200.00"),
            source_url="https://digilog.pk/?s=BTS7960",
            quoted_at=now,
            notes="Verified catalog listing.",
        )
        db.add_all([quo_motor, quo_driver])
        db.flush()

        reqn = Requisition(
            project_id=project.project_id,
            requisition_code="RQN-001",
            created_by=lead_user.user_id,
            status="pending_approval",
            currency="PKR",
            estimated_total=Decimal("19600.00"),
            notes="Initial Sumo Robot DC Gear Motor draft requisition awaiting admin approval.",
        )
        db.add(reqn)
        db.flush()

        db.add(
            RequisitionItem(
                requisition_id=reqn.requisition_id,
                product_id=prod_motor_hr.product_id,
                selected_quotation_id=quo_motor.quotation_id,
                requirement_id=req_a1.requirement_id,
                item_name_snapshot="12V 300RPM High Torque DC Gear Motor",
                description="Consolidated across Team A (2), Team B (4), Team C (2)",
                source_requirements=[
                    {"team": "Team A — MechaStriker", "requirement_id": req_a1.requirement_id, "quantity": 2},
                    {"team": "Team B — TitanBots", "requirement_id": req_b1.requirement_id, "quantity": 4},
                    {"team": "Team C — ApexDrive", "requirement_id": req_c1.requirement_id, "quantity": 2},
                ],
                quantity=Decimal("8.00"),
                unit="units",
                unit_price=Decimal("2450.00"),
                currency="PKR",
                line_total=Decimal("19600.00"),
            )
        )

        db.add(
            AgentLog(
                project_id=project.project_id,
                user_id=admin_user.user_id,
                action_type="workspace_initialized",
                input_data={"project": project.project_name},
                output_data={"message": "Initial Sumo Robot Competition workspace seeded"},
                status="succeeded",
                model_name="system-init",
            )
        )
