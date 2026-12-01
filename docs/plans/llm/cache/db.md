# Database planning decisions

| Question | Answer | Source |
|---|---|---|
| Which pipeline mode? | User involved | User |
| May the host importer use Docker Compose with the database port private? | Yes, use Docker Compose | User |
| Does the supplied CSV contain a price column? | Yes, `catalog_no_prices.csv` has `price` | User and local CSV inspection |
| Are prices populated and integer-valued in the current catalog? | Yes, across all 1,000 records | Local CSV inspection |
| Does the required description fit in 255 characters? | The longest current description is 264 characters | Local CSV inspection |
