PY ?= .venv/bin/python

.PHONY: ingest ingest-demo seed-show up down reset wait migrate tables seed demo test

PSQL = docker compose exec -T -e PGOPTIONS="-c client_min_messages=warning" postgres psql -U mindmap -d mindmap -v ON_ERROR_STOP=1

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
	$(PY) -m seed.load

ingest-demo:   ## narrated M3 demo: chunks, offline gap, duplicate chunk
	@$(PY) -m mindmap.ingestion.run demo

ingest:        ## ingest every seeded attempt (personas + 200-student class)
	@$(PY) -m mindmap.ingestion.run all

seed-show:     ## print sample questions and one persona's raw events
	@$(PY) -m seed.show

demo:
	@echo "not implemented yet (M12)"

test:
	$(PY) -m pytest -q
