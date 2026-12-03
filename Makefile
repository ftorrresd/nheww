# nheww — everyday commands. `make help` lists them.

# Local files written by containers (the database in data/, charts in out/) belong to you,
# not to root.
export NHEWW_UID := $(shell id -u)
export NHEWW_GID := $(shell id -g)

PROD := docker compose --env-file .env.prod -f compose.prod.yaml
REMOTE = DOCKER_HOST=ssh://$(SERVER) $(PROD)
# A SQL prompt on a database file, with Python's own sqlite3 shell (the image has no other).
SQL = run --rm --no-deps --entrypoint python bot -m sqlite3

.DEFAULT_GOAL := help
.PHONY: help up down wipe logs console test test-docker lint fmt sql \
        deploy prod-status prod-logs prod-stop prod-sql backup backup-pull need-server

help: ## Show this list
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  %-14s %s\n", $$1, $$2}'

# ---- local ----------------------------------------------------------------------------------

up: ## Start the bot (your dev Telegram bot, from .env); its database is data/nheww.db
	@mkdir -p data out
	docker compose up -d --build --remove-orphans
	@echo "Running. 'make logs' to watch, 'make down' to stop."

down: ## Stop the bot (the database is kept)
	docker compose down --remove-orphans

wipe: ## Stop the bot and delete the local databases (backups in data/backups are kept)
	docker compose down --remove-orphans
	rm -f data/nheww.db data/nheww.db-wal data/nheww.db-shm
	rm -f data/console.db data/console.db-wal data/console.db-shm

logs: ## Follow the local bot's logs
	docker compose logs -f bot

# The terminal chat has its own database: the people you pretend to be there are registered
# as users, and must not become users (or queue messages) of the local Telegram bot.
console: ## Chat with nheww in the terminal, no Telegram needed (uses the DeepSeek key in .env)
	@mkdir -p data out
	docker compose run --rm --build -e NHEWW_DATABASE=/data/console.db -e NHEWW_BACKUP=false bot console

test: ## Run the tests on this machine (needs uv; each test makes its own database)
	uv run pytest -q

test-docker: ## Run lint + tests entirely inside Docker
	docker compose --profile test run --rm --build tests

lint: ## Check code style and common mistakes
	uv run ruff check src tests
	uv run ruff format --check src

fmt: ## Format the code
	uv run ruff format src
	uv run ruff check --fix src tests

sql: ## Open a SQL prompt on the local database
	docker compose $(SQL) /data/nheww.db

# ---- production (SERVER=user@host) ----------------------------------------------------------

need-server:
	@test -n "$(SERVER)" || { echo "Usage: make $(MAKECMDGOALS) SERVER=user@your-server"; exit 1; }
	@test -f .env.prod || { echo "Create .env.prod first (see .env.example)"; exit 1; }

deploy: need-server ## Build on the server and (re)start the bot
	$(REMOTE) up -d --build --remove-orphans
	$(REMOTE) ps

prod-status: need-server ## Show what is running on the server
	$(REMOTE) ps

prod-logs: need-server ## Follow the production bot's logs
	$(REMOTE) logs -f --tail 100 bot

prod-stop: need-server ## Stop the production bot (its database volume is kept)
	$(REMOTE) down

prod-sql: need-server ## Open a SQL prompt on the production database
	$(REMOTE) exec bot python -m sqlite3 /data/nheww.db

backup: need-server ## Copy the production database into its backup folder right now
	$(REMOTE) exec bot nheww backup

backup-pull: need-server ## Copy the server's backups into ./backups on this machine
	mkdir -p backups
	$(REMOTE) cp bot:/data/backups/. backups/
	@ls -lh backups | tail -5
