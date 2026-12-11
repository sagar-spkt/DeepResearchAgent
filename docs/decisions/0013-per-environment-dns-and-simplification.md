# ADR-0013: Per-environment DNS zones and a smaller codebase

Status: accepted (2026-12-10). Amends ADR-0012.

## Context

A Route 53 hosted zone costs $0.50/month for as long as it exists. The shared
`research.spktsagar.com` zone outlived destroyed environments, so it was
deleted by hand, which broke the next deploy (Terraform looked the zone up as
a data source). The parent domain `spktsagar.com` is registered and hosted at
Cloudflare, which delegates subdomains to Route 53 with NS records. A newly
created zone normally gets four random nameservers, which would mean editing
Cloudflare on every deploy.

Separately, the repository had grown hard to explain: a generator producing
coding-agent instructions for three tools, an unused vLLM provider, an
always-disabled Langfuse console gateway, and YAML files written as JSON so a
stdlib-only checker could parse them.

## Decision

- `infra/ci` creates one **reusable delegation set** (free): four fixed Route 53
  nameservers. Cloudflare delegates each environment hostname to them once.
- Each environment's Terraform **creates its own hosted zone** named after its
  hostname, on that delegation set, with `force_destroy` so `terraform destroy`
  removes it together with the ALB alias record that `scripts/deploy.sh` adds.
  A destroyed environment therefore leaves no DNS cost behind.
- Cloudflare cannot delegate a name below one it has already delegated away,
  and production's zone (which could otherwise delegate to staging) is deleted
  with production. So staging moves from `staging.research.spktsagar.com` to the
  sibling `research-staging.spktsagar.com`. Production stays `research.spktsagar.com`.
- Remove the vLLM provider and `langchain-openai`, the console gateway stubs
  (API and web), the multi-tool agent-adapter generator (the `.claude/` files
  are now edited directly) and stale documents. Workflows, Compose and Helm
  values are ordinary YAML; three check workflows are merged into `ci.yml`
  with unchanged job names (they are the required status checks).

## Consequences

- One-time manual step at Cloudflare (documented in `infra/README.md`). If the
  delegation set is ever deleted, its replacement has new nameservers and the
  Cloudflare records must be updated.
- Route 53 charges $0.50 when a zone is created (waived if it is deleted within
  12 hours) and again on the first of each month it still exists. A short-lived
  deployment therefore costs at most $0.50 for DNS instead of $0.50 every month.
- While an environment is destroyed, Cloudflare still delegates its hostname to
  nameservers on which no zone of ours exists ("dangling delegation"). Another
  AWS account could, with repeated attempts, create a zone with that name on one
  of those nameservers and serve the hostname. Accepted for this portfolio
  project (no user data or cookies are exposed by it); to close it, delete the
  Cloudflare NS records while an environment is down and re-add them before
  deploying.
- Self-hosting a model again would need a new model adapter (one branch in
  `model_factory.py`).
