COMPOSE_DEMO = docker compose -f docker-compose.demo.yml

.PHONY: demo demo-claude demo-down demo-logs e2e evals test lint

demo: ## The whole app with the stand-in Claude on http://localhost:3000
	ANTHROPIC_BASE_URL=http://fake-claude:8090 ANTHROPIC_API_KEY=fake-key \
		$(COMPOSE_DEMO) up --build --wait
	@echo "Open http://localhost:3000"

demo-claude: ## The same with real Claude (ANTHROPIC_API_KEY from the environment or .env)
	@if [ -z "$$ANTHROPIC_API_KEY" ] && ! grep -qs '^ANTHROPIC_API_KEY=..*' .env; then \
		echo "Put ANTHROPIC_API_KEY into .env (see .env.example)"; exit 1; fi
	ANTHROPIC_BASE_URL=https://api.anthropic.com $(COMPOSE_DEMO) up --build --wait
	@echo "Open http://localhost:3000"

demo-down: ## Stop the demo and delete its data
	$(COMPOSE_DEMO) down -v

demo-logs: ## Follow the API and worker logs
	$(COMPOSE_DEMO) logs -f api worker

e2e: ## Browser test through the running demo (make demo first)
	cd backend && uv run pytest e2e -q -p no:cacheprovider

evals: ## LLM evals against real Claude (key in .env); pass options with ARGS=...
	@test -f .env || { echo "Put ANTHROPIC_API_KEY into .env (see .env.example)"; exit 1; }
	cd backend && uv run --env-file ../.env python -m evals.run $(ARGS)

test: ## Backend and frontend tests (needs `docker compose up -d db`)
	cd backend && uv run pytest tests/ -q
	cd frontend && npm test

lint: ## Linters and type checks
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy . && uv run pyright
	cd frontend && npm run typecheck
