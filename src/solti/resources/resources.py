"""Resources namespace: cloud resource discovery across connections (api spec
§3.5 — `GET /1/resources/storages|repositories|virtual-machine-pools`).

Partial-failure semantics: a failing connection (invalid credentials,
permission denied) is skipped without failing the request. Every resource
row shares the same shape, discriminated by its `type` wire value
(`storage` | `repository` | `vm-pool`); when a row omits `type` (older API
revisions, e.g. preview's legacy vm-pool shape) the endpoint's own kind
fills it. Fields the current contract requires but a legacy row lacks stay
`None`, and provider-specific extras (e.g. `provider_scope`, legacy
`provider` / `regions` / `maxConcurrentVms`) are preserved verbatim via
`extra="allow"`.
"""

from __future__ import annotations

from typing import Any, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from .._client import SoltiClient
from ..types import ResourcePlatform

_ModelT = TypeVar("_ModelT", bound=BaseModel)


class StorageResource(BaseModel):
    """Storage bucket or container (AWS S3, GCP GCS, Azure Blob, Cloudflare R2)."""

    model_config = ConfigDict(extra="allow")

    type: Literal["storage"] = "storage"
    id: str | None = None
    name: str | None = None
    connection_id: str | None = None
    connection_type: ResourcePlatform | None = None
    platform: ResourcePlatform | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class RepositoryResource(BaseModel):
    """Container image repository (AWS ECR, GCP Artifact Registry, Azure CR,
    GHCR, Docker Registry)."""

    model_config = ConfigDict(extra="allow")

    type: Literal["repository"] = "repository"
    id: str | None = None
    name: str | None = None
    connection_id: str | None = None
    connection_type: ResourcePlatform | None = None
    platform: ResourcePlatform | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class VMPoolResource(BaseModel):
    """Virtual machine compute scope (one per connection scope, plus
    Solti-managed platform pools)."""

    model_config = ConfigDict(extra="allow")

    type: Literal["vm-pool"] = "vm-pool"
    id: str | None = None
    name: str | None = None
    connection_id: str | None = None
    connection_type: ResourcePlatform | None = None
    platform: ResourcePlatform | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ResourcesResource:
    """`/1/resources` — discover cloud resources across the project's
    connections (viewer role or higher)."""

    # The response envelope key differs per endpoint (`storages` /
    # `repositories` / `virtual_machine_pools`); decoded generically like
    # the Go SDK.
    _ENVELOPE_KEYS = ("storages", "repositories", "virtual_machine_pools")

    def __init__(self, client: SoltiClient) -> None:
        self._client = client

    def _list(
        self, path: str, model: type[_ModelT], *, connection_id: str | None = None
    ) -> list[_ModelT]:
        payload = self._client.request(
            f"resources/{path}", params={"connection_id": connection_id}
        )
        if isinstance(payload, list):
            items = payload
        elif isinstance(payload, dict):
            items = next(
                (payload[key] for key in self._ENVELOPE_KEYS if key in payload), []
            )
        else:
            items = []
        return [model.model_validate(item) for item in (items or [])]

    def list_storages(
        self, *, connection_id: str | None = None
    ) -> list[StorageResource]:
        """Discovers storage buckets/containers across the active connections.

        Args:
            connection_id: Filter to a single connection when given.
        """
        return self._list("storages", StorageResource, connection_id=connection_id)

    def list_repositories(
        self, *, connection_id: str | None = None
    ) -> list[RepositoryResource]:
        """Discovers container image repositories across the active connections.

        Args:
            connection_id: Filter to a single connection when given.
        """
        return self._list("repositories", RepositoryResource, connection_id=connection_id)

    def list_vm_pools(
        self, *, connection_id: str | None = None
    ) -> list[VMPoolResource]:
        """Discovers virtual machine compute scopes (one resource per
        connection scope, plus Solti-managed platform pools).

        Args:
            connection_id: Filter to a single connection when given.
        """
        return self._list(
            "virtual-machine-pools", VMPoolResource, connection_id=connection_id
        )
