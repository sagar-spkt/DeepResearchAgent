# Deep Research Agent

[![CI](https://github.com/sagar-spkt/DeepResearchAgent/actions/workflows/ci.yml/badge.svg)](https://github.com/sagar-spkt/DeepResearchAgent/actions/workflows/ci.yml)
[![License](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)

A self-hosted, multi-user research assistant. Ask a question and an agent
searches the web and your own documents, reads the sources, and writes a report
with citations. Conversations, uploaded documents and saved memory are private
to each user and persist between sessions.

The agent is built on the open-source [Deep Agents SDK](https://github.com/langchain-ai/deepagents)
(LangChain/LangGraph) and runs on Amazon Bedrock. Staging and production run on
AWS and are created and destroyed entirely from GitHub Actions.

## Features

- **Web and document research.** Tavily web search, page reading and retrieval
  over your uploaded files; the agent can delegate subtopics to sub-agents.
  Reports are Markdown with numbered citations.
- **Private document library.** Upload PDF, DOCX, TXT or Markdown and attach
  files to a conversation. Hybrid retrieval: BGE embeddings in pgvector plus
  PostgreSQL full-text search.
- **Durable runs.** Research runs in a background worker, streams progress to
  the browser, survives page reloads, can be cancelled, and resumes from a
  checkpoint if the worker restarts.
- **Explicit memory.** Users can save facts the agent should remember across
  conversations. Nothing is saved without the user asking.
- **Accounts and approval.** Sign-up with Amazon Cognito. New accounts stay
  pending until an admin approves them. All checks happen on the server.
- **Tracing and cost.** Every model and tool call is recorded in self-hosted
  [Langfuse](https://langfuse.com) with inputs, outputs, tokens and cost.

## Architecture

```mermaid
flowchart LR
    browser([Browser]) -->|HTTPS| alb[ALB]
    alb --> web[web<br/>Next.js]
    web <-->|PKCE sign-in| cognito[Cognito]
    web -->|/api/* proxy| api[api<br/>FastAPI]
    api --> db[(PostgreSQL<br/>+ pgvector)]
    api --> s3[(S3)]
    api -->|wake-up| sqs[[SQS]]
    sqs --> worker[worker<br/>Deep Agents]
    worker --> db
    worker --> s3
    worker --> bedrock[Bedrock<br/>Nova Pro]
    worker --> tavily[Tavily]
    worker --> langfuse[Langfuse]
```

Three processes share one database:

| Process | Code | Responsibility |
| --- | --- | --- |
| **web** | `web/` | Next.js UI. Handles Cognito sign-in and keeps the access token in an encrypted HttpOnly cookie. Proxies `/api/*` to the API, so the browser never holds a token. |
| **api** | `backend/research_app/api.py` | FastAPI. Verifies the token, enforces ownership and approval, stores uploads, queues runs and streams run events (SSE). |
| **worker** | `backend/research_app/worker.py` | Claims queued runs, runs the agent (`research.py`) with a 15-minute limit, and indexes uploaded documents (`documents.py`). |

### How a research run works

1. The user asks a question. `POST /api/conversations/{id}/runs` checks the user
   is approved and the queue is not full, stores a **queued** `Run` row, and
   sends an SQS message as a wake-up hint.
2. The worker **claims** the oldest queued run with a 60-second lease, which a
   heartbeat thread keeps renewing (`worker.py`).
3. `execute_research` (`research.py`) builds a Deep Agent with three tools:
   `retrieve_documents`, `web_search` and `read_webpage`. It also gets the user's
   saved memories and a system prompt that requires citations and treats
   source text as untrusted. Attached documents are searched once up front so
   the first answer can use them.
4. The agent plans, calls tools and can delegate subtopics to sub-agents (at most two at a time). Before
   **every** model or tool call, `RunGuard` re-checks that the run was not
   cancelled, the user is still approved, the lease is still ours and time
   remains. Tools write progress **events** to the database.
5. The browser streams those events with Server-Sent Events
   (`GET /api/runs/{id}/events`) and can reconnect without losing any.
6. Agent state is checkpointed to PostgreSQL after each step. If the worker
   dies, the lease expires, the run is re-queued, and the next attempt resumes
   from the checkpoint.
7. The final report is stored as the assistant message, and the whole run is
   traced in Langfuse.

Documents follow a similar path: upload → S3 → the worker parses, chunks
(1,600 characters, 200 overlap), embeds and stores chunks with a page/section
locator used in citations.

### Security model

- Authorization is enforced in the API for every resource: conversations, runs,
  events, documents, retrieval results and memory. Lookups go through `owned()`,
  so another user's ID returns 404. Client-supplied owner IDs are never trusted.
- Roles and approval live in the database, not in token claims, so revoking
  access takes effect on the next request.
- Web pages and documents are passed to the model as untrusted evidence, never as
  instructions; `read_webpage` only opens URLs returned by `web_search`.
- No credentials in the repository. AWS access uses GitHub OIDC (only the Deploy and
  Destroy jobs) and EKS Pod Identity (pods); generated secrets live only in Terraform state and
  Kubernetes Secrets. Langfuse has no public endpoint.

Please report vulnerabilities privately through
[GitHub security advisories](https://github.com/sagar-spkt/DeepResearchAgent/security/advisories/new).

## Tech stack

| Layer | Technology |
| --- | --- |
| Agent | Deep Agents SDK 0.7, LangGraph PostgreSQL checkpoints |
| Model | Amazon Bedrock: Nova Pro in AWS, Nova Lite locally |
| Backend | Python 3.12, FastAPI, SQLAlchemy, uv |
| Frontend | Next.js 16, React 19, assistant-ui |
| Data | PostgreSQL 16 + pgvector, S3, SQS |
| Embeddings | BAAI/bge-small-en-v1.5 on CPU |
| Platform | EKS, Helm, Terraform, AWS Load Balancer Controller, Route 53, ACM |
| Observability | Langfuse v3, self-hosted |
| CI/CD | GitHub Actions with OIDC, Trivy image scans and SBOMs |

## Getting started

### Prerequisites

- Python 3.12 and [uv](https://docs.astral.sh/uv/) 0.12.5
- Node.js 22+
- An AWS profile with access to Bedrock Nova Lite in `us-east-1`
- Optional: a [Tavily](https://tavily.com) API key for web search, Docker for
  PostgreSQL or local Langfuse

### Run locally

```sh
# Backend dependencies and the embedding model
uv sync --locked --extra bedrock --extra local-postgres --extra embeddings --group dev --group build
scripts/download_embedding_model.sh

# Local configuration (both files are git-ignored)
cp .env.example .env
cp web/.env.example web/.env.local

# Database (SQLite by default)
set -a; source .env; set +a
PYTHONPATH=backend .venv/bin/python -m research_app.manage migrate

# API and worker, in separate terminals (after `set -a; source .env; set +a`)
PYTHONPATH=backend .venv/bin/python -m uvicorn research_app.main:app --port 8000
PYTHONPATH=backend .venv/bin/python -m research_app.worker

# Web UI
npm --prefix web ci
npm --prefix web run dev
```

Open <http://localhost:3000>. Locally you are signed in as the owner
`demo@example.test`; Cognito is used only in AWS. For PostgreSQL, Docker Compose
and local Langfuse see [docs/local-development.md](docs/local-development.md).

> [!NOTE]
> Local runs call Bedrock and Tavily, which are billed per use.
> `MODEL_PROVIDER=fake` is for offline tests only; it returns synthetic reports.

## Testing

```sh
python3 scripts/check_repository.py         # workflow policy, links, secrets (needs PyYAML)
python3 -m unittest discover -s tests       # deployment-script tests

.venv/bin/ruff check backend scripts tests
.venv/bin/mypy backend/research_app --no-incremental
.venv/bin/python -m pytest backend/tests -q # API, worker, agent, retrieval, auth

node --test web/tests/*.test.mjs            # session crypto, CSRF, SSE parsing
npm --prefix web run build

.venv/bin/python scripts/run_evals.py --output local-data/evals/offline.json  # 20 cases, fake model
```

None of these need cloud credentials or paid APIs. CI (`.github/workflows/ci.yml`)
runs them on every pull request, plus Terraform validation, Helm linting, and
container image scans with SBOMs. Live evaluations against Bedrock run as
Langfuse experiments: see [docs/evaluations.md](docs/evaluations.md) and the
[results](docs/evaluation-results.md).

## Deployment

Each AWS environment is disposable: Terraform plus two Helm charts, deleted with
all its data on destroy.

| Workflow | What it does |
| --- | --- |
| **Deploy** (`staging`) | Terraform apply, build and push images to ECR, Helm installs, DNS record, smoke tests. |
| **Deploy** (`staging-then-production`) | The same, then production, only if staging passed in the same run. |
| **Destroy** | Uninstall the releases (removes the ALB and volumes), then `terraform destroy`, including the environment's DNS zone. You must type the environment name to confirm. |

| Environment | URL (while deployed) |
| --- | --- |
| Staging | `https://research-staging.spktsagar.com` |
| Production | `https://research.spktsagar.com` |

A running environment costs about $0.35/hour (EKS control plane, one
`m6i.xlarge` node, `db.t4g.small` RDS, an ALB) plus Bedrock usage. One-time
setup, DNS, debugging and the Langfuse console are covered in
[infra/README.md](infra/README.md).

## Limits

| Limit | Value |
| --- | --- |
| Prompt size | 6,000 bytes |
| File size | 20 MiB |
| Documents per user | 50 (200 MiB total) |
| Run time | 15 minutes, 10 search/page requests |
| File types | PDF (text-based, not scanned), DOCX, UTF-8 TXT, Markdown |

## Project layout

```
backend/research_app/   FastAPI API, worker, agent, retrieval, auth (each module has a docstring)
backend/tests/          pytest suite (fake model and embeddings, SQLite)
web/                    Next.js frontend: app/ pages and routes, lib/ auth/SSE helpers
helm/                   Kubernetes charts: research (app) and observability (Langfuse)
infra/aws/              Terraform for one environment
infra/ci/               One-time bootstrap: GitHub OIDC roles, Route 53 delegation set
scripts/                deploy.sh / destroy.sh, evaluations, local Langfuse setup, checks
evals/                  Evaluation cases
tests/                  Tests for the deployment and repository scripts
docs/                   Specification, local development, evaluations, ADRs
.claude/                Coding-agent roles and skills used to develop this project
```

## Documentation

- [Project specification](docs/project-specification.md)
- [Local development](docs/local-development.md)
- [AWS environments](infra/README.md)
- [Evaluations](docs/evaluations.md) and [results](docs/evaluation-results.md)
- [Architecture decision records](docs/decisions/)
- [Contributing](CONTRIBUTING.md)

## License

Licensed under the [Apache License 2.0](LICENSE).
