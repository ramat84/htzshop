SET SESSION sql_mode = 'STRICT_ALL_TABLES,NO_ENGINE_SUBSTITUTION';
START TRANSACTION;

SELECT 1 FROM htzshop.products LIMIT 0;

DELIMITER //
IF NOT EXISTS (
    SELECT 1
    FROM information_schema.TABLES
    WHERE TABLE_SCHEMA = 'htzshop' AND TABLE_NAME = 'products'
        AND TABLE_TYPE = 'BASE TABLE' AND ENGINE = 'InnoDB'
) OR 9 <> (
    SELECT COUNT(*)
    FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = 'htzshop' AND TABLE_NAME = 'products'
        AND (
            (COLUMN_NAME = 'id' AND DATA_TYPE = 'int'
                AND COLUMN_TYPE NOT LIKE '%unsigned%'
                AND IS_NULLABLE = 'NO' AND EXTRA LIKE '%auto_increment%'
                AND IS_GENERATED = 'NEVER')
            OR (COLUMN_NAME = 'price' AND DATA_TYPE = 'mediumint'
                AND COLUMN_TYPE NOT LIKE '%unsigned%'
                AND IS_NULLABLE = 'NO' AND IS_GENERATED = 'NEVER')
            OR (COLUMN_NAME IN ('name', 'image') AND DATA_TYPE = 'varchar'
                AND CHARACTER_MAXIMUM_LENGTH = 255 AND CHARACTER_SET_NAME = 'utf8mb4'
                AND IS_NULLABLE = 'NO' AND IS_GENERATED = 'NEVER')
            OR (COLUMN_NAME = 'description' AND DATA_TYPE = 'text'
                AND IS_NULLABLE = 'NO'
                AND CHARACTER_SET_NAME = 'utf8mb4' AND IS_GENERATED = 'NEVER')
            OR (COLUMN_NAME IN ('brand', 'category', 'subcategory', 'attributes')
                AND (
                    (COLUMN_NAME <> 'attributes' AND DATA_TYPE = 'varchar'
                        AND CHARACTER_MAXIMUM_LENGTH = 255)
                    OR (COLUMN_NAME = 'attributes' AND DATA_TYPE = 'text')
                )
                AND CHARACTER_SET_NAME = 'utf8mb4' AND IS_NULLABLE = 'NO'
                AND COLUMN_DEFAULT = "''" AND EXTRA = '' AND IS_GENERATED = 'NEVER')
        )
) OR EXISTS (
    SELECT 1
    FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = 'htzshop' AND TABLE_NAME = 'products'
        AND COLUMN_NAME NOT IN (
            'id', 'name', 'price', 'image', 'description',
            'brand', 'category', 'subcategory', 'attributes'
        )
        AND (
            EXTRA LIKE '%on update%' OR IS_GENERATED <> 'NEVER'
            OR (IS_NULLABLE = 'NO' AND COLUMN_DEFAULT IS NULL)
        )
) OR NOT EXISTS (
    SELECT 1
    FROM information_schema.STATISTICS
    WHERE TABLE_SCHEMA = 'htzshop' AND TABLE_NAME = 'products' AND INDEX_NAME = 'PRIMARY'
    GROUP BY INDEX_NAME
    HAVING COUNT(*) = 1 AND MIN(COLUMN_NAME) = 'id'
) OR EXISTS (
    SELECT 1
    FROM information_schema.STATISTICS
    WHERE TABLE_SCHEMA = 'htzshop' AND TABLE_NAME = 'products'
        AND NON_UNIQUE = 0 AND INDEX_NAME <> 'PRIMARY'
) OR 2 <> (
    SELECT COUNT(DISTINCT column_name)
    FROM (
        SELECT MIN(COLUMN_NAME) AS column_name
        FROM information_schema.STATISTICS
        WHERE TABLE_SCHEMA = 'htzshop' AND TABLE_NAME = 'products' AND INDEX_TYPE = 'FULLTEXT'
        GROUP BY INDEX_NAME
        HAVING COUNT(*) = 1
    ) AS fulltext_columns
    WHERE column_name IN ('name', 'description')
) OR EXISTS (
    SELECT 1
    FROM information_schema.TRIGGERS
    WHERE EVENT_OBJECT_SCHEMA = 'htzshop' AND EVENT_OBJECT_TABLE = 'products'
) THEN
    SIGNAL SQLSTATE '45000' SET MESSAGE_TEXT = 'HTZSHOP_IMPORT_INCOMPATIBLE_SCHEMA';
END IF//
DELIMITER ;
