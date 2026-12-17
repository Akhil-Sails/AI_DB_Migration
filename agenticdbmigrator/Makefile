# AgenticDBMigrator — Unified dev commands
# Requires: Docker Desktop (for make start/stop), Python 3.13 + uv, Node 24 + Angular CLI 22

.PHONY: start stop dev dev-backend dev-frontend test test-backend test-frontend lint lint-backend lint-frontend setup help

# ── Docker mode (production-like) ──────────────────────────────────────────

start: ## Start both services via Docker Compose
	docker-compose up --build -d
	@echo "Backend: http://localhost:8000"
	@echo "Frontend: http://localhost:4200"

stop: ## Stop all services
	docker-compose down

logs: ## Tail logs from both services
	docker-compose logs -f

# ── Dev mode (hot-reload, no Docker) ───────────────────────────────────────

dev: ## Start both services in dev mode (hot-reload)
	@echo "Starting backend and frontend with hot-reload..."
	@start "Backend" cmd /k "cd backend && python -m uvicorn app.main:socket_app --host 0.0.0.0 --port 8000 --reload"
	@start "Frontend" cmd /k "cd frontend && ng serve --port 4200 --open"

dev-backend: ## Start backend only (hot-reload)
	cd backend && python -m uvicorn app.main:socket_app --host 0.0.0.0 --port 8000 --reload

dev-frontend: ## Start frontend only (hot-reload)
	cd frontend && ng serve --port 4200

# ── Setup ──────────────────────────────────────────────────────────────────

setup: setup-backend setup-frontend ## Install all dependencies
	@echo "Setup complete."

setup-backend: ## Install backend dependencies
	cd backend && python -m uv sync

setup-frontend: ## Install frontend dependencies
	cd frontend && npm install

# ── Tests ──────────────────────────────────────────────────────────────────

test: test-backend test-frontend ## Run all tests

test-backend: ## Run backend tests
	cd backend && python -m pytest tests/ -v

test-frontend: ## Run frontend tests
	cd frontend && ng test --watch=false --browsers=ChromeHeadless

# ── Lint ───────────────────────────────────────────────────────────────────

lint: lint-backend lint-frontend ## Lint all code

lint-backend: ## Lint backend (ruff)
	cd backend && python -m ruff check app/ tests/

lint-frontend: ## Lint frontend (eslint)
	cd frontend && ng lint

# ── Database ───────────────────────────────────────────────────────────────

db-migrate: ## Run Alembic migrations
	cd backend && python -m alembic upgrade head

db-rollback: ## Roll back last migration
	cd backend && python -m alembic downgrade -1

# ── Help ───────────────────────────────────────────────────────────────────

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-20s\033[0m %s\n", $$1, $$2}'
