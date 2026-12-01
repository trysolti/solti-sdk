"""Typed contracts: pydantic models, string unions, aliases, and wire dumps."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from solti import (
    AzureCredentials,
    Connection,
    CreateJobRequest,
    CreateKeyResponse,
    CreateWorkflowRequest,
    Cronjob,
    GcpCredentials,
    GithubCredentials,
    GpuRequest,
    Job,
    JobDefinition,
    JobResources,
    Key,
    PatchCronjobRequest,
    R2Credentials,
    RepositoryResource,
    StorageResource,
    VMPoolResource,
    VolumeMount,
    Workflow,
    WorkflowNode,
)
from solti.types import (
    CloudProvider,
    ConnectionType,
    KeyRole,
    MacroRegion,
    ResourcePlatform,
    TerminalStatus,
    VmStatus,
    WorkflowStatus,
    WorkloadStatus,
)


class TestStringUnions:
    def test_union_members_are_exact_wire_values(self) -> None:
        # WorkloadStatus (scheduler spec: queued -> booting -> running -> terminal)
        assert set(WorkloadStatus.__args__) == {  # type: ignore[attr-defined]
            "queued", "booting", "running", "succeeded", "failed", "cancelled",
        }
        assert set(TerminalStatus.__args__) == {"succeeded", "failed", "cancelled"}  # type: ignore[attr-defined]
        # VmStatus — strictly monotonic lifecycle (scheduler spec)
        assert set(VmStatus.__args__) == {  # type: ignore[attr-defined]
            "nonassigned", "provisioning", "provisioned", "terminating", "terminated", "error",
        }
        assert set(CloudProvider.__args__) == {"aws", "gcp", "azure"}  # type: ignore[attr-defined]
        assert set(ConnectionType.__args__) == {  # type: ignore[attr-defined]
            "aws", "gcp", "azure", "r2", "github",
        }
        assert set(KeyRole.__args__) == {"admin", "developer", "viewer"}  # type: ignore[attr-defined]
        assert set(MacroRegion.__args__) == {  # type: ignore[attr-defined]
            "americas", "europe", "apac", "africa", "middle-east",
        }
        # WorkflowStatus — running until every node job is terminal
        assert set(WorkflowStatus.__args__) == {  # type: ignore[attr-defined]
            "running", "succeeded", "failed", "cancelled",
        }

    def test_literal_rejects_unknown_values(self) -> None:
        with pytest.raises(ValidationError):
            Job.model_validate({"id": "j1", "name": "n", "status": "queued-ish"})
        with pytest.raises(ValidationError):
            Key.model_validate({"name": "ci", "role": "editor"})
        with pytest.raises(ValidationError):
            Connection.model_validate({"name": "c", "type": "s3-compatible"})
        with pytest.raises(ValidationError):
            Job.model_validate({"id": "j1", "vm_status": "assigned"})


class TestCreateJobRequest:
    def test_camel_case_wire_dump_excludes_none(self) -> None:
        request = CreateJobRequest(
            image="pytorch/pytorch:2.2.1",
            name_prefix="train-epoch-",
            max_retries=3,
            volumes={
                "datasets": VolumeMount(
                    bucket="ml-artifacts", mount_path="/mnt/s3", prefix="ckpts"
                )
            },
            resources=JobResources(cpu=8, memory="32Gi", gpu=GpuRequest(vram="24Gi")),
        )
        dump = request.model_dump(by_alias=True, exclude_none=True)
        assert dump["namePrefix"] == "train-epoch-"
        assert dump["maxRetries"] == 3
        assert dump["volumes"]["datasets"]["mountPath"] == "/mnt/s3"
        assert dump["resources"]["gpu"] == {"vram": "24Gi"}
        assert "name" not in dump

    def test_timeout_duration_string(self) -> None:
        # Change 119: `timeout` is a Kubernetes-style duration string sent
        # verbatim on the wire; omitted stays absent (unlimited, T-2).
        bounded = CreateJobRequest(image="i", timeout="1h30m")
        assert bounded.model_dump(by_alias=True, exclude_none=True)["timeout"] == "1h30m"
        assert (
            "timeout"
            not in CreateJobRequest(image="i").model_dump(by_alias=True, exclude_none=True)
        )

    def test_job_definition_timeout_inherited_by_spawns(self) -> None:
        # Change 119 T-4: the cronjob template carries `timeout`; every spawn
        # inherits it.
        template = JobDefinition(image="i", timeout="90s")
        assert template.model_dump(by_alias=True, exclude_none=True)["timeout"] == "90s"

    def test_cpu_accepts_fractional_api_values(self) -> None:
        # API stores resources as JSON map[string]any — fractional cpu (0.5) is
        # valid on both the request and response side (change 073 item 21).
        fractional = JobResources(cpu=0.5)
        assert fractional.cpu == 0.5
        assert fractional.model_dump(exclude_none=True) == {"cpu": 0.5}
        whole = JobResources(cpu=1)
        assert whole.cpu == 1
        assert whole.model_dump(exclude_none=True) == {"cpu": 1}
        # API-shaped response payloads parse through JobDefinition (extra=allow).
        definition = JobDefinition.model_validate(
            {"image": "alpine:latest", "resources": {"cpu": 0.5, "memory": "4Gi"}}
        )
        assert definition.resources is not None
        assert definition.resources.cpu == 0.5

    def test_gpu_shorthand_string_passes_through(self) -> None:
        request = CreateJobRequest(
            image="alpine:latest", resources={"gpu": "24Gi"}
        )
        dump = request.model_dump(by_alias=True, exclude_none=True)
        assert dump["resources"]["gpu"] == "24Gi"

    def test_gpu_nested_with_model_and_count(self) -> None:
        request = CreateJobRequest(
            image="alpine:latest",
            resources=JobResources(gpu=GpuRequest(model="a100", count=4)),
        )
        dump = request.model_dump(by_alias=True, exclude_none=True)
        assert dump["resources"]["gpu"] == {"model": "a100", "count": 4}

    def test_storage_integer_and_quantity_string_pass_through(self) -> None:
        # change 100: boot/root disk override — integer GiB or Gi/Mi quantity
        # string; omitted ⇒ provider default (AWS 8 GiB, GCP 10 GB, Azure 30 GB).
        shorthand = CreateJobRequest(
            image="alpine:latest", resources={"storage": "102400Mi"}
        )
        dump = shorthand.model_dump(by_alias=True, exclude_none=True)
        assert dump["resources"]["storage"] == "102400Mi"
        typed = CreateJobRequest(
            image="alpine:latest", resources=JobResources(storage=100)
        )
        assert typed.model_dump(exclude_none=True)["resources"] == {"storage": 100}
        # Cronjob/workflow job templates reuse JobResources — storage survives
        # JobDefinition validation (api parity, change 100 §3).
        definition = JobDefinition.model_validate(
            {"image": "alpine:latest", "resources": {"storage": "100Gi"}}
        )
        assert definition.resources is not None
        assert definition.resources.storage == "100Gi"

    def test_cloud_accepts_provider_union(self) -> None:
        single = CreateJobRequest(image="i", cloud="aws")
        multi = CreateJobRequest(image="i", cloud=["aws", "gcp"])
        assert single.model_dump(by_alias=True)["cloud"] == "aws"
        assert multi.model_dump(by_alias=True)["cloud"] == ["aws", "gcp"]
        with pytest.raises(ValidationError):
            CreateJobRequest(image="i", cloud=["aws", "hetzner"])

    def test_run_after_datetime_serializes_to_rfc3339_utc(self) -> None:
        utc = CreateJobRequest(
            image="i", run_after=datetime(2026, 11, 25, 2, 0, tzinfo=timezone.utc)
        )
        dump = utc.model_dump(by_alias=True, exclude_none=True)
        assert dump["runAfter"] == "2026-11-25T02:00:00Z"
        offset = CreateJobRequest(
            image="i",
            run_after=datetime(2026, 11, 25, 11, 0, tzinfo=timezone(timedelta(hours=9))),
        )
        # Aware datetimes normalize to RFC 3339 UTC regardless of input offset.
        assert offset.model_dump(by_alias=True, exclude_none=True)["runAfter"] == (
            "2026-11-25T02:00:00Z"
        )

    def test_run_after_iso_string_passes_through_and_none_is_absent(self) -> None:
        string = CreateJobRequest(image="i", run_after="2026-11-25T02:00:00Z")
        dump = string.model_dump(by_alias=True, exclude_none=True)
        assert dump["runAfter"] == "2026-11-25T02:00:00Z"
        assert "runAfter" not in CreateJobRequest(image="i").model_dump(
            by_alias=True, exclude_none=True
        )

    def test_run_after_naive_datetime_passes_through_unzoned(self) -> None:
        # No client-side timezone guessing (change 090 A-1: the API 422s naive datetimes).
        naive = CreateJobRequest(image="i", run_after=datetime(2026, 11, 25, 2, 0))
        dump = naive.model_dump(by_alias=True, exclude_none=True)
        assert dump["runAfter"] == "2026-11-25T02:00:00"

    def test_population_by_name_and_alias(self) -> None:
        by_alias = CreateJobRequest.model_validate(
            {"image": "i", "namePrefix": "p", "maxRetries": 2}
        )
        by_name = CreateJobRequest.model_validate(
            {"image": "i", "name_prefix": "p", "max_retries": 2}
        )
        assert by_alias.name_prefix == by_name.name_prefix == "p"
        assert by_alias.max_retries == by_name.max_retries == 2

    def test_unknown_fields_rejected(self) -> None:
        with pytest.raises(ValidationError):
            CreateJobRequest.model_validate({"image": "i", "namePrefixx": "p"})


class TestJobResponse:
    def test_create_response_job_id_normalized_to_id(self) -> None:
        job = Job.model_validate(
            {"job_id": "job-1", "name": "n", "status": "queued", "vm_status": "nonassigned"}
        )
        assert job.id == "job-1"
        assert job.vm_status == "nonassigned"

    def test_snake_case_response_fields(self) -> None:
        job = Job.model_validate(
            {
                "id": "j1",
                "name": "n",
                "status": "succeeded",
                "estimated_cost": 0.42,
                "actual_cost": 1.23,
                "exit_code": 0,
                "oom_killed": False,
                "created_at": "2026-01-01T00:00:00Z",
            }
        )
        assert job.estimated_cost == 0.42
        assert job.actual_cost == 1.23
        assert job.exit_code == 0
        assert job.oom_killed is False

    def test_run_after_surface_in_response(self) -> None:
        scheduled = Job.model_validate(
            {"id": "j1", "name": "n", "status": "queued", "run_after": "2026-11-25T02:00:00Z"}
        )
        assert scheduled.run_after == "2026-11-25T02:00:00Z"
        immediate = Job.model_validate({"id": "j1", "name": "n", "status": "queued"})
        assert immediate.run_after is None  # absent = starts immediately

    def test_unknown_api_fields_are_preserved(self) -> None:
        job = Job.model_validate({"id": "j1", "brand_new_field": {"a": 1}})
        assert job.brand_new_field == {"a": 1}  # type: ignore[attr-defined]


class TestWorkflowModels:
    def test_create_workflow_wire_dump(self) -> None:
        templates = [
            {"name": "a", "job": {"image": "alpine:latest", "command": ["echo", "hi"]}},
            {"name": "b", "job": {"image": "alpine:latest"}, "dependencies": ["a"]},
        ]
        request = CreateWorkflowRequest(templates=templates, name_prefix="dag")
        dump = request.model_dump(by_alias=True, exclude_none=True)
        assert dump == {
            "templates": templates,
            "namePrefix": "dag",  # camelCase wire key
        }
        named = CreateWorkflowRequest(templates=templates, name="dag-1")
        assert named.model_dump(by_alias=True, exclude_none=True) == {
            "templates": templates,
            "name": "dag-1",
        }

    def test_workflow_create_response_workflow_id_normalized_to_id(self) -> None:
        workflow = Workflow.model_validate(
            {
                "workflow_id": "wf-1",
                "name": "dag-x7k9",
                "status": "running",
                "nodes": {"dag-x7k9--a": {"job_id": "j1", "name": "dag-x7k9--a"}},
            }
        )
        assert workflow.id == "wf-1"
        assert isinstance(workflow.nodes, dict)
        assert workflow.nodes["dag-x7k9--a"] == {"job_id": "j1", "name": "dag-x7k9--a"}

    def test_workflow_detail_nodes_snake_case(self) -> None:
        workflow = Workflow.model_validate(
            {
                "id": "wf-1",
                "name": "dag",
                "status": "failed",
                "error_message": "node 'b' failed",
                "node_count": 2,
                "nodes": [
                    {
                        "job_id": "j1",
                        "name": "dag--a",
                        "status": "succeeded",
                        "vm_status": "terminated",
                        "estimated_cost": 0.5,
                        "actual_cost": 0.7,
                        "ondemand_cost": 1.25,
                    },
                    {
                        "job_id": "j2",
                        "name": "dag--b",
                        "status": "failed",
                        "error_message": "exit code 1",
                    },
                ],
                "estimated_cost": 0.75,
                "actual_cost": 0.7,
                "ondemand_cost": 1.25,
            }
        )
        assert isinstance(workflow.nodes, list)
        assert workflow.nodes[0].vm_status == "terminated"
        assert workflow.nodes[1].error_message == "exit code 1"
        assert workflow.nodes[1].actual_cost is None
        assert workflow.estimated_cost == 0.75
        assert workflow.error_message == "node 'b' failed"

    def test_workflow_node_status_literal_rejects_unknown_values(self) -> None:
        with pytest.raises(ValidationError):
            WorkflowNode.model_validate({"job_id": "j1", "name": "n", "status": "queued-ish"})

    def test_workflow_unknown_api_fields_are_preserved(self) -> None:
        workflow = Workflow.model_validate({"id": "wf-1", "brand_new_field": {"a": 1}})
        assert workflow.brand_new_field == {"a": 1}  # type: ignore[attr-defined]


class TestResourceModels:
    """Resource-discovery rows (api spec §3.5, `surfaces/resources/models.py`)."""

    def test_resource_platform_union_members_are_exact_wire_values(self) -> None:
        assert set(ResourcePlatform.__args__) == {  # type: ignore[attr-defined]
            "aws", "gcp", "azure", "r2", "github", "docker",
        }

    def test_resource_literal_rejects_unknown_values(self) -> None:
        with pytest.raises(ValidationError):
            StorageResource.model_validate(
                {
                    "type": "storage", "id": "s3:bucket", "name": "bucket",
                    "connection_id": "c1", "connection_type": "s3-compatible",
                    "platform": "aws",
                }
            )
        with pytest.raises(ValidationError):
            VMPoolResource.model_validate(
                {
                    "type": "vm-pool", "id": "aws:account:1", "name": "pool",
                    "connection_id": "c1", "connection_type": "aws",
                    "platform": "onprem",
                }
            )

    def test_discriminated_rows_keep_type_and_preserve_unknown_fields(self) -> None:
        row = {
            "type": "storage", "id": "aws:bucket", "name": "bucket",
            "connection_id": "c1", "connection_type": "aws", "platform": "aws",
            "provider_scope": "123456789012",
        }
        storage = StorageResource.model_validate(row)
        assert storage.type == "storage"
        assert storage.metadata == {}
        assert storage.model_extra["provider_scope"] == "123456789012"
        repo = RepositoryResource.model_validate({**row, "type": "repository"})
        assert repo.type == "repository"
        pool = VMPoolResource.model_validate({**row, "type": "vm-pool"})
        assert pool.type == "vm-pool"

    def test_legacy_row_without_type_fills_endpoint_kind_and_keeps_optional_fields_none(
        self) -> None:
        """Preview vm-pools rows (pre-uniform shape) parse without raising."""
        pool = VMPoolResource.model_validate(
            {"provider": "gcp", "providerScope": "platform", "name": "Solti Managed Compute (GCP)",
             "regions": [], "maxConcurrentVms": 12}
        )
        assert pool.type == "vm-pool"
        assert pool.id is None and pool.connection_type is None
        assert pool.model_extra["providerScope"] == "platform"


class TestConnectionModels:
    def test_provider_credential_models(self) -> None:
        assert GcpCredentials(gcp_project_id="p").gcp_project_id == "p"
        assert GithubCredentials(access_token="t").access_token == "t"
        assert AzureCredentials(
            client_id="c", client_secret="s", subscription_id="sub", tenant_id="t"
        ).subscription_id == "sub"
        assert R2Credentials(
            account_id="a", access_key_id="k", secret_access_key="s"
        ).account_id == "a"
        with pytest.raises(ValidationError):
            GcpCredentials()  # missing gcp_project_id

    def test_connection_response_preserves_extra_fields(self) -> None:
        conn = Connection.model_validate(
            {"name": "s3", "type": "aws", "created_at": "2026-01-01T00:00:00Z"}
        )
        assert conn.type == "aws"
        assert conn.created_at == "2026-01-01T00:00:00Z"


class TestCronjobModels:
    def test_create_cronjob_wire_dump(self) -> None:
        from solti import CreateCronjobRequest

        request = CreateCronjobRequest(
            name="nightly-backup",
            cron_spec="0 2 * * *",
            job_definition={"image": "alpine:latest", "command": ["echo", "backup"]},
        )
        dump = request.model_dump(exclude_none=True)
        assert dump == {
            "name": "nightly-backup",
            "cron_spec": "0 2 * * *",
            "job_definition": {"image": "alpine:latest", "command": ["echo", "backup"]},
        }

    def test_patch_cronjob_partial_dump(self) -> None:
        request = PatchCronjobRequest(is_active=False)
        assert request.model_dump(exclude_none=True) == {"is_active": False}
        request = PatchCronjobRequest(
            cron_spec="0 3 * * *",
            job_definition=JobDefinition(image="python:3.13-slim", max_retries=1),
        )
        dump = request.model_dump(exclude_none=True)
        assert dump["cron_spec"] == "0 3 * * *"
        assert dump["job_definition"]["max_retries"] == 1  # cronjob wire keys are snake_case
        assert "is_active" not in dump

    def test_cronjob_response(self) -> None:
        cron = Cronjob.model_validate(
            {
                "id": "c1",
                "name": "nightly",
                "cron_spec": "0 2 * * *",
                "is_active": True,
                "last_triggered_at": "2026-01-01T02:00:00Z",
                "job_definition": {"image": "alpine:latest"},
            }
        )
        assert cron.cron_spec == "0 2 * * *"
        assert cron.is_active is True
        assert cron.job_definition is not None and cron.job_definition.image == "alpine:latest"


class TestKeyModels:
    def test_create_key_response_token_variants(self) -> None:
        assert CreateKeyResponse.model_validate(
            {"name": "ci", "api_key": "pat_123"}
        ).api_key == "pat_123"
        assert CreateKeyResponse.model_validate({"name": "ci", "token": "pat_456"}).token == (
            "pat_456"
        )

    def test_key_response(self) -> None:
        key = Key.model_validate({"name": "ci", "role": "viewer"})
        assert key.role == "viewer"


class TestVolumeMount:
    def test_alias_round_trip(self) -> None:
        mount = VolumeMount.model_validate(
            {"bucket": "b", "mountPath": "/mnt/x", "connection": "c"}
        )
        assert mount.mount_path == "/mnt/x"
        assert mount.model_dump(by_alias=True)["mountPath"] == "/mnt/x"
        with pytest.raises(ValidationError):
            VolumeMount.model_validate({"bucket": "b"})  # mountPath required
