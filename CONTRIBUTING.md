# Contributing

1. Branch from `main` and keep the pull request focused.
2. Run the checks listed under [Testing](README.md#testing). CI runs the same
   checks; the `main` ruleset requires all seven CI jobs to pass.
3. Add or update tests for behaviour changes, especially authorization,
   failure and recovery paths. Tests use fake model and embedding providers;
   they must never need cloud credentials or paid APIs.
4. Record significant design changes as an ADR in `docs/decisions/`.
5. Keep documentation in step with behaviour; don't document commands that
   don't exist.

Deployment changes (Terraform, Helm, `scripts/deploy.sh`, `scripts/destroy.sh`)
should state their cost and data impact. Environments are deployed and destroyed
only through the *Deploy* and *Destroy* workflows (see [infra/README.md](infra/README.md)).

Never commit credentials, uploaded documents, database dumps, Terraform state or
private transcripts. Use synthetic test data.
