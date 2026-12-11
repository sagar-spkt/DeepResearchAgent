# AWS environments

Staging and production are each a **disposable** copy of the same stack. They are
created, updated and destroyed only by the GitHub Actions *Deploy* and *Destroy*
workflows; nothing is deployed from a laptop. Destroying an environment deletes
all of its data. See [ADR-0012](../docs/decisions/0012-simple-github-actions-environments.md)
and [ADR-0013](../docs/decisions/0013-per-environment-dns-and-simplification.md).

| Path | What it is |
| --- | --- |
| `infra/ci/` | One-time bootstrap, applied by hand: GitHub OIDC deploy roles and the Route 53 delegation set. |
| `infra/aws/` | One environment: VPC, EKS, RDS, S3, SQS, ECR, Cognito, ACM, Route 53 zone, IAM. |
| `infra/aws/env/<env>.tfvars` | Per-environment hostname and settings. |
| `scripts/deploy.sh` | Terraform apply → build and push images → Helm installs → DNS record → smoke tests. |
| `scripts/destroy.sh` | Remove Helm releases (they own the ALB and EBS volumes), then `terraform destroy`. |

Terraform state lives in the versioned S3 bucket `ra-088759500358-terraform-state`
under `deepresearch/<env>/aws.tfstate`. Generated passwords exist only in that
encrypted state and in Kubernetes Secrets.

## What one environment contains

```
Route 53 zone <app host> ── A alias ──► ALB (created by the Ingress)
                                          │ HTTPS (ACM certificate)
VPC, 2 AZs, no NAT gateway               ▼
└─ EKS, one m6i.xlarge node ── namespace "research"
     research-web (Next.js) ──► research-api (FastAPI) ◄──► research-worker (agent)
     langfuse-web / langfuse-worker, clickhouse, valkey (EBS gp3 volumes)
   (EKS node in public subnets; RDS in private subnets with no internet route)
   RDS PostgreSQL 16 + pgvector (databases "research" and "langfuse")
   S3 buckets (documents, Langfuse events) · SQS queue + DLQ · ECR repos · Cognito user pool
```

Pods reach AWS with **EKS Pod Identity** roles (`workload-iam.tf`): the
application role can call the configured Bedrock model and use its S3 bucket and
SQS queue; Langfuse has its own role (its S3 bucket, plus the Bedrock judge model
for LLM-as-a-judge evaluations). No AWS keys are stored anywhere.

## DNS

`spktsagar.com` is hosted at Cloudflare. Each environment hostname is delegated
to Route 53:

| Environment | Hostname |
| --- | --- |
| staging | `research-staging.spktsagar.com` |
| production | `research.spktsagar.com` |

`infra/ci` owns a Route 53 **reusable delegation set**: four fixed nameservers,
free of charge. Each environment's Terraform creates a hosted zone for its
hostname on that set (so it always gets the same nameservers) and deletes it on
destroy. A hosted zone costs $0.50/month, so nothing is billed for DNS while an
environment is destroyed, and Cloudflare never needs to change. Trade-off: while
an environment is down its delegation dangles (see ADR-0013 for the takeover
risk and how to close it).

## One-time setup

1. **Bootstrap** (as an AWS administrator):

   ```sh
   terraform -chdir=infra/ci init -backend-config="bucket=ra-088759500358-terraform-state"
   terraform -chdir=infra/ci apply
   terraform -chdir=infra/ci output delegation_set_name_servers
   ```

   This creates the roles `deepresearch-<env>-deploy` and the delegation set.
   Each role trusts only GitHub Actions jobs running in the matching GitHub
   environment of this repository (immutable subject
   `repo:sagar-spkt@22609549/DeepResearchAgent@1457879530:environment:<env>`).
   The roles have `AdministratorAccess` because Terraform creates IAM roles,
   EKS, RDS and networking.
2. **Cloudflare**: for each hostname above, add four `NS` records pointing to
   the `delegation_set_name_servers`. Put the delegation set ID
   (`delegation_set_id` output) in both `env/*.tfvars` files.
3. **GitHub**: in the `staging` and `production` environments set variable
   `BOOTSTRAP_OWNER_EMAIL` (the first owner) and, for web search, secret
   `TAVILY_API_KEY`. Restrict both environments to protected branches (`main`).

## Operations

- **Deploy**: run the *Deploy* workflow on `main`. `staging` provisions or
  updates staging and smoke-tests it (API readiness, a real Bedrock call,
  Langfuse health, HTTPS and the HTTP→HTTPS redirect). `staging-then-production`
  then does the same for production, only if staging passed in the same run.
  A first deploy takes roughly 30–40 minutes (EKS and RDS creation).
- **First owner**: sign up in the app as `BOOTSTRAP_OWNER_EMAIL`, verify the
  email, then re-run *Deploy*; it promotes that verified Cognito user to
  approved owner. Approve everyone else from the app's Administration tab.
- **Destroy**: run the *Destroy* workflow, choose the environment and type its
  name again in `confirm`.
- **Debug**: IAM users in `admin_principal_arns` can run
  `aws eks update-kubeconfig --name deepresearch-<env>` and use `kubectl`.
- **Langfuse console**: there is no public route. Run
  `kubectl -n research port-forward svc/langfuse 3000:3000` and open
  <http://localhost:3000>. The admin password is `LANGFUSE_INIT_USER_PASSWORD`
  in the `research-observability` Secret.
- **Model prices in Langfuse**: Langfuse has no built-in Amazon Nova prices, so
  each deploy registers them with `scripts/langfuse_register_models.py`
  (update `MODELS` there when prices change).

## Cost

While an environment exists it runs one EKS control plane, one `m6i.xlarge`
node, one `db.t4g.small` RDS instance, one ALB and one hosted zone: roughly
$0.35/hour in `us-east-1`, plus Bedrock usage and data transfer. Destroy
environments you are not using.
