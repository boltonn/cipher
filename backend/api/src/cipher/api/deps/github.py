"""GitHub issue client, wired from the ``GITHUB__*`` settings block."""

from collections.abc import AsyncGenerator
from typing import Annotated
from urllib.parse import quote_plus

import httpx
from fastapi import Depends, HTTPException

from cipher.api.settings import GithubConfig, settings


class GithubIssueClient:
    """Thin async wrapper over the GitHub REST issues API."""

    def __init__(self, config: GithubConfig, *, client: httpx.AsyncClient) -> None:
        self._config = config
        self._client = client

    @property
    def repo(self) -> str:
        """The ``owner/repo`` that receives dataset-request issues."""
        return self._config.repo

    @property
    def issues_url(self) -> str:
        """A github.com search URL for open dataset-request issues (for thumbs-up)."""
        query = "is:issue state:open"
        if self._config.labels:
            query += f" label:{self._config.labels[0]}"
        return f"https://github.com/{self._config.repo}/issues?q={quote_plus(query)}"

    async def create_issue(self, *, title: str, body: str) -> dict:
        """Create an issue in the configured repo, applying labels and issue type."""
        payload: dict = {"title": title, "body": body}
        if self._config.labels:
            payload["labels"] = self._config.labels
        if self._config.issue_type:
            payload["type"] = self._config.issue_type

        url = f"{self._config.api_base.rstrip('/')}/repos/{self._config.repo}/issues"
        headers = {
            "Authorization": f"Bearer {self._config.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        response = await self._client.post(url, json=payload, headers=headers)

        if response.status_code >= 300:
            raise HTTPException(
                status_code=502,
                detail=f"GitHub issue creation failed ({response.status_code}): {response.text}",
            )
        return response.json()


async def github_client() -> AsyncGenerator[GithubIssueClient | None]:
    """Lifespan dependency: one GitHub issue client, or `None` if the integration is unconfigured."""
    if settings.github is None:
        yield None
        return
    async with httpx.AsyncClient(timeout=15.0) as client:
        yield GithubIssueClient(settings.github, client=client)


OptionalGithubClientDep = Annotated[GithubIssueClient | None, Depends(github_client, scope="lifespan")]
"""For an endpoint that can report "not configured" as a normal result: an integration being off isn't an error."""


async def require_github_client(client: OptionalGithubClientDep) -> GithubIssueClient:
    """The GitHub issue client, or 503: for an endpoint that can't do its job at all without GitHub."""
    if client is None:
        raise HTTPException(status_code=503, detail="GitHub integration is not configured")
    return client


GithubClientDep = Annotated[GithubIssueClient, Depends(require_github_client)]
