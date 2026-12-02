# nheww — everyday commands. `make help` lists them.

# Local files written by containers (charts in out/) belong to you, not to root.
export NHEWW_UID := $(shell id -u)
export NHEWW_GID := $(shell id -g)

PROD := docker compose --env-file .env.prod -f compose.prod.yaml
REMOTE = DOCKER_HOST=ssh://$(SERVER) $(PROD)

.DEFAULT_GOAL := help
.PHONY: help up down wipe logs console test test-docker lint fmt psql \
        deploy prod-status prod-logs prod-stop backup backup-pull need-server

help: ## Show this list
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  %-14s %s\n", $$1, $$2}'

# ---- local ----------------------------------------------------------------------------------

up: ## Start local Postgres + the bot (your dev Telegram bot, from .env)
	docker compose up -d --build
	@echo "Running. 'make logs' to watch, 'make down' to stop."

down: ## Stop the local stack (data is kept)
	docker compose down

wipe: ## Stop the local stack and delete its database
	docker compose down -v

logs: ## Follow the local bot's logs
	docker compose logs -f bot

console: ## Chat with nheww in the terminal, no Telegram needed (uses the DeepSeek key in .env)
	docker compose up -d db
	docker compose run --rm --build bot console

test: ## Run the tests on this machine (needs uv; starts the local Postgres)
	docker compose up -d --wait db
	uv run pytest -q

test-docker: ## Run lint + tests entirely inside Docker
	docker compose --profile test run --rm --build tests

lint: ## Check code style and common mistakes
	uv run ruff check src tests
	uv run ruff format --check src

fmt: ## Format the code
	uv run ruff format src
	uv run ruff check --fix src tests

psql: ## Open a SQL prompt on the local database
	docker compose exec db psql -U nheww nheww

# ---- production (SERVER=user@host) ----------------------------------------------------------

need-server:
	@test -n "$(SERVER)" || { echo "Usage: make $(MAKECMDGOALS) SERVER=user@your-server"; exit 1; }
	@test -f .env.prod || { echo "Create .env.prod first (see .env.example)"; exit 1; }

deploy: need-server ## Build on the server and (re)start the bot and the backup job
	$(REMOTE) up -d --build --remove-orphans
	$(REMOTE) ps

prod-status: need-server ## Show what is running on the server
	$(REMOTE) ps

prod-logs: need-server ## Follow the production bot's logs
	$(REMOTE) logs -f --tail 100 bot

prod-stop: need-server ## Stop the production bot and backup job
	$(REMOTE) down

backup: need-server ## Take a database backup on the server right now
	$(REMOTE) exec backup backup.sh once

backup-pull: need-server ## Copy the server's backups into ./backups on this machine
	mkdir -p backups
	$(REMOTE) cp backup:/backups/. backups/
	@ls -lh backups | tail -5
