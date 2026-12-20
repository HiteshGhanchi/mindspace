PY ?= .venv/bin/python

.PHONY: aws-m5 aws-m3 aws-up destroy api web web-install install ui tokens guards strategy fixtures-strategy strategy-show profile-show fixtures-insight insight-show cards-show ai-show analyze analyze-show photos photos-demo ingest ingest-demo seed-show up down reset wait migrate tables seed demo test

PSQL = docker compose exec -T -e PGOPTIONS="-c client_min_messages=warning" postgres psql -U mindmap -d mindmap -v ON_ERROR_STOP=1

install:       ## create .venv and install the package with dev tools
	python3 -m venv .venv
	.venv/bin/pip install -q -e ".[dev]"

up:            ## start Postgres, Redis, MinIO, ElasticMQ and apply the schema
	docker compose up -d
	$(MAKE) wait
	$(MAKE) migrate

down:
	docker compose down

reset:         ## wipe all data volumes and start clean
	docker compose down -v
	$(MAKE) up

wait:
	@until docker compose exec -T postgres pg_isready -U mindmap -d mindmap >/dev/null 2>&1; do sleep 1; done
	@echo "postgres ready"

migrate:       ## apply db/migrations/*.sql in order (all idempotent)
	@for f in db/migrations/*.sql; do echo "applying $$f"; $(PSQL) -q -f - < $$f; done

tables:        ## list tables
	@$(PSQL) -c '\dt'

seed:          ## generate seed data (deterministic) and load reference rows into Postgres
	$(PY) -m seed.generate
	$(PY) -m seed.photos
	$(PY) -m seed.rulings
	$(PY) -m seed.load

ingest-demo:   ## narrated M3 demo: chunks, offline gap, duplicate chunk
	@$(PY) -m mindmap.ingestion.run demo

ingest:        ## ingest every seeded attempt (personas + 200-student class)
	@$(PY) -m mindmap.ingestion.run all

photos-demo:   ## narrated M4 demo: photo links, intake checks, rough_work_ref rows
	@$(PY) -m mindmap.ingestion.run photos-demo

photos:        ## upload + intake every photo in photos/manifest.json
	@$(PY) -m mindmap.ingestion.run photos

analyze:       ## run S1-S3 (orchestrator) for all taken tests, or TEST=GT1
	@$(PY) -m mindmap.orchestrator.run $(TEST)

analyze-show:  ## M5 example: att_8812 Q14 fact, class median, triage labels
	@$(PY) -m mindmap.analysis.show

ai-show:       ## M6: the Q14 ruling prompt, ruling, token count, cache proof
	@$(PY) -m mindmap.ai.show

cards-show:    ## M7: S5 timing + the att_8812 Q14 card (8.5 min saveable) + guardrails
	@$(PY) -m mindmap.analysis.show_cards

fixtures-insight: ## write recorded insight fixtures from the Layer 2 summaries (after make analyze)
	$(PY) -m seed.insights

insight-show:  ## M8: section table, time sinks, insight prompt + JSON, verification checks
	@$(PY) -m mindmap.memory.show

profile-show:  ## M9: persona profiles across GT1->GT3, statuses, actions followed, fixed size
	@$(PY) -m mindmap.memory.show_profile

strategy:      ## M10: pre-exam strategy for GT4 (fixtures first: make fixtures-strategy)
	@$(PY) -m mindmap.strategy.run GT4

fixtures-strategy: ## write recorded strategy fixtures (after the profile exists)
	$(PY) -m seed.strategies GT4

strategy-show: ## M10: candidates, full prompt + tokens, chosen plan, validation, plan-vs-actual dry run
	@$(PY) -m mindmap.strategy.show

tokens:        ## M11: token ledger, budget, cost per 5k-student test, naive-vs-Mindmap chart (docs/token_chart.png)
	@$(PY) -m scripts.token_chart

guards:        ## the five non-negotiable pytest guards
	$(PY) -m pytest -q tests/test_guards.py

ui:            ## read-only UI on http://127.0.0.1:8000
	$(PY) -m uvicorn mindmap.api.app:app --port 8000

api:           ## exam API + read-only UI on :8000 (also pumps uploaded chunks into Postgres)
	$(PY) -m uvicorn mindmap.api.app:app --port 8000

web-deploy:    ## build the web app for the deployed API and publish to Cloudflare Pages (needs: npx -y wrangler@3 login)
	infra/cloudflare/deploy.sh

web-install:   ## npm install for the exam web app
	cd web && npm install

web:           ## exam web app on http://127.0.0.1:5173
	cd web && npm run dev

aws-up:        ## create the M1 AWS resources (S3, SQS, SSM, budget) in the mindmap profile
	infra/aws/up.sh

aws-m3:        ## deploy the Lambdas, SQS triggers, S3 notifications and API Gateway (after M1)
	infra/aws/m3.sh

aws-m5:        ## create the Step Functions pipeline (after aws-m3); add SEED=1 to also analyse the seeded tests
	infra/aws/m5.sh $(if $(SEED),--seed,)

destroy:       ## delete every AWS resource this project created (DRY=1 to list only)
	infra/aws/destroy.sh $(if $(DRY),--dry-run,)

seed-show:     ## print sample questions and one persona's raw events
	@$(PY) -m seed.show

demo:          ## narrated end-to-end run (resumable), then serves the UI (add NOUI=1 to skip)
	$(PY) -m scripts.demo $(if $(NOUI),--no-ui,)

test:
	$(PY) -m pytest -q
