CREATE DATABASE IF NOT EXISTS htzshop
    CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS htzshop.products (
    id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    price MEDIUMINT NOT NULL,
    image VARCHAR(255) NOT NULL,
    description TEXT NOT NULL,
    keywords VARCHAR(512) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
    english_description VARCHAR(1024) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
    FULLTEXT KEY products_name_fulltext (name),
    FULLTEXT KEY products_description_fulltext (description)
) ENGINE=InnoDB DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

ALTER TABLE htzshop.products
    ADD COLUMN IF NOT EXISTS brand VARCHAR(255) NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS category VARCHAR(255) NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS subcategory VARCHAR(255) NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS attributes TEXT NOT NULL DEFAULT '';

SET @enrichment_schema = IF(
    (SELECT COUNT(*) FROM information_schema.COLUMNS
     WHERE TABLE_SCHEMA = 'htzshop' AND TABLE_NAME = 'products'
       AND COLUMN_NAME IN ('keywords', 'english_description')) = 2,
    'DO 0',
    'ALTER TABLE htzshop.products
        ADD COLUMN IF NOT EXISTS keywords VARCHAR(512) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
        ADD COLUMN IF NOT EXISTS english_description VARCHAR(1024) COLLATE utf8mb4_unicode_ci DEFAULT NULL,
        ALGORITHM=COPY, LOCK=SHARED'
);
PREPARE enrichment_schema FROM @enrichment_schema;
EXECUTE enrichment_schema;
DEALLOCATE PREPARE enrichment_schema;
