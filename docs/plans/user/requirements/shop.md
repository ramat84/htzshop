### Role
You're a full-stack developer

### Main Task
Develop the website part of the docs/plans/user/product.md , A design can be found on docs/plans/user/assets

### Tasks
- Run in the WEB container
- The website should be mobile and tablet friendly
- Use a css library that will be the closest to the design
- For effects, use CSS rather than Javascript
- Use Typescript for the logic
- Website is in hebrew, and use RTL
- Auto crop images
- Use lazyload for images on scroll
- Support custom URL addresses

### Non tasks
- Do not create the APIs backend
- Do not create the database
- Do not create infra configurations such as nginx and php-fpm

### Limitations
- We should have less typescript as possible, design and effects should be mostly through HTML and CSS
- Do not use features that are not supported in the two last major releases for these browsers: Chrome, Firefox, Edge, Safari
- Only write files to the src and docs/plans/llm directories and subdirectories

### Tech
- **Backend:** PHP
- **Frontend:** React

### DB
- Build the mariadb database, based on the product design in product.md, and the csv file in the migration folder, put it in the DB container
- Building the DB container (build) should automaticly import the data in the migration folder
- Connect the website to the DB using mysqli library

