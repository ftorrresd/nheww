# nheww — everyday commands. `make help` lists them.

PROD := docker compose --env-file .env.prod -f compose.prod.yaml

.DEFAULT_GOAL := help
.PHONY: help dev dev-clear dev-sql web icons types browser prod-login test test-docker flood examples lint fmt \
        deploy prod-status prod-logs prod-stop prod-sql backup backup-pull need-server

help: ## Show this list
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  %-14s %s\n", $$1, $$2}'

# ---- local ----------------------------------------------------------------------------------

dev: web ## Run nheww on this computer, in dev mode: http://localhost:8000 (it says how to log in)
	uv run nheww dev

dev-clear: ## Delete the database of dev mode (it says what goes, and asks)
	uv run nheww dev --clear

dev-sql: ## Open a SQL prompt on the database of dev mode
	@test -f data/dev/nheww-dev.db || { echo "There is no dev database yet: make dev creates it."; exit 1; }
	uv run python -m sqlite3 data/dev/nheww-dev.db

web: web/node_modules/.package-lock.json ## Build the web app into the files nheww serves
	cd web && npm run -s build

web/node_modules/.package-lock.json: web/package-lock.json
	cd web && npm ci --no-audit --no-fund

icons: ## Draw the app's icons again from assets/logo (needs rsvg-convert)
	cd web/icons && for size in 192 512; do \
	  rsvg-convert -w $$size ../../assets/logo/nheww-mark.svg -o icon-$$size.png && \
	  rsvg-convert -w $$size ../../assets/logo/nheww-avatar.svg -o maskable-$$size.png || exit 1; done
	rsvg-convert -w 180 assets/logo/nheww-avatar.svg -o web/icons/iphone-180.png

types: ## Write the web app's types again from src/nheww/web/wire.py
	uv run python scripts/api_types.py

browser: ## Download the browser of the browser tests (once)
	uv run playwright install --only-shell chromium

test: web browser ## Run every test on this machine, over HTTP and in a browser (needs uv and Node)
	uv run pytest -q

test-docker: ## Run lint + tests entirely inside Docker
	docker compose run --rm --build tests

flood: ## Flood the production setup on this computer, and time the casa's messages (podman or Docker)
	python3 scripts/flood/flood.py $(ARGS)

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

# ---- production ------------------------------------------------------------------------------
# The server is SERVER in .env.prod, or on the command line: make deploy SERVER=user@host

ON_SERVER := deploy prod-status prod-logs prod-stop prod-login prod-sql backup backup-pull

# Only that one line is read: the other values are secrets, and may hold what make would expand.
SERVER ?= $(shell sed -n 's/^SERVER=//p' .env.prod 2>/dev/null | tail -n 1 | tr -d "\"' \t\r")

$(ON_SERVER): need-server
$(ON_SERVER): export DOCKER_HOST = ssh://$(SERVER)
$(ON_SERVER): export PATH := $(CURDIR)/scripts/one-ssh:$(PATH)

need-server:
	@test -f .env.prod || { echo "Create .env.prod first (see .env.example)"; exit 1; }
	@test -n "$(SERVER)" || { echo "Which server? Put this line in .env.prod: SERVER=user@your-server"; exit 1; }
	@"$(CURDIR)/scripts/one-ssh/ssh" -n -T "ssh://$(SERVER)" true

deploy: ## Build on the server, start the new version and wait until it works
	$(PROD) build --pull
	$(PROD) up -d --remove-orphans --wait --wait-timeout 180
	docker image prune -f --filter label=nheww
	$(PROD) ps

prod-status: ## Show what is running on the server
	$(PROD) ps

prod-logs: ## Follow the production logs, nheww's and the proxy's
	$(PROD) logs -f --tail 100

prod-stop: ## Stop everything in production (the database and the certificates are kept)
	$(PROD) down

prod-login: ## Create a login on the server or reset its password: NAME=Ana
	@test -n "$(NAME)" || { echo "Usage: make prod-login NAME=Ana"; exit 1; }
	$(PROD) exec nheww nheww login "$(NAME)"

prod-sql: ## Open a SQL prompt on the production database
	$(PROD) exec nheww python -m sqlite3 /data/nheww.db

backup: ## Copy the production database into its backup folder right now
	$(PROD) exec nheww nheww backup

backup-pull: ## Copy the server's backups into ./backups on this computer
	mkdir -p backups
	$(PROD) cp nheww:/data/backups/. backups/
	@ls -lh backups | tail -5
