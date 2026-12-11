"""Hard cost limits for *live* evaluation runs (scripts/run_evals.py --live).

LangChain calls a rate limiter before every model request, including Deep Agents'
internal summarization and sub-agent calls. This "rate limiter" never waits: it
reserves the worst case (full context in, full output cap out) for each call and
stops the run once the reserved total would exceed the budget. That turns a
dollar limit into a guarantee rather than an estimate. It also records actual
token and Tavily-credit usage for the evaluation report.

Normal production runs do not use it.
"""

import threading

from langchain_core.rate_limiters import BaseRateLimiter

from .research import RunStopped


class ModelGenerationBudget(BaseRateLimiter):
    """Conservative per-run reservations for live evaluation model calls."""

    def __init__(
        self,
        *,
        max_generations,
        max_input_tokens,
        max_output_tokens,
        input_context_tokens,
        output_tokens_per_generation,
    ):
        self.max_generations = max_generations
        self.max_input_tokens = max_input_tokens
        self.max_output_tokens = max_output_tokens
        self.input_context_tokens = input_context_tokens
        self.output_tokens_per_generation = output_tokens_per_generation
        self.generations = 0
        self.input_reserved = 0
        self.output_reserved = 0
        self.model_usage_records = 0
        self.actual_input_tokens = 0
        self.actual_output_tokens = 0
        self.tavily_requests = 0
        self.tavily_usage_records = 0
        self.tavily_credits_reported = 0
        self.lock = threading.Lock()

    def reserve(self):
        with self.lock:
            if self.generations >= self.max_generations:
                raise RunStopped("Evaluation model-generation budget exhausted")
            if self.input_reserved + self.input_context_tokens > self.max_input_tokens:
                raise RunStopped("Evaluation input-token budget exhausted")
            if self.output_reserved + self.output_tokens_per_generation > self.max_output_tokens:
                raise RunStopped("Evaluation output-token budget exhausted")
            self.generations += 1
            self.input_reserved += self.input_context_tokens
            self.output_reserved += self.output_tokens_per_generation

    def acquire(self, *, blocking=True):
        self.reserve()
        return True

    async def aacquire(self, *, blocking=True):
        self.reserve()
        return True

    def record_model_usage(self, input_tokens, output_tokens):
        with self.lock:
            self.model_usage_records += 1
            self.actual_input_tokens += max(0, int(input_tokens))
            self.actual_output_tokens += max(0, int(output_tokens))

    def record_tavily_attempt(self):
        with self.lock:
            self.tavily_requests += 1

    def record_tavily_usage(self, credits):
        if not isinstance(credits, int) or credits < 0:
            return
        with self.lock:
            self.tavily_usage_records += 1
            self.tavily_credits_reported += credits

    def snapshot(self):
        with self.lock:
            return {
                "generations_reserved": self.generations,
                "input_tokens_reserved": self.input_reserved,
                "output_tokens_reserved": self.output_reserved,
                "model_usage_records": self.model_usage_records,
                "actual_input_tokens_reported": self.actual_input_tokens,
                "actual_output_tokens_reported": self.actual_output_tokens,
                "model_usage_records_missing": max(
                    self.generations - self.model_usage_records, 0
                ),
                "tavily_requests": self.tavily_requests,
                "tavily_credits_reported": self.tavily_credits_reported,
                "tavily_usage_records_missing": max(
                    self.tavily_requests - self.tavily_usage_records, 0
                ),
            }
