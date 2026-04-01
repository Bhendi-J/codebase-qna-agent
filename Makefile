PYTHON ?= .venv/bin/python

.PHONY: install-backend install-frontend dev backend frontend

install-backend:
	cd backend && $(PYTHON) -m pip install -r requirements.txt

install-frontend:
	cd frontend && npm install

backend:
	$(PYTHON) backend/app.py

frontend:
	cd frontend && npm run dev

dev:
	@set -e; \
	trap 'kill 0' INT TERM EXIT; \
	$(PYTHON) backend/app.py & \
	cd frontend && npm run dev
