-- RoboReq Incremental Migration 001
-- Safe, non-destructive additive changes preserving all existing tables, columns, and data from schema.sql.
-- Run after importing database/schema.sql.

USE roboreq_db;

-- 1. Link quotations optionally to a requirement for direct traceability
SET @col_exists := (
  SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'quotations' AND COLUMN_NAME = 'requirement_id'
);
SET @sql := IF(@col_exists = 0,
  'ALTER TABLE quotations ADD COLUMN requirement_id BIGINT UNSIGNED NULL AFTER product_id, ADD KEY idx_quotations_requirement (requirement_id), ADD CONSTRAINT fk_quotations_requirement FOREIGN KEY (requirement_id) REFERENCES requirements(requirement_id) ON UPDATE CASCADE ON DELETE SET NULL',
  'SELECT 1'
);
PREPARE stmt FROM @sql;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;

-- 2. Add workflow_status and structured ai_analysis JSON on requirements
SET @col_exists := (
  SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'requirements' AND COLUMN_NAME = 'workflow_status'
);
SET @sql := IF(@col_exists = 0,
  'ALTER TABLE requirements ADD COLUMN workflow_status VARCHAR(60) NOT NULL DEFAULT ''pending_analysis'' AFTER status, ADD COLUMN ai_analysis JSON NULL AFTER specifications, ADD COLUMN reference_note VARCHAR(500) NULL AFTER description',
  'SELECT 1'
);
PREPARE stmt FROM @sql;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;

-- 3. Add team/requirement traceability fields to requisition_items
SET @col_exists := (
  SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'requisition_items' AND COLUMN_NAME = 'requirement_id'
);
SET @sql := IF(@col_exists = 0,
  'ALTER TABLE requisition_items ADD COLUMN requirement_id BIGINT UNSIGNED NULL AFTER selected_quotation_id, ADD COLUMN source_requirements JSON NULL AFTER description, ADD CONSTRAINT fk_requisition_items_requirement FOREIGN KEY (requirement_id) REFERENCES requirements(requirement_id) ON UPDATE CASCADE ON DELETE SET NULL',
  'SELECT 1'
);
PREPARE stmt FROM @sql;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;

-- 4. Store consolidation batches without modifying original team requirements
CREATE TABLE IF NOT EXISTS consolidations (
    consolidation_id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    project_id BIGINT UNSIGNED NOT NULL,
    normalized_item VARCHAR(180) NOT NULL,
    specifications JSON NULL,
    combined_quantity DECIMAL(12,2) NOT NULL DEFAULT 1.00,
    unit VARCHAR(30) NOT NULL DEFAULT 'unit',
    selected_product_id BIGINT UNSIGNED NULL,
    selected_quotation_id BIGINT UNSIGNED NULL,
    estimated_unit_price DECIMAL(14,2) NULL,
    estimated_total DECIMAL(14,2) NULL,
    currency CHAR(3) NOT NULL DEFAULT 'PKR',
    team_breakdown JSON NOT NULL,
    compatibility_status ENUM('compatible','warning','incompatible') NOT NULL DEFAULT 'compatible',
    warnings JSON NULL,
    created_by BIGINT UNSIGNED NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    KEY idx_consolidations_project (project_id),
    CONSTRAINT fk_consolidations_project FOREIGN KEY (project_id)
        REFERENCES projects(project_id)
        ON UPDATE CASCADE ON DELETE CASCADE,
    CONSTRAINT fk_consolidations_product FOREIGN KEY (selected_product_id)
        REFERENCES products(product_id)
        ON UPDATE CASCADE ON DELETE SET NULL,
    CONSTRAINT fk_consolidations_quotation FOREIGN KEY (selected_quotation_id)
        REFERENCES quotations(quotation_id)
        ON UPDATE CASCADE ON DELETE SET NULL,
    CONSTRAINT fk_consolidations_creator FOREIGN KEY (created_by)
        REFERENCES users(user_id)
        ON UPDATE CASCADE ON DELETE SET NULL
) ENGINE=InnoDB;
