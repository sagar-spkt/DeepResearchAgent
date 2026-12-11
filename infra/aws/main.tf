# One root per environment. Everything here is disposable: `terraform destroy`
# removes the whole environment including its data.
#   terraform -chdir=infra/aws init -backend-config="bucket=<state bucket>" \
#     -backend-config="key=deepresearch/<env>/aws.tfstate"
#   terraform -chdir=infra/aws apply -var-file=env/<env>.tfvars

terraform {
  required_version = ">= 1.10, < 2.0"
  required_providers {
    aws    = { source = "hashicorp/aws", version = "= 6.20.0" }
    random = { source = "hashicorp/random", version = "= 3.7.2" }
  }
  backend "s3" {
    region       = "us-east-1"
    encrypt      = true
    use_lockfile = true
  }
}

provider "aws" {
  region = var.region
  default_tags {
    tags = { Project = "deepresearch", Environment = var.environment, ManagedBy = "terraform" }
  }
}

variable "region" {
  type    = string
  default = "us-east-1"
}

variable "environment" {
  type = string
  validation {
    condition     = contains(["staging", "production"], var.environment)
    error_message = "environment must be staging or production."
  }
}

variable "app_host" {
  type        = string
  description = "Public HTTPS hostname. The environment creates a Route 53 zone with this name."
}

variable "delegation_set_id" {
  type        = string
  description = "Reusable delegation set from infra/ci, so the zone always gets the nameservers Cloudflare delegates to."
}

variable "availability_zones" {
  type    = list(string)
  default = ["us-east-1a", "us-east-1b"]
}

variable "kubernetes_version" {
  type    = string
  default = "1.37"
}

variable "node_instance_type" {
  type    = string
  default = "m6i.xlarge"
}

variable "database_instance_class" {
  type    = string
  default = "db.t4g.small"
}

variable "bedrock_model_id" {
  type    = string
  default = "amazon.nova-pro-v1:0"
}

# Model Langfuse's LLM-as-a-judge evaluators call through a Bedrock LLM connection
# that uses Langfuse's own Pod Identity role (no stored keys).
variable "judge_model_id" {
  type    = string
  default = "deepseek.v3.2"
}

variable "admin_principal_arns" {
  type        = list(string)
  default     = []
  description = "Extra IAM users/roles granted EKS cluster-admin (for debugging with kubectl)."
}

data "aws_caller_identity" "current" {}

# The environment owns its DNS zone: created on deploy, deleted on destroy (a
# hosted zone costs $0.50/month while it exists). force_destroy also removes the
# ALB alias record that scripts/deploy.sh adds outside Terraform.
resource "aws_route53_zone" "main" {
  name              = var.app_host
  delegation_set_id = var.delegation_set_id
  force_destroy     = true
}

locals {
  name       = "deepresearch-${var.environment}"
  account_id = data.aws_caller_identity.current.account_id
}
