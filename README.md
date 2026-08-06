# Drone Data Management App

This is a Django drone data management app. It uses generated demo data rather than real flight data, but it provides a working interface for browsing and maintaining flight records.

![Drone Data Management App UI](Screenshot%202026-03-31%20171802.png)

## Highlights

- Auto-generated demo dataset with 250 deterministic flight records.
- Search across managed tables, including range searches such as `10..20` and `2024-01-01..2024-12-31`.
- Pagination and page-size controls for large tables.
- Flight create, update, and delete workflows with server-side validation.
- Summary stats for numeric columns in the current result set.
- Local-first setup using SQLite and a single Django dependency.

## Tech Stack

- Python 3.11+
- Django 5.2
- SQLite

## Getting Started

Create and activate a virtual environment:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

Install dependencies:

```powershell
pip install -r requirements.txt
```

Copy the example environment file if you want to customize settings:

```powershell
Copy-Item .env.example .env
```

Run migrations:

```powershell
python manage.py migrate
```

Start the development server:

```powershell
python manage.py runserver
```

Open the app at `http://127.0.0.1:8000/polls/` or `http://127.0.0.1:8000/polls/flights/`.

The demo dataset is created automatically the first time the flight manager page loads.

## Configuration

The project runs locally without environment variables. These optional variables are supported:

| Variable | Default | Description |
| --- | --- | --- |
| `DJANGO_SECRET_KEY` | Local development key | Secret key used by Django. Set this outside local development. |
| `DJANGO_DEBUG` | `True` | Set to `False` for production-like runs. |
| `DJANGO_ALLOWED_HOSTS` | Empty list | Comma-separated hostnames, for example `localhost,127.0.0.1`. |

## Testing

Run the Django test suite:

```powershell
python manage.py test
```

## Project Structure

```text
.
|-- manage.py
|-- mysite/                 # Django project settings and URL config
|-- polls/                  # Flight manager app
|   |-- templates/polls/    # Flight manager page
|   |-- tests.py            # App behavior tests
|   `-- views.py            # Demo schema, seed data, and UI handlers
|-- requirements.txt
`-- README.md
```

## Notes

- `db.sqlite3` is intentionally ignored so each developer can generate their own local demo database.
- The app uses raw SQL for the demo flight schema because the managed tables model a specific dataset layout rather than Django tutorial-style models.
