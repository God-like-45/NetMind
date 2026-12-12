# NetMind Development Makefile
# Usage: make <target>
# Run 'make help' to see all available commands.

.PHONY: help setup dev-up dev-down dev-restart dev-logs \
        demo demo-stop seed-topology prune-telemetry \
        	import-cisco eda-cisco train-cisco eval-cisco bench-cisco \
        backend-install backend-test backend-lint backend-typecheck \
        frontend-install frontend-dev frontend-build \
        db-migrate db-rollback db-shell \
        clean docker-clean

# ─── Default target ──────────────────────────────────────────────────────────
.DEFAULT_GOAL := help

# ─── Colors ──────────────────────────────────────────────────────────────────
GREEN  := \033[0;32m
YELLOW := \033[0;33m
RESET  := \033[0m

help: ## Show this help message
	@echo ""
	@echo "NetMind Development Commands"
	@echo "─────────────────────────────────────────────────────────────────"
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| sort \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  $(GREEN)%-25s$(RESET) %s\n", $$1, $$2}'
	@echo ""

# ─── Environment Setup ───────────────────────────────────────────────────────
setup: ## Initial project setup - copy .env.example and install pre-commit
	@if [ ! -f .env ]; then \
		cp .env.example .env; \
		echo "$(YELLOW)Created .env from .env.example. Edit it before running services.$(RESET)"; \
	else \
		echo ".env already exists."; \
	fi
	@cd backend && pip install -e ".[dev]"
	@pre-commit install
	@echo "$(GREEN)Setup complete.$(RESET)"

# ─── Docker Compose ──────────────────────────────────────────────────────────
dev-up: ## Start all Phase 1 services (postgres, redis, kafka, backend)
	docker compose up -d
	@echo "$(GREEN)Services starting. Run 'make dev-logs' to follow logs.$(RESET)"

dev-down: ## Stop and remove all containers (preserves volumes)
	docker compose down

dev-restart: ## Restart all services
	docker compose restart

dev-logs: ## Stream logs from all services
	docker compose logs -f

dev-logs-backend: ## Stream backend logs only
	docker compose logs -f backend

dev-status: ## Show service health status
	docker compose ps

dev-rebuild: ## Rebuild backend image and restart
	docker compose up -d --build backend

# ─── Demo ────────────────────────────────────────────────────────────────────
demo: ## Start the whole stack, seed data, workers and the telemetry generator
	docker compose up -d
	@echo "$(YELLOW)Waiting for the API on http://localhost:8001/health ...$(RESET)"
	@until curl -fsS http://localhost:8001/health >/dev/null 2>&1; do sleep 2; done
	cd backend && python scripts/seed_users.py
	cd backend && python scripts/seed_topology.py
	cd backend && python scripts/seed_knowledge.py
	@mkdir -p .local/logs
	cd backend && nohup env MLFLOW_TRACKING_URI=$${MLFLOW_TRACKING_URI:-http://localhost:5000} \
		python -m netmind.workers.telemetry_worker > ../.local/logs/telemetry_worker.log 2>&1 &
	cd backend && nohup python -m netmind.workers.incident_worker > ../.local/logs/incident_worker.log 2>&1 &
	nohup python data/synthetic/generator.py > .local/logs/generator.log 2>&1 &
	@echo "$(GREEN)UI: http://localhost:3000   API docs: http://localhost:8001/docs$(RESET)"
	@echo "Logs: .local/logs/   Stop workers: make demo-stop"

demo-stop: ## Stop the workers and generator started by 'make demo'
	-pkill -f "netmind.workers.telemetry_worker" || true
	-pkill -f "netmind.workers.incident_worker" || true
	-pkill -f "data/synthetic/generator.py" || true
	@echo "$(GREEN)Workers and generator stopped. Containers are still up.$(RESET)"

seed-topology: ## Seed regions, devices, interfaces and links
	cd backend && python scripts/seed_topology.py

prune-telemetry: ## Delete telemetry samples older than 7 days (RETENTION_DAYS=14 to change)
	cd backend && python scripts/prune_telemetry.py --days $${RETENTION_DAYS:-7}

import-cisco: ## Import Cisco IE telemetry (DATASET=portflap, LIMIT=5000, TO=kafka|db|none)
	cd backend && python scripts/import_cisco_ie.py --dataset $${DATASET:-portflap} --limit $${LIMIT:-5000} --to $${TO:-kafka}

eda-cisco: ## Write docs/cisco_eda.md with tables and plots (LIMIT=1000000 rows per file)
	cd backend && python scripts/eda_cisco_ie.py --limit $${LIMIT:-1000000}

train-cisco: ## Train a detector on the Cisco baseline capture
	cd backend && python scripts/train_cisco_model.py

eval-cisco: ## Test the saved detector on BGP and port-flap labels (LIMIT=2000000 rows per file)
	cd backend && python scripts/evaluate_cisco_ie.py --limit $${LIMIT:-2000000}

bench-cisco: ## Train, validate and test with a 60/20/20 split, then print overall scores
	cd backend && python scripts/benchmark_cisco.py --limit $${LIMIT:-2000000}

bench-scaling: ## Measure API, RAG, parse and scoring numbers on this machine
	cd backend && python scripts/bench_scaling.py --requests $${REQUESTS:-300}

e2e-test: ## Kafka + worker + Postgres: events/sec and fault-to-alert latency (MESSAGES=1000)
	cd backend && python scripts/e2e_load.py --messages $${MESSAGES:-1000}

load-kafka: ## Push a load through Kafka and report events/sec (MESSAGES=500000)
	cd backend && python scripts/load_kafka.py --messages $${MESSAGES:-500000} --producers $${PRODUCERS:-6}

# ─── Backend ─────────────────────────────────────────────────────────────────
backend-install: ## Install backend Python dependencies
	cd backend && pip install -e ".[dev]"

backend-test: ## Run backend unit tests with coverage
	cd backend && pytest tests/unit/ -v --cov=netmind --cov-report=term-missing

backend-test-all: ## Run all backend tests (requires running infrastructure)
	cd backend && pytest -v

backend-lint: ## Run ruff linter on backend
	cd backend && ruff check netmind/ tests/
	cd backend && ruff format --check netmind/ tests/

backend-format: ## Auto-format backend code with ruff
	cd backend && ruff format netmind/ tests/
	cd backend && ruff check --fix netmind/ tests/

backend-typecheck: ## Run mypy type checking on backend
	cd backend && mypy netmind/

backend-dev: ## Run backend locally (requires .env with local settings)
	cd backend && MLFLOW_TRACKING_URI=$${MLFLOW_TRACKING_URI:-http://localhost:5000} \
		uvicorn netmind.main:app --reload --host 0.0.0.0 --port 8001

# ─── Database ────────────────────────────────────────────────────────────────
db-migrate: ## Run pending Alembic migrations
	cd backend && alembic upgrade head

db-rollback: ## Roll back the last Alembic migration
	cd backend && alembic downgrade -1

db-revision: ## Create a new migration (usage: make db-revision MSG="add table")
	cd backend && alembic revision --autogenerate -m "$(MSG)"

db-shell: ## Open a psql shell to the dev database
	docker compose exec postgres psql -U $${POSTGRES_USER:-netmind} -d $${POSTGRES_DB:-netmind}

db-history: ## Show Alembic migration history
	cd backend && alembic history --verbose

# ─── Frontend ────────────────────────────────────────────────────────────────
frontend-install: ## Install frontend Node dependencies
	cd frontend && npm install

frontend-dev: ## Run Next.js dev server
	cd frontend && npm run dev

frontend-build: ## Build Next.js production bundle
	cd frontend && npm run build

frontend-lint: ## Run ESLint on frontend
	cd frontend && npm run lint

# ─── Cleanup ─────────────────────────────────────────────────────────────────
clean: ## Remove Python cache files and test artifacts
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete 2>/dev/null || true
	find . -type f -name "*.pyo" -delete 2>/dev/null || true
	rm -rf backend/.pytest_cache backend/.mypy_cache backend/.ruff_cache
	rm -rf backend/htmlcov backend/coverage.xml
	@echo "$(GREEN)Python cache cleaned.$(RESET)"

docker-clean: ## Remove NetMind containers and volumes (DESTROYS DATA)
	@echo "$(YELLOW)This will destroy all local data. Press Ctrl+C to cancel...$(RESET)"
	@sleep 3
	docker compose down -v
	docker image rm netmind-backend:latest 2>/dev/null || true
	@echo "$(GREEN)Docker resources cleaned.$(RESET)"

# ─── Secrets ─────────────────────────────────────────────────────────────────
generate-secret: ## Generate a random 32-byte hex secret for JWT_SECRET_KEY
	@python3 -c "import secrets; print(secrets.token_hex(32))"
