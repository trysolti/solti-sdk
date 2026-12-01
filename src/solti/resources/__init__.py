"""Resource namespaces on `SoltiClient` (jobs, connections, cronjobs, keys,
workflows, resources)."""

from .resources import (
    RepositoryResource,
    ResourcesResource,
    StorageResource,
    VMPoolResource,
)

__all__ = [
    "RepositoryResource",
    "ResourcesResource",
    "StorageResource",
    "VMPoolResource",
]
