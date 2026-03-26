"""
backend/services/confluence_mcp.py
====================================
Confluence MCP Client

Connects to a running Confluence MCP server and fetches page content
given one or more Confluence page URLs. The MCP server handles auth,
rate limiting, and HTML-to-text conversion.

MCP server used: https://github.com/sooperset/mcp-atlassian
Configure it by setting CONFLUENCE_URL, CONFLUENCE_USERNAME, CONFLUENCE_API_TOKEN
in your .env file. The MCP server exposes tools over stdio or SSE transport.

This module wraps the MCP client SDK to call the `confluence_get_page`
tool for each URL provided by the user.
"""

import asyncio
import logging
import os
from dataclasses import dataclass
from typing import Optional

import httpx

logger = logging.getLogger(__name__)


@dataclass
class ConfluencePage:
    """Represents a fetched Confluence page."""
    url: str
    title: str
    space_key: str
    content: str          # Plain text extracted from Confluence storage format
    page_id: str
    last_modified: Optional[str] = None


class ConfluenceMCPClient:
    """
    Thin async wrapper around the Confluence MCP server's REST bridge.

    The MCP server (mcp-atlassian) exposes an HTTP bridge at MCP_SERVER_URL.
    We call it with the Confluence page URL and receive structured page data.

    For local dev, the MCP server runs as a sidecar via docker-compose.
    In production, it can be a separate service or a Lambda.

    Environment variables:
        MCP_SERVER_URL          Base URL of the running MCP server bridge
                                Default: http://localhost:3000
        CONFLUENCE_BASE_URL     Your Confluence cloud URL
                                e.g. https://your-org.atlassian.net/wiki
        MCP_REQUEST_TIMEOUT_S   Per-request timeout in seconds (default 30)
    """

    def __init__(self) -> None:
        self.mcp_server_url = os.getenv("MCP_SERVER_URL", "http://localhost:3000")
        self.confluence_base_url = os.getenv("CONFLUENCE_BASE_URL", "")
        self.timeout = float(os.getenv("MCP_REQUEST_TIMEOUT_S", "30"))
        self._client = httpx.AsyncClient(timeout=self.timeout)

    async def fetch_page(self, url: str) -> ConfluencePage:
        """
        Fetch a single Confluence page by its browser URL.

        The MCP server resolves the URL to a page ID, fetches the full
        Confluence storage format, and returns cleaned plain text.

        Args:
            url: Full browser URL of the Confluence page.
                 e.g. https://org.atlassian.net/wiki/spaces/DE/pages/123456/PageTitle

        Returns:
            ConfluencePage with title and plain-text content.

        Raises:
            httpx.HTTPStatusError: If the MCP server returns a non-2xx response.
            httpx.TimeoutException: If the MCP server does not respond in time.
        """
        logger.info("Fetching Confluence page: %s", url)

        payload = {
            "tool": "confluence_get_page",
            "arguments": {
                "url": url,
                "include_metadata": True,
                "format": "text",           # Request plain text, not HTML
            },
        }

        try:
            response = await self._client.post(
                f"{self.mcp_server_url}/invoke",
                json=payload,
            )
            response.raise_for_status()
            data = response.json()

            return ConfluencePage(
                url=url,
                title=data.get("title", "Untitled"),
                space_key=data.get("space_key", ""),
                content=data.get("content", ""),
                page_id=data.get("page_id", ""),
                last_modified=data.get("last_modified"),
            )

        except httpx.HTTPStatusError as e:
            logger.error(
                "MCP server returned error %d for URL %s: %s",
                e.response.status_code, url, e.response.text,
            )
            raise
        except httpx.TimeoutException:
            logger.error("Timeout fetching Confluence page: %s", url)
            raise

    async def fetch_pages(self, urls: list[str]) -> list[ConfluencePage]:
        """
        Fetch multiple Confluence pages concurrently.

        Pages are fetched in parallel (bounded by asyncio gather).
        Failed pages are logged and skipped rather than aborting the run.

        Args:
            urls: List of Confluence browser URLs to fetch.

        Returns:
            List of successfully fetched ConfluencePage objects.
            Order matches the input URL list (failed pages omitted).
        """
        if not urls:
            raise ValueError("At least one Confluence URL is required.")

        logger.info("Fetching %d Confluence page(s) in parallel.", len(urls))

        tasks = [self.fetch_page(url) for url in urls]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        pages: list[ConfluencePage] = []
        for url, result in zip(urls, results):
            if isinstance(result, Exception):
                logger.warning(
                    "Skipping page %s due to error: %s", url, result
                )
            else:
                pages.append(result)
                logger.info(
                    "Fetched page '%s' (%d chars)", result.title, len(result.content)
                )

        if not pages:
            raise RuntimeError(
                "All Confluence pages failed to fetch. "
                "Check MCP server connectivity and page permissions."
            )

        return pages

    async def health_check(self) -> bool:
        """
        Ping the MCP server to verify connectivity.

        Returns:
            True if the MCP server is reachable and healthy, False otherwise.
        """
        try:
            response = await self._client.get(
                f"{self.mcp_server_url}/health", timeout=5.0
            )
            return response.status_code == 200
        except Exception as e:
            logger.warning("MCP server health check failed: %s", e)
            return False

    async def close(self) -> None:
        """Close the underlying HTTP client connection pool."""
        await self._client.aclose()
