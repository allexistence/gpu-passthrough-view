"""Tests against the same made-up cluster that the demo uses."""

import copy
from pathlib import Path

import pytest
import yaml
from prometheus_client import CollectorRegistry, generate_latest

from gpuview.__main__ import format_table
from gpuview.exporter import GpuViewCollector
from gpuview.view import build_view, model_name

CLUSTER = Path(__file__).parent.parent / "sim" / "cluster.yaml"


@pytest.fixture
def cluster():
    objects = {"PCIDevice": [], "PCIDeviceClaim": []}
    objects |= {"VirtualMachine": [], "VirtualMachineInstance": [], "Namespace": []}
    for document in yaml.safe_load_all(CLUSTER.read_text()):
        objects[document["kind"]].append(document)
    return objects


def view_of(cluster):
    return build_view(
        cluster["PCIDevice"],
        cluster["PCIDeviceClaim"],
        cluster["VirtualMachine"],
        cluster["VirtualMachineInstance"],
    )


def gpu(view, device):
    return next(gpu for gpu in view.gpus if gpu.device == device)


def find(cluster, kind, name):
    return next(obj for obj in cluster[kind] if obj["metadata"]["name"] == name)


def test_only_nvidia_gpus_are_listed(cluster):
    view = view_of(cluster)
    assert len(view.gpus) == 7
    devices = {gpu.device for gpu in view.gpus}
    assert "gpu-node-1-000003000" not in devices  # ASPEED display chip
    assert "gpu-node-2-0000b2001" not in devices  # audio function


def test_annotation_wins_over_the_vm_spec(cluster):
    """infer-01 asks for the GPU at b1 but received the one at 31."""
    view = view_of(cluster)
    assert gpu(view, "gpu-node-2-000031000").vm == "infer-01"
    assert gpu(view, "gpu-node-2-0000b1000").vm == "render-01"


def test_states(cluster):
    view = view_of(cluster)
    assert gpu(view, "gpu-node-1-000017000").state == "assigned"
    assert gpu(view, "gpu-node-1-0000ca000").state == "available"
    assert gpu(view, "gpu-node-2-00004b000").state == "host"
    claim = find(cluster, "PCIDeviceClaim", "gpu-node-1-0000ca000")
    claim["status"]["passthroughEnabled"] = False
    assert gpu(view_of(cluster), "gpu-node-1-0000ca000").state == "preparing"


def test_stopped_vm_does_not_hold_its_gpu(cluster):
    stopped = copy.deepcopy(cluster)
    stopped["VirtualMachineInstance"] = [
        vmi
        for vmi in stopped["VirtualMachineInstance"]
        if vmi["metadata"]["name"] != "infer-01"
    ]
    assert gpu(view_of(stopped), "gpu-node-2-000031000").state == "available"

    find(cluster, "VirtualMachineInstance", "infer-01")["status"]["phase"] = "Failed"
    assert gpu(view_of(cluster), "gpu-node-2-000031000").state == "available"


def test_waiting_vm(cluster):
    (waiting,) = view_of(cluster).waiting_vms
    assert (waiting.vm, waiting.requested, waiting.received) == ("train-02", 2, 0)


def test_unclaimed_iommu_companion(cluster):
    view = view_of(cluster)
    affected = [gpu for gpu in view.gpus if gpu.unclaimed_companions]
    assert [gpu.vm for gpu in affected] == ["workstation-01"]
    assert affected[0].unclaimed_companions == ["gpu-node-2-0000b2001"]


@pytest.mark.parametrize("annotation", ["not json", "[]", "{}", '{"hostdevices":null}'])
def test_bad_annotation_is_ignored(cluster, annotation):
    vm = find(cluster, "VirtualMachine", "infer-01")
    vm["metadata"]["annotations"]["harvesterhci.io/deviceAllocationDetails"] = annotation
    view = view_of(cluster)
    assert gpu(view, "gpu-node-2-000031000").state == "available"
    assert "infer-01" in {vm.vm for vm in view.waiting_vms}


def test_model_name_without_brackets():
    status = {"description": "3D controller: NVIDIA Device abcd", "resourceName": "x/y"}
    assert model_name(status) == "x/y"


def test_empty_cluster():
    view = build_view([], [], [], [])
    assert view.gpus == [] and view.waiting_vms == []


def scrape(read_view):
    registry = CollectorRegistry()
    registry.register(GpuViewCollector(read_view))
    return generate_latest(registry).decode()


def test_metrics(cluster):
    text = scrape(lambda: view_of(cluster))
    assert "gpu_passthrough_up 1.0" in text
    assert text.count("gpu_passthrough_gpu_info{") == 7
    assert 'gpu_passthrough_vm_waiting_gpus{vm="train-02",vm_namespace="ai-team"} 2.0' in text


def test_metrics_when_the_cluster_cannot_be_read():
    def broken():
        raise RuntimeError("no connection")

    text = scrape(broken)
    assert "gpu_passthrough_up 0.0" in text
    assert "gpu_passthrough_gpu_info{" not in text


def test_table(cluster):
    text = format_table(view_of(cluster))
    assert "WAITING: ai-team/train-02 has 0 of 2 GPUs" in text
    assert "IOMMU: gpu-node-2-0000b2000" in text
