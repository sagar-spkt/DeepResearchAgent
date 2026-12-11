# Local development

Locally the app runs as three host processes (API, worker, web) against SQLite
or a Docker PostgreSQL, calling the real Bedrock model with your AWS profile.
Nothing falls back to fake output silently: `MODEL_PROVIDER=fake` must be set
explicitly and is meant for offline tests.

## 1. Install

Python 3.12, uv 0.12.5 and Node.js 22.

```sh
uv sync --locked --extra bedrock --extra local-postgres --extra embeddings --group dev --group build
scripts/download_embedding_model.sh       # BGE model at a pinned revision, SHA-256 verified
cp .env.example .env                      # git-ignored; edit AWS_PROFILE / TAVILY_API_KEY
cp web/.env.example web/.env.local
npm --prefix web ci
```

`.env.example` selects Amazon Nova Lite through Bedrock (`us-east-1`), SQLite,
local file storage and CPU embeddings. Settings are read from the process
environment, so load `.env` in every backend terminal: `set -a; source .env; set +a`.

## 2. Database

SQLite needs nothing more. For PostgreSQL with pgvector (closer to AWS):

```sh
cp .env.platform.example .env.platform    # git-ignored local secrets
python3 scripts/setup_local_langfuse.py   # fills in generated passwords
docker compose --env-file .env.platform up -d postgres
set -a; source .env; source .env.platform; set +a
export DATABASE_URL="postgresql+psycopg://research:${LOCAL_DB_PASSWORD}@127.0.0.1:5432/research"
```

Then, with the same environment loaded, create the schema:

```sh
PYTHONPATH=backend .venv/bin/python -m research_app.manage migrate
```

## 3. Run

In three terminals, each with the environment loaded:

```sh
PYTHONPATH=backend .venv/bin/python -m uvicorn research_app.main:app --host 127.0.0.1 --port 8000
PYTHONPATH=backend .venv/bin/python -m research_app.worker
npm --prefix web run dev
```

Open <http://localhost:3000>. The Next.js server adds `X-Dev-User:
demo@example.test` to API calls; that email is the automatically approved owner
(`BOOTSTRAP_OWNER_EMAIL`). Other emails start as pending users. This local
identity mode is refused by both the API and the web server outside
`ENVIRONMENT=local`; never expose it to an untrusted network.

## Optional: local Langfuse

`compose.yaml` has an `observability` profile with Langfuse and its
dependencies (ClickHouse, Valkey, SeaweedFS as S3). It needs several GiB of
Docker memory.

```sh
python3 scripts/setup_local_langfuse.py --enable-app-tracing   # also writes keys into .env
docker compose --env-file .env.platform --profile observability up -d \
  valkey clickhouse seaweedfs seaweedfs-init langfuse langfuse-worker
```

Open <http://localhost:3001> and sign in as `demo@example.test` with
`LANGFUSE_INIT_USER_PASSWORD` from `.env.platform`. Restart the API and worker
so they pick up the Langfuse keys.

## Optional: everything in Docker

`docker compose --env-file .env.platform up --build` also builds and runs the
migration, API, worker and web containers. The containers do not get your host
AWS profile, so Bedrock calls fail unless you provide container credentials;
the host processes above are the normal workflow.

To build the production backend image (x86_64, embedding model baked in):

```sh
docker build --platform linux/amd64 --target embeddings \
  --build-arg EMBEDDING_REVISION=5c38ec7c405ec4b44b94cc5a9bb96e735b38267a \
  -t deepresearch/backend:local -f Dockerfile.backend .
```

## Checks

See [Testing in the README](../README.md#testing). All checks use fake model and
embedding providers and need no credentials. The offline evaluation exercises
the harness, not research quality; live evaluations are described in
[evaluations.md](evaluations.md).
