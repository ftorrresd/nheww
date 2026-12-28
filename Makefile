# nheww — everyday commands. `make help` lists them.

PROD := docker compose --env-file .env.prod -f compose.prod.yaml
REMOTE = DOCKER_HOST=ssh://$(SERVER) $(PROD)

.DEFAULT_GOAL := help
.PHONY: help dev dev-clear dev-sql web icons types browser prod-login test test-docker examples lint fmt \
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

# ---- production (SERVER=user@host) ----------------------------------------------------------

need-server:
	@test -n "$(SERVER)" || { echo "Usage: make $(MAKECMDGOALS) SERVER=user@your-server"; exit 1; }
	@test -f .env.prod || { echo "Create .env.prod first (see .env.example)"; exit 1; }

deploy: need-server ## Build on the server and (re)start nheww
	$(REMOTE) up -d --build --remove-orphans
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
