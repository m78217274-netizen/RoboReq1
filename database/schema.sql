-- RoboReq database schema
-- MySQL 8.0+ | InnoDB | utf8mb4
-- This script creates an empty database structure. Add demo records after import.

CREATE DATABASE IF NOT EXISTS roboreq_db
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_0900_ai_ci;

USE roboreq_db;

-- 1. Organizations
CREATE TABLE IF NOT EXISTS organizations (
    organization_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(150) NOT NULL,
    organization_type VARCHAR(60) NULL,
    email VARCHAR(150) NULL,
    phone VARCHAR(30) NULL,
    address TEXT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_organizations_email (email)
) ENGINE=InnoDB;

-- 2. Users. Store a securely generated password hash, never a plain-text password.
CREATE TABLE IF NOT EXISTS users (
    user_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    organization_id BIGINT UNSIGNED NOT NULL,
    full_name VARCHAR(120) NOT NULL,
    email VARCHAR(150) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    role ENUM('admin','project_manager','team_lead','member','approver') NOT NULL DEFAULT 'member',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    UNIQUE KEY uq_users_email (email),
    KEY idx_users_organization (organization_id),
    CONSTRAINT fk_users_organization FOREIGN KEY (organization_id)
        REFERENCES organizations(organization_id)
        ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB;

-- 3. Projects
CREATE TABLE IF NOT EXISTS projects (
    project_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    organization_id BIGINT UNSIGNED NOT NULL,
    project_name VARCHAR(160) NOT NULL,
    description TEXT NULL,
    project_type VARCHAR(80) NULL,
    status ENUM('draft','active','completed','archived') NOT NULL DEFAULT 'draft',
    start_date DATE NULL,
    end_date DATE NULL,
    created_by BIGINT UNSIGNED NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    KEY idx_projects_organization (organization_id),
    KEY idx_projects_created_by (created_by),
    CONSTRAINT fk_projects_organization FOREIGN KEY (organization_id)
        REFERENCES organizations(organization_id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_projects_creator FOREIGN KEY (created_by)
        REFERENCES users(user_id)
        ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB;

-- 4. Teams within projects
CREATE TABLE IF NOT EXISTS teams (
    team_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    project_id BIGINT UNSIGNED NOT NULL,
    team_name VARCHAR(120) NOT NULL,
    description TEXT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_team_name_per_project (project_id, team_name),
    CONSTRAINT fk_teams_project FOREIGN KEY (project_id)
        REFERENCES projects(project_id)
        ON UPDATE CASCADE ON DELETE CASCADE
) ENGINE=InnoDB;

-- 5. Many-to-many relationship between users and teams
CREATE TABLE IF NOT EXISTS team_members (
    team_member_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    team_id BIGINT UNSIGNED NOT NULL,
    user_id BIGINT UNSIGNED NOT NULL,
    team_role ENUM('lead','member') NOT NULL DEFAULT 'member',
    joined_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_team_user (team_id, user_id),
    KEY idx_team_members_user (user_id),
    CONSTRAINT fk_team_members_team FOREIGN KEY (team_id)
        REFERENCES teams(team_id)
        ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_team_members_user FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON UPDATE CASCADE ON DELETE CASCADE
) ENGINE=InnoDB;

-- 6. Requirements submitted by teams
CREATE TABLE IF NOT EXISTS requirements (
    requirement_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    team_id BIGINT UNSIGNED NOT NULL,
    submitted_by BIGINT UNSIGNED NOT NULL,
    item_name VARCHAR(180) NOT NULL,
    description TEXT NULL,
    specifications JSON NULL,
    quantity DECIMAL(12,2) NOT NULL DEFAULT 1.00,
    unit VARCHAR(30) NOT NULL DEFAULT 'unit',
    priority ENUM('low','normal','high','urgent') NOT NULL DEFAULT 'normal',
    needed_by DATE NULL,
    status ENUM('submitted','under_review','consolidated','rejected','fulfilled') NOT NULL DEFAULT 'submitted',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    KEY idx_requirements_team (team_id),
    KEY idx_requirements_submitter (submitted_by),
    KEY idx_requirements_status (status),
    CONSTRAINT chk_requirement_quantity CHECK (quantity > 0),
    CONSTRAINT fk_requirements_team FOREIGN KEY (team_id)
        REFERENCES teams(team_id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_requirements_submitter FOREIGN KEY (submitted_by)
        REFERENCES users(user_id)
        ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB;

-- 7. Suppliers
CREATE TABLE IF NOT EXISTS suppliers (
    supplier_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    organization_id BIGINT UNSIGNED NOT NULL,
    supplier_name VARCHAR(160) NOT NULL,
    contact_name VARCHAR(120) NULL,
    email VARCHAR(150) NULL,
    phone VARCHAR(30) NULL,
    website VARCHAR(255) NULL,
    address TEXT NULL,
    verification_status ENUM('unverified','pending','verified','rejected') NOT NULL DEFAULT 'unverified',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    KEY idx_suppliers_organization (organization_id),
    KEY idx_suppliers_name (supplier_name),
    CONSTRAINT fk_suppliers_organization FOREIGN KEY (organization_id)
        REFERENCES organizations(organization_id)
        ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB;

-- 8. Products offered by suppliers
CREATE TABLE IF NOT EXISTS products (
    product_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    supplier_id BIGINT UNSIGNED NOT NULL,
    product_name VARCHAR(180) NOT NULL,
    category VARCHAR(100) NULL,
    description TEXT NULL,
    specifications JSON NULL,
    product_url VARCHAR(500) NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    KEY idx_products_supplier (supplier_id),
    KEY idx_products_name (product_name),
    CONSTRAINT fk_products_supplier FOREIGN KEY (supplier_id)
        REFERENCES suppliers(supplier_id)
        ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB;

-- 9. Supplier quotations / price observations for products
CREATE TABLE IF NOT EXISTS quotations (
    quotation_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    product_id BIGINT UNSIGNED NOT NULL,
    unit_price DECIMAL(14,2) NOT NULL,
    currency CHAR(3) NOT NULL DEFAULT 'PKR',
    available_quantity DECIMAL(12,2) NULL,
    availability_status ENUM('in_stock','limited','out_of_stock','unknown') NOT NULL DEFAULT 'unknown',
    shipping_cost DECIMAL(14,2) NULL,
    source_url VARCHAR(500) NULL,
    quoted_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
    valid_until DATE NULL,
    notes TEXT NULL,
    KEY idx_quotations_product (product_id),
    KEY idx_quotations_date (quoted_at),
    CONSTRAINT chk_quotation_price CHECK (unit_price >= 0),
    CONSTRAINT fk_quotations_product FOREIGN KEY (product_id)
        REFERENCES products(product_id)
        ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB;

-- 10. Consolidated requisitions for a project
CREATE TABLE IF NOT EXISTS requisitions (
    requisition_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    project_id BIGINT UNSIGNED NOT NULL,
    requisition_code VARCHAR(40) NOT NULL,
    created_by BIGINT UNSIGNED NOT NULL,
    approved_by BIGINT UNSIGNED NULL,
    status ENUM('draft','pending_approval','approved','rejected','ordered','completed','cancelled') NOT NULL DEFAULT 'draft',
    currency CHAR(3) NOT NULL DEFAULT 'PKR',
    estimated_total DECIMAL(14,2) NOT NULL DEFAULT 0.00,
    notes TEXT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    approved_at DATETIME NULL,
    UNIQUE KEY uq_requisition_code (requisition_code),
    KEY idx_requisitions_project (project_id),
    KEY idx_requisitions_status (status),
    CONSTRAINT chk_requisition_total CHECK (estimated_total >= 0),
    CONSTRAINT fk_requisitions_project FOREIGN KEY (project_id)
        REFERENCES projects(project_id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_requisitions_creator FOREIGN KEY (created_by)
        REFERENCES users(user_id)
        ON UPDATE CASCADE ON DELETE RESTRICT,
    CONSTRAINT fk_requisitions_approver FOREIGN KEY (approved_by)
        REFERENCES users(user_id)
        ON UPDATE CASCADE ON DELETE SET NULL
) ENGINE=InnoDB;

-- 11. Items included in a requisition
CREATE TABLE IF NOT EXISTS requisition_items (
    requisition_item_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    requisition_id BIGINT UNSIGNED NOT NULL,
    product_id BIGINT UNSIGNED NULL,
    selected_quotation_id BIGINT UNSIGNED NULL,
    item_name_snapshot VARCHAR(180) NOT NULL,
    description TEXT NULL,
    quantity DECIMAL(12,2) NOT NULL DEFAULT 1.00,
    unit VARCHAR(30) NOT NULL DEFAULT 'unit',
    unit_price DECIMAL(14,2) NULL,
    currency CHAR(3) NOT NULL DEFAULT 'PKR',
    line_total DECIMAL(14,2) NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    KEY idx_requisition_items_requisition (requisition_id),
    KEY idx_requisition_items_product (product_id),
    CONSTRAINT chk_requisition_item_quantity CHECK (quantity > 0),
    CONSTRAINT chk_requisition_item_price CHECK (unit_price IS NULL OR unit_price >= 0),
    CONSTRAINT fk_requisition_items_requisition FOREIGN KEY (requisition_id)
        REFERENCES requisitions(requisition_id)
        ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_requisition_items_product FOREIGN KEY (product_id)
        REFERENCES products(product_id)
        ON UPDATE CASCADE ON DELETE SET NULL,
    CONSTRAINT fk_requisition_items_quotation FOREIGN KEY (selected_quotation_id)
        REFERENCES quotations(quotation_id)
        ON UPDATE CASCADE ON DELETE SET NULL
) ENGINE=InnoDB;

-- 12. Audit trail for AI agent actions and outputs
CREATE TABLE IF NOT EXISTS agent_logs (
    agent_log_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    project_id BIGINT UNSIGNED NOT NULL,
    user_id BIGINT UNSIGNED NULL,
    action_type VARCHAR(100) NOT NULL,
    input_data JSON NULL,
    output_data JSON NULL,
    status ENUM('started','succeeded','failed','needs_review') NOT NULL DEFAULT 'started',
    model_name VARCHAR(100) NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    KEY idx_agent_logs_project (project_id),
    KEY idx_agent_logs_user (user_id),
    KEY idx_agent_logs_created (created_at),
    CONSTRAINT fk_agent_logs_project FOREIGN KEY (project_id)
        REFERENCES projects(project_id)
        ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_agent_logs_user FOREIGN KEY (user_id)
        REFERENCES users(user_id)
        ON UPDATE CASCADE ON DELETE SET NULL
) ENGINE=InnoDB;

-- Verify the tables created:
SHOW TABLES;
