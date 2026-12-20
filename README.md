# Student Mindmap

Prototype for a take-home assignment: multi-modal ingestion (telemetry + rough-work photos),
accumulating per-student memory, and token-efficient prompting.

Work in progress, built milestone by milestone. The full reviewer-facing README arrives in M13.

## Quick start

```bash
cp .env.example .env
make up      # Postgres, Redis, MinIO, ElasticMQ + schema
make tables  # list created tables
```
