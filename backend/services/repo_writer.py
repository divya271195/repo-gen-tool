"""
backend/services/repo_writer.py
=================================
Repo Writer

Parses Claude's streamed response and writes each generated file to disk.

Claude is instructed to format every file as:

    ### FILE: path/to/file.ext
    ```language
    <file content>
    ```

This module:
  1. Buffers the full Claude response as it streams
  2. Parses every FILE block using a line-by-line state machine
  3. Creates directories as needed and writes each file atomically
  4. Returns a manifest of all files written

Design choice — state machine over regex:
    The FILE blocks can be large (hundreds of lines). A regex approach would
    require buffering the entire response before parsing. The state machine
    processes line-by-line, enabling incremental progress reporting.
"""

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)

# Matches: ### FILE: path/to/file.py
FILE_HEADER_RE = re.compile(r"^###\s+FILE:\s+(.+)$", re.IGNORECASE)

# Matches opening code fence: ```python or ``` or ```sql etc.
FENCE_OPEN_RE = re.compile(r"^```\S*$")

# Matches closing code fence: ```
FENCE_CLOSE_RE = re.compile(r"^```\s*$")


@dataclass
class WrittenFile:
    """Metadata about a single file written to disk."""
    relative_path: str          # e.g. pipelines/ingestion_job.py
    absolute_path: str          # Full path on disk
    size_bytes: int             # File size after write
    language: str = ""          # Code fence language hint (e.g. python, sql)


@dataclass
class WriteResult:
    """Summary of a full repo write operation."""
    output_dir: str
    files: list[WrittenFile] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def file_count(self) -> int:
        return len(self.files)

    @property
    def total_size_bytes(self) -> int:
        return sum(f.size_bytes for f in self.files)


class RepoWriter:
    """
    Parses Claude's full response text and writes generated files to disk.

    Usage:
        writer = RepoWriter(output_dir="/path/to/output")
        result = writer.write(claude_response_text)
        print(f"Wrote {result.file_count} files to {result.output_dir}")
    """

    def __init__(self, output_dir: str) -> None:
        """
        Initialise the writer with a target output directory.

        Args:
            output_dir: Absolute or relative path where the repo will be written.
                        Created if it does not exist.
        """
        self.output_dir = Path(output_dir).expanduser().resolve()
        self.output_dir.mkdir(parents=True, exist_ok=True)
        logger.info("RepoWriter initialised. Output dir: %s", self.output_dir)

    def write(self, claude_response: str) -> WriteResult:
        """
        Parse Claude's response and write all FILE blocks to disk.

        Parsing uses a three-state machine:
            SCANNING  → looking for a ### FILE: header
            IN_HEADER → found header, waiting for opening code fence
            IN_FILE   → inside code fence, collecting file content lines

        Args:
            claude_response: Full text of Claude's generation response.

        Returns:
            WriteResult with a manifest of all files written and any errors.
        """
        result = WriteResult(output_dir=str(self.output_dir))

        # State machine state
        state = "SCANNING"
        current_path: str = ""
        current_lang: str = ""
        current_lines: list[str] = []

        for raw_line in claude_response.splitlines():
            line = raw_line.rstrip("\r")

            if state == "SCANNING":
                m = FILE_HEADER_RE.match(line)
                if m:
                    current_path = m.group(1).strip()
                    # Sanitise path: strip leading slashes to prevent path traversal
                    current_path = current_path.lstrip("/").lstrip("\\")
                    state = "IN_HEADER"
                    current_lines = []
                    current_lang = ""

            elif state == "IN_HEADER":
                m = FENCE_OPEN_RE.match(line)
                if m:
                    # Extract language hint from fence (e.g. ```python → python)
                    current_lang = line.strip("`").strip()
                    state = "IN_FILE"

            elif state == "IN_FILE":
                if FENCE_CLOSE_RE.match(line):
                    # End of file block — write collected lines to disk
                    written = self._write_file(
                        current_path, current_lines, current_lang, result
                    )
                    if written:
                        logger.info(
                            "Written: %s (%d bytes)", current_path, written.size_bytes
                        )
                    state = "SCANNING"
                    current_path = ""
                    current_lines = []
                    current_lang = ""
                else:
                    current_lines.append(line)

        # Handle unclosed fence at end of response (malformed output)
        if state == "IN_FILE" and current_path and current_lines:
            logger.warning(
                "Unclosed FILE block for '%s' — writing anyway.", current_path
            )
            self._write_file(current_path, current_lines, current_lang, result)

        logger.info(
            "Repo write complete: %d files, %d bytes, %d errors.",
            result.file_count, result.total_size_bytes, len(result.errors),
        )
        return result

    def _write_file(
        self,
        relative_path: str,
        lines: list[str],
        language: str,
        result: WriteResult,
    ) -> WrittenFile | None:
        """
        Write a single parsed file to disk under output_dir.

        Creates parent directories as needed. Uses write-then-rename for
        atomic writes (prevents partial files if the process is interrupted).

        Args:
            relative_path: Path relative to output_dir (e.g. pipelines/job.py).
            lines:         Lines of file content (no trailing newline on each).
            language:      Code fence language hint for logging.
            result:        WriteResult to append the WrittenFile record to.

        Returns:
            WrittenFile metadata, or None if the write failed.
        """
        if not relative_path:
            return None

        target = self.output_dir / relative_path

        # Security: ensure resolved path stays under output_dir
        try:
            target.resolve().relative_to(self.output_dir.resolve())
        except ValueError:
            msg = f"Path traversal attempt blocked: {relative_path}"
            logger.error(msg)
            result.errors.append(msg)
            return None

        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            content = "\n".join(lines) + "\n"  # Always end file with newline

            # Write to a temp file first, then rename (atomic on most OS)
            tmp_path = target.with_suffix(target.suffix + ".tmp")
            tmp_path.write_text(content, encoding="utf-8")
            tmp_path.rename(target)

            written = WrittenFile(
                relative_path=relative_path,
                absolute_path=str(target),
                size_bytes=len(content.encode("utf-8")),
                language=language,
            )
            result.files.append(written)
            return written

        except OSError as e:
            msg = f"Failed to write {relative_path}: {e}"
            logger.error(msg)
            result.errors.append(msg)
            return None

    def write_manifest(self, result: WriteResult) -> None:
        """
        Write a MANIFEST.txt file to the output directory listing all generated files.

        This is useful for auditing what was created and for CI checks.

        Args:
            result: Completed WriteResult from a write() call.
        """
        manifest_path = self.output_dir / "MANIFEST.txt"
        lines = [
            f"# Repo generation manifest",
            f"# Output dir: {result.output_dir}",
            f"# Total files: {result.file_count}",
            f"# Total size: {result.total_size_bytes:,} bytes",
            "",
        ]
        for f in sorted(result.files, key=lambda x: x.relative_path):
            lines.append(f"{f.relative_path}  ({f.size_bytes:,} bytes)")

        if result.errors:
            lines.append("\n# Errors:")
            for err in result.errors:
                lines.append(f"  ERROR: {err}")

        manifest_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        logger.info("Manifest written to: %s", manifest_path)
