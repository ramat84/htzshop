CREATE DATABASE IF NOT EXISTS htzshop
    CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS htzshop.products (
    id INT NOT NULL AUTO_INCREMENT PRIMARY KEY,
    name VARCHAR(255) NOT NULL,
    price MEDIUMINT NOT NULL,
    image VARCHAR(255) NOT NULL,
    description TEXT NOT NULL,
    FULLTEXT KEY products_name_fulltext (name),
    FULLTEXT KEY products_description_fulltext (description)
) ENGINE=InnoDB DEFAULT CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
