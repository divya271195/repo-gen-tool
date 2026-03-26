"""
backend/services/claude_client.py
===================================
Claude API Client

Calls the Anthropic Messages API with the assembled prompt and streams
the response back token-by-token. Uses server-sent events (SSE) to push
live progress to the frontend during generation.

Model used: claude-sonnet-4-6 (fast, capable, cost-efficient for large outputs)
Max output tokens: 16000 (sufficient for 20+ files of PySpark + SQL + docs)

Streaming is essential here — repo generation can take 60–120 seconds.
Without streaming, the frontend would show a blank spinner for the entire run.
"""

import logging
import os
from collections.abc import AsyncGenerator
from typing import Optional

import anthropic

logger = logging.getLogger(__name__)

# Model used for all repo generation. Pinned for reproducibility.
# Update to claude-opus-4-6 for larger/more complex codebases if needed.
GENERATION_MODEL = "claude-sonnet-4-6"

# Maximum output tokens. ~16k covers ~20 files of average complexity.
# Increase to 32000 for very large repos (increases latency + cost).
MAX_OUTPUT_TOKENS = 16000


class ClaudeClient:
    """
    Async client for the Anthropic Messages API.

    Wraps anthropic.AsyncAnthropic and provides a single streaming method
    that yields text deltas as they arrive, suitable for SSE broadcasting.

    API key is read from the ANTHROPIC_API_KEY environment variable.
    The anthropic SDK reads this automatically — no explicit passing needed.
    """

    def __init__(self) -> None:
        # anthropic.AsyncAnthropic reads ANTHROPIC_API_KEY from env automatically.
        # Raise early if the key is not set rather than failing mid-generation.
        if not os.getenv("ANTHROPIC_API_KEY"):
            raise EnvironmentError(
                "ANTHROPIC_API_KEY environment variable is not set. "
                "Add it to your .env file."
            )
        self._client = anthropic.AsyncAnthropic()

    async def generate_repo_stream(
        self,
        system_prompt: str,
        user_message: str,
        job_id: str,
    ) -> AsyncGenerator[str, None]:
        """
        Stream Claude's repo generation response as text deltas.

        Opens an SSE-compatible streaming connection to the Anthropic API
        and yields each text delta as it arrives. The caller (main.py) wraps
        these deltas into SSE events and pushes them to the frontend.

        Args:
            system_prompt: The guideline.md content — tells Claude HOW to build.
            user_message:  The Confluence context — tells Claude WHAT to build.
            job_id:        Unique job identifier for logging and correlation.

        Yields:
            Text delta strings as they stream from the API.
            Yields a special sentinel "__DONE__" when generation is complete.

        Raises:
            anthropic.APIError: On API-level errors (rate limit, invalid key, etc.)
        """
        logger.info(
            "[job=%s] Starting Claude generation. model=%s, max_tokens=%d",
            job_id, GENERATION_MODEL, MAX_OUTPUT_TOKENS,
        )

        input_tokens_estimate = (len(system_prompt) + len(user_message)) // 4
        logger.info(
            "[job=%s] Estimated input tokens: ~%d", job_id, input_tokens_estimate
        )

        try:
            async with self._client.messages.stream(
                model=GENERATION_MODEL,
                max_tokens=MAX_OUTPUT_TOKENS,
                system=system_prompt,
                messages=[{"role": "user", "content": user_message}],
            ) as stream:
                async for text_delta in stream.text_stream:
                    yield text_delta

            # Retrieve final usage stats for logging
            final_message = await stream.get_final_message()
            usage = final_message.usage
            logger.info(
                "[job=%s] Generation complete. input_tokens=%d, output_tokens=%d",
                job_id,
                usage.input_tokens,
                usage.output_tokens,
            )

        except anthropic.RateLimitError:
            logger.error("[job=%s] Anthropic rate limit hit.", job_id)
            yield "\n\n[ERROR] Rate limit reached. Please retry in a few seconds.\n"
        except anthropic.AuthenticationError:
            logger.error("[job=%s] Invalid ANTHROPIC_API_KEY.", job_id)
            yield "\n\n[ERROR] Invalid API key. Check your ANTHROPIC_API_KEY in .env.\n"
        except anthropic.APIError as e:
            logger.error("[job=%s] Anthropic API error: %s", job_id, e)
            yield f"\n\n[ERROR] API error: {e}\n"
        finally:
            # Always yield sentinel so the frontend knows generation ended
            yield "__DONE__"

    async def close(self) -> None:
        """Close the underlying HTTP client."""
        await self._client.close()
