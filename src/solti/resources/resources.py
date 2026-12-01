"""Resources namespace: cloud resource discovery across connections (api spec
§3.5 — `GET /1/resources/storages|repositories|virtual-machine-pools`).

Partial-failure semantics: a failing connection (invalid credentials,
permission denied) is skipped without failing the request. Every resource
row shares the same shape and is discriminated by its `type` wire value
(`storage` | `repository` | `vm-pool`); provider-specific extras (e.g.
`provider_scope`) are preserved verbatim via `extra="allow"`.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from .._client import SoltiClient
from ..types import ResourcePlatform


class StorageResource(BaseModel):
    """Storage bucket or container (AWS S3, GCP GCS, Azure Blob, Cloudflare R2)."""

    model_config = ConfigDict(extra="allow")

    type: Literal["storage"] = "storage"
    id: str
    name: str
    connection_id: str
    connection_type: ResourcePlatform
    platform: ResourcePlatform
    metadata: dict[str, Any] = Field(default_factory=dict)


class RepositoryResource(BaseModel):
    """Container image repository (AWS ECR, GCP Artifact Registry, Azure CR,
    GHCR, Docker Registry)."""

    model_config = ConfigDict(extra="allow")

    type: Literal["repository"] = "repository"
    id: str
    name: str
    connection_id: str
    connection_type: ResourcePlatform
    platform: ResourcePlatform
    metadata: dict[str, Any] = Field(default_factory=dict)


class VMPoolResource(BaseModel):
    """Virtual machine compute scope (one per connection scope, plus
    Solti-managed platform pools)."""

    model_config = ConfigDict(extra="allow")

    type: Literal["vm-pool"] = "vm-pool"
    id: str
    name: str
    connection_id: str
    connection_type: ResourcePlatform
    platform: ResourcePlatform
    metadata: dict[str, Any] = Field(default_factory=dict)


#: A discovered resource row — discriminated on the `type` wire value.
Resource = Annotated[
    StorageResource | RepositoryResource | VMPoolResource,
    Field(discriminator="type"),
]

_RESOURCE_ADAPTER = TypeAdapter(Resource)

# The envelope key differs per endpoint (`storages` / `repositories` /
# `virtual_machine_pools`); decoded generically like the Go SDK.
_ENVELOPE_KEYS = ("storages", "repositories", "virtual_machine_pools")


class ResourcesResource:
    """`/1/resources` — discover cloud resources across the project's
    connections (viewer role or higher)."""

    def __init__(self, client: SoltiClient) -> None:
        self._client = client

    def _list(
        self, path: str, *, connection_id: str | None = None
    ) -> list[StorageResource | RepositoryResource | VMPoolResource]:
        payload = self._client.request(
            f"resources/{path}", params={"connection_id": connection_id}
        )
        if isinstance(payload, list):
            items = payload
        elif isinstance(payload, dict):
            items = next(
                (payload[key] for key in _ENVELOPE_KEYS if key in payload), []
            )
        else:
            items = []
        return [_RESOURCE_ADAPTER.validate_python(item) for item in (items or [])]

    def list_storages(
        self, *, connection_id: str | None = None
    ) -> list[StorageResource]:
        """Discovers storage buckets/containers across the active connections.

        Args:
            connection_id: Filter to a single connection when given.
        """
        items = self._list("storages", connection_id=connection_id)
        return [item for item in items if isinstance(item, StorageResource)]

    def list_repositories(
        self, *, connection_id: str | None = None
    ) -> list[RepositoryResource]:
        """Discovers container image repositories across the active connections.

        Args:
            connection_id: Filter to a single connection when given.
        """
        items = self._list("repositories", connection_id=connection_id)
        return [item for item in items if isinstance(item, RepositoryResource)]

    def list_vm_pools(
        self, *, connection_id: str | None = None
    ) -> list[VMPoolResource]:
        """Discovers virtual machine compute scopes (one resource per
        connection scope, plus Solti-managed platform pools).

        Args:
            connection_id: Filter to a single connection when given.
        """
        items = self._list("virtual-machine-pools", connection_id=connection_id)
        return [item for item in items if isinstance(item, VMPoolResource)]
