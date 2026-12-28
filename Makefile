# nheww — everyday commands. `make help` lists them.

# Local files written by containers (the database in data/) belong to you, not to root.
export NHEWW_UID := $(shell id -u)
export NHEWW_GID := $(shell id -g)

PROD := docker compose --env-file .env.prod -f compose.prod.yaml
REMOTE = DOCKER_HOST=ssh://$(SERVER) $(PROD)
# A SQL prompt on a database file, with Python's own sqlite3 shell (the image has no other).
SQL = run --rm --no-deps --entrypoint python nheww -m sqlite3

.DEFAULT_GOAL := help
.PHONY: help run login web types browser prod-login up down wipe logs test test-docker examples lint fmt sql \
        deploy prod-status prod-logs prod-stop prod-sql backup backup-pull need-server

help: ## Show this list
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  %-14s %s\n", $$1, $$2}'

# ---- local ----------------------------------------------------------------------------------

run: web ## Run the app on this machine, without Docker: http://localhost:8000
	uv run nheww run

login: ## Create a login or reset its password: make login NAME=Ana (nheww may be running)
	@test -n "$(NAME)" || { echo "Usage: make login NAME=Ana"; exit 1; }
	uv run nheww login "$(NAME)"

web: web/node_modules/.package-lock.json ## Build the web app into the files nheww serves
	cd web && npm run -s build

web/node_modules/.package-lock.json: web/package-lock.json
	cd web && npm ci --no-audit --no-fund

types: ## Write the web app's types again from src/nheww/web/wire.py
	uv run python scripts/api_types.py

browser: ## Download the browser of the browser tests (once)
	uv run playwright install --only-shell chromium

up: ## Start nheww (with .env); its database is data/nheww.db
	@mkdir -p data
	docker compose up -d --build --remove-orphans
	@echo "Running at http://localhost:8000. 'make logs' to watch, 'make down' to stop."

down: ## Stop nheww (the database is kept)
	docker compose down --remove-orphans

wipe: ## Stop nheww and delete the local database (backups in data/backups are kept)
	docker compose down --remove-orphans
	rm -f data/nheww.db data/nheww.db-wal data/nheww.db-shm

logs: ## Follow the local logs
	docker compose logs -f nheww

test: web browser ## Run every test on this machine, over HTTP and in a browser (needs uv and Node)
	uv run pytest -q

test-docker: ## Run lint + tests entirely inside Docker
	docker compose --profile test run --rm --build tests

examples: ## Try the examples on the real model (spends DeepSeek credits; needs .env)
	uv run python -m tests.examples $(ARGS)

lint: web/node_modules/.package-lock.json ## Check code style and common mistakes
	uv run ruff check src tests scripts
	uv run ruff format --check src
	uv run python scripts/api_types.py --check
	cd web && npm run -s check

fmt: ## Format the code
	uv run ruff format src
	uv run ruff check --fix src tests

sql: ## Open a SQL prompt on the local database
	docker compose $(SQL) /data/nheww.db

# ---- production (SERVER=user@host) ----------------------------------------------------------

need-server:
	@test -n "$(SERVER)" || { echo "Usage: make $(MAKECMDGOALS) SERVER=user@your-server"; exit 1; }
	@test -f .env.prod || { echo "Create .env.prod first (see .env.example)"; exit 1; }

deploy: need-server ## Build on the server, start the new version and wait until it works
	$(REMOTE) build --pull
	$(REMOTE) up -d --remove-orphans --wait --wait-timeout 180
	DOCKER_HOST=ssh://$(SERVER) docker image prune -f --filter label=nheww
	$(REMOTE) ps

prod-status: need-server ## Show what is running on the server
	$(REMOTE) ps

prod-logs: need-server ## Follow the production logs
	$(REMOTE) logs -f --tail 100 nheww

prod-stop: need-server ## Stop nheww in production (its database volume is kept)
	$(REMOTE) down

prod-login: need-server ## Create a login on the server or reset its password: NAME=Ana
	@test -n "$(NAME)" || { echo "Usage: make prod-login NAME=Ana SERVER=user@your-server"; exit 1; }
	$(REMOTE) exec nheww nheww login "$(NAME)"

prod-sql: need-server ## Open a SQL prompt on the production database
	$(REMOTE) exec nheww python -m sqlite3 /data/nheww.db

backup: need-server ## Copy the production database into its backup folder right now
	$(REMOTE) exec nheww nheww backup

backup-pull: need-server ## Copy the server's backups into ./backups on this machine
	mkdir -p backups
	$(REMOTE) cp nheww:/data/backups/. backups/
	@ls -lh backups | tail -5
