"""Application settings, read from environment variables (e.g. DATABASE_URL).

The same code runs locally and in AWS; only the configuration differs:

    local      SQLite or local Postgres, files on disk, X-Dev-User header identity
    staging/   PostgreSQL (RDS), S3, Cognito JWTs, SQS wake-ups, real Bedrock model
    production

`validate_environment` refuses unsafe combinations at startup, e.g. a cloud
environment without Cognito, or the fake model outside local development.
"""

from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore", populate_by_name=True)

    # --- Environment and storage ---------------------------------------------
    environment: Literal["local", "staging", "production"] = Field(
        "local", validation_alias=AliasChoices("ENVIRONMENT", "ENV", "environment")
    )
    release_id: str = "development"
    database_url: str = "sqlite:///./local-data/research.db"
    storage_backend: Literal["local", "s3"] = "local"
    storage_path: Path = Path("local-data/uploads")
    s3_bucket: str = ""
    # Optional: the API posts a wake-up message here; the database stays the source of truth.
    sqs_queue_url: str = ""
    aws_region: str = "us-east-1"

    # --- Model, search and embeddings ------------------------------------------
    # "fake" is a deterministic offline model for tests; it is refused outside local.
    model_provider: Literal["fake", "bedrock"] = "bedrock"
    bedrock_model_id: str = ""
    # Context window the agent may use before it summarizes the conversation.
    model_context_tokens: int = 64_000
    tavily_api_key: str = ""
    embedding_provider: Literal["fake", "sentence-transformers"] = "sentence-transformers"
    embedding_model: str = ""

    # --- Identity ---------------------------------------------------------------
    # Locally, this email is the automatically approved owner. In the cloud the
    # first owner is promoted explicitly (`manage bootstrap-owner`).
    bootstrap_owner_email: str = "demo@example.test"
    cognito_issuer: str = ""
    cognito_client_id: str = ""
    allowed_origins: list[str] = ["http://localhost:3000"]

    # --- Limits -----------------------------------------------------------------
    max_upload_bytes: int = 20 * 1024 * 1024
    max_user_storage_bytes: int = 200 * 1024 * 1024
    max_user_documents: int = 50
    max_queue_size: int = 10  # queued + running runs across all users
    run_timeout_seconds: int = 900
    lease_seconds: int = 60  # worker heartbeat lease on a running run
    max_run_attempts: int = 3  # total attempts, so a run survives two worker crashes
    search_call_limit: int = 10  # Tavily search + page reads per run

    # --- Langfuse tracing (optional) --------------------------------------------
    langfuse_base_url: str = ""
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    # Record prompts, completions, tool arguments/results and reports in traces.
    langfuse_capture_io: bool = True

    @model_validator(mode="after")
    def validate_environment(self):
        if self.model_provider == "bedrock" and not self.bedrock_model_id:
            raise ValueError("BEDROCK_MODEL_ID must be explicitly configured")
        if self.embedding_provider == "sentence-transformers" and not self.embedding_model:
            raise ValueError("EMBEDDING_MODEL must be explicitly configured")
        if self.storage_backend == "s3" and not self.s3_bucket:
            raise ValueError("S3_BUCKET is required")
        if self.environment != "local":
            # Cloud environments must use the real, shared, authenticated services.
            if not self.database_url.startswith("postgresql"):
                raise ValueError("Cloud environments require PostgreSQL")
            if not (
                self.cognito_issuer.startswith("https://cognito-idp.") and self.cognito_client_id
            ):
                raise ValueError("Cloud environments require Cognito issuer and client ID")
            if self.storage_backend != "s3" or self.model_provider != "bedrock":
                raise ValueError("Cloud environments require S3 and a real model provider")
            if self.embedding_provider != "sentence-transformers":
                raise ValueError("Cloud environments require real embeddings")
        if self.model_context_tokens < 4096:
            raise ValueError("MODEL_CONTEXT_TOKENS must be at least 4096")
        if self.max_queue_size < 1 or self.lease_seconds < 10 or self.run_timeout_seconds < 1:
            raise ValueError("Invalid operational limits")
        return self
