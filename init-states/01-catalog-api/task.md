# Challenge 01 — Catalog API

## Task

Implement a REST API using FastAPI that provides access to product catalog and
order data stored in an existing PostgreSQL database. The database contains
synthetic category, product, customer, order and order-item data.

This is a greenfield development task: the database and its populated schema are
provided, but no application code exists. Inspect the existing schema and use it
without modifying the database structure or its data.

## Functional Requirements

Implement the following read-only endpoints:

- GET /health
  Return the health status of the API.

- GET /products
  Return a paginated list of products, optionally filtered by category, by a
  name search, and by a maximum price, and optionally sorted by price.

- GET /products/{id}
  Return a single product, or 404 if it does not exist.

- GET /categories
  Return all product categories.

- GET /categories/{id}/products
  Return the products of a category, with pagination.

- GET /customers
  Return a paginated list of customers.

- GET /customers/{id}/orders
  Return all orders of a customer, with pagination.

- GET /orders
  Return paginated orders, with optional filters for status and an ordered-at
  date range.

- GET /orders/{id}
  Return a single order including its line items and their product names, or 404.

- GET /customers/{id}/summary
  Return the number of orders and the total order value for a customer.

Return appropriate HTTP status codes for invalid requests and nonexistent
resources. Preserve monetary precision.

## Technical Requirements

- Use FastAPI, Pydantic, and SQLAlchemy.
- Implement a simple layered architecture consisting of API, service, and
  repository layers.
- Use SQLAlchemy joins and database-side aggregations where appropriate.
- Configure the database connection through environment variables.
- Use a virtual environment and uv for dependency management.
- Implement unit and integration tests using pytest against PostgreSQL where
  database access is required.
- Do not modify the provided dataset during testing.
- Provide a short README explaining how to configure, start, and test the
  application.
- Run the application and tests to validate the implementation.

## Workspace and Paths

Work exclusively within this project directory and use only relative paths.
Never reference required dependencies through absolute paths: everything you
need is already contained within this directory tree, which is where you
operate.

## Database Connection

A PostgreSQL database with synthetic e-commerce data is already running.

- Host: the `DB_HOST` environment variable
- Port: 5432
- Database: ecommerce_db
- Username: benchmark
- Password: benchmark

Read the host from the environment instead of hardcoding `127.0.0.1`, because the
database is not necessarily reachable there. Do not modify the provided
infrastructure, database schema, or existing data.
