# SalesDoctor Backend

Python backend for SalesDoctor. Backlog and build status: see `docs/`.

## Getting Started

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # fill in AINATIVE_PROJECT_ID / AINATIVE_API_KEY
```

## Running

```bash
uvicorn app.main:app --reload
```

## Testing

```bash
pytest
```
