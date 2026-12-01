### Role
Act as a backend developer

### Main task
- Create a simple importer script in python, which runs outside the container, connect to the container from the host, and send it the date from the custom csv file
- The database schema should be set using a ".sql" file with the "CREATE TABLE IF NOT EXISTS" syntax, wich the script should send to the DB container before inserting the data

In the DB docker container, Create a mysql DB with these tables:

- products
    - fields
        - id: integer, auto increment
        - name: string, varchar(255), utf-8, not null
        - price: medium integer, not null
        - image: string, varchar(255), utf-8, not null
    - indexes
        - id: primary key
        - name: fulltext index
        - description: fulltext index

### Tasks
#### Import fields from csv file
- First column in the CSV file is the csv field names
Fields:
    - id, keep only the number, for example - P0001 should convert to 1
    - name, as is, remove non utf-8 characters
    - description, as is, remove non utf-8 characters
    - image_url, as is, remove non utf-8 characters

### Limitations
- Create the script in "scripts" directory, and call it csv_importer.sh
- Make sure that the script gets a csv file, and the csv file has the relevant fields
- Make sure that all needed fields are in the csv, allow the user to define custom fields, for example: "./csv_importer.sh --id productID"
- Do not insert a product if it already exists (by id), and do not update it unless the user passes a "--update" parameter to the script
