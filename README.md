# RAG Codebase Q&A (React + Flask)

This project is now split into separate frontend and backend services:

- `frontend/` - React (Vite) web app
- `backend/` - Flask API for indexing and querying repositories

## Backend setup

```bash
cd backend
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

Backend starts at `http://localhost:5000`.

## Frontend setup

```bash
cd frontend
npm install
cp .env.example .env
npm run dev
```

Frontend starts at `http://localhost:5173` and calls the backend using `VITE_API_BASE`.

## Run both services together

From project root:

```bash
make install-backend
make install-frontend
make dev
```

This starts:

- backend at `http://localhost:5000`
- frontend at `http://localhost:5173`

## API routes

- `POST /index`
  - body: `{ "repo_url": "https://github.com/pallets/flask" }`
- `POST /query`
  - body: `{ "repo_id": "...", "question": "..." }`

## Notes

- Legacy root Streamlit/Flask files were removed.
- Use `backend/` and `frontend/` for all development.
