# Northbridge University Portal

A Django-based student portal prototype with student services, administrator
pages, and MySQL-backed data.

## Development setup

Follow [DATABASE_GUIDE.md](DATABASE_GUIDE.md) to configure Python, MySQL, and
the required environment variables, then apply migrations and seed development
data. The project requires `DJANGO_SECRET_KEY` and MySQL connection settings;
do not commit these values or the local database.

This is a development prototype, not a production deployment configuration.
