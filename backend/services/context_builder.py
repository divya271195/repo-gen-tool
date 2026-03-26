"""
backend/services/context_builder.py
=====================================
Context Builder

Assembles the full prompt that gets sent to Claude.
Combines:
  1. The active guideline.md  (system prompt — defines all repo rules)
  2. All fetched Confluence pages (user content — the BRD/specs)
  3. Per-run overrides (architecture, SQL dialect, test framework, etc.)

The resulting prompt instructs Claude to generate a complete, production-grade
repository. Claude's response is expected to contain file blocks in the format:

    ### FILE: path/to/file.py
    ```python
    <file content>
    ```

The repo_writer.py service parses these blocks and writes them to disk.
"""

import logging
import os
from pathlib import Path

from services.confluence_mcp import ConfluencePage

logger = logging.getLogger(__name__)

# Directory containing .md guideline presets shipped with the tool
GUIDELINES_DIR = Path(__file__).parent.parent / "guidelines"


class ContextBuilder:
    """
    Assembles the system prompt (guideline) and user message (context + instructions)
    that are sent to Claude for repo generation.

    Separation of concerns:
        - System prompt  = guideline.md   → tells Claude HOW to build repos
        - User message   = page content   → tells Claude WHAT to build
        - Overrides      = key-value dict → per-run customisations of defaults
    """

    def __init__(self, guideline_name: str = "pyspark_delta") -> None:
        """
        Initialise the builder with a named guideline preset.

        Args:
            guideline_name: Name of a .md file in backend/guidelines/ (without extension).
                            Built-in presets: pyspark_delta, dbt_snowflake.
                            Pass 'custom' to load from CUSTOM_GUIDELINE_PATH env var.
        """
        self.guideline_name = guideline_name
        self.guideline_content = self._load_guideline(guideline_name)

    def _load_guideline(self, name: str) -> str:
        """
        Load the guideline markdown file for the given preset name.

        Args:
            name: Guideline preset name (e.g. 'pyspark_delta').

        Returns:
            Full text content of the guideline file.

        Raises:
            FileNotFoundError: If no matching guideline file exists.
        """
        if name == "custom":
            custom_path = os.getenv("CUSTOM_GUIDELINE_PATH")
            if not custom_path or not Path(custom_path).exists():
                raise FileNotFoundError(
                    "CUSTOM_GUIDELINE_PATH is not set or file does not exist."
                )
            path = Path(custom_path)
        else:
            path = GUIDELINES_DIR / f"{name}.md"
            if not path.exists():
                available = [f.stem for f in GUIDELINES_DIR.glob("*.md")]
                raise FileNotFoundError(
                    f"Guideline '{name}' not found. "
                    f"Available presets: {available}"
                )

        content = path.read_text(encoding="utf-8")
        logger.info(
            "Loaded guideline '%s' (%d chars) from %s", name, len(content), path
        )
        return content

    def build_system_prompt(self) -> str:
        """
        Return the system prompt to send to Claude.

        The system prompt is the guideline.md verbatim. It defines all repo
        generation rules: folder structure, coding standards, layer rules,
        naming conventions, and what to do when the BRD is ambiguous.

        Returns:
            Full guideline markdown text as the system prompt string.
        """
        return self.guideline_content

    def build_user_message(
        self,
        pages: list[ConfluencePage],
        overrides: dict | None = None,
    ) -> str:
        """
        Construct the user-turn message sent to Claude.

        The message contains:
          1. A short instruction preamble
          2. All fetched Confluence page contents, clearly separated
          3. Any per-run overrides (e.g. SQL dialect, architecture type)
          4. Explicit output format instructions (FILE blocks)

        Args:
            pages:     List of fetched ConfluencePage objects.
            overrides: Optional dict of per-run override values, e.g.:
                       {"architecture": "Medallion", "sql_dialect": "Snowflake"}

        Returns:
            Formatted user message string ready to send to the Anthropic API.
        """
        parts: list[str] = []

        # --- Preamble ---
        parts.append(
            "You are a senior data engineer. Using the guideline rules in your "
            "system prompt and the business documentation below, generate a "
            "complete, production-grade data engineering repository.\n"
        )

        # --- Confluence page content ---
        parts.append(
            f"## Source documents ({len(pages)} page(s) from Confluence)\n"
        )
        for i, page in enumerate(pages, start=1):
            parts.append(
                f"### Document {i}: {page.title}\n"
                f"URL: {page.url}\n"
                f"Space: {page.space_key}\n"
                f"Last modified: {page.last_modified or 'unknown'}\n\n"
                f"{page.content}\n"
            )

        # --- Per-run overrides ---
        if overrides:
            active_overrides = {k: v for k, v in overrides.items() if v}
            if active_overrides:
                parts.append("## Per-run overrides (take precedence over guideline defaults)\n")
                for key, value in active_overrides.items():
                    parts.append(f"- **{key}**: {value}")
                parts.append("")

        # --- Output format instructions ---
        parts.append(
            "## Output format\n\n"
            "Generate every file in the repository using this exact format:\n\n"
            "### FILE: <relative/path/to/file.ext>\n"
            "```<language>\n"
            "<file content>\n"
            "```\n\n"
            "Rules:\n"
            "- Every file gets its own ### FILE: block. No exceptions.\n"
            "- Use the relative path from the repo root (e.g. pipelines/ingestion_job.py).\n"
            "- Include ALL files: Python, SQL, YAML, Markdown, .gitignore, requirements.txt, claude.md.\n"
            "- Every function must have a docstring. Every file must have a module docstring.\n"
            "- Add inline comments explaining non-obvious logic.\n"
            "- Do not add any explanatory text outside of the FILE blocks except a brief summary at the end.\n"
            "- If the document is ambiguous on a rule, document the assumption in docs/assumptions.md.\n"
            "- Never invent business rules not stated in the source documents.\n"
        )

        return "\n".join(parts)

    def estimate_token_count(self, text: str) -> int:
        """
        Rough token count estimate for budget checking.
        Uses the heuristic of ~4 chars per token for English prose.

        Args:
            text: Input text to estimate.

        Returns:
            Estimated token count.
        """
        return len(text) // 4
