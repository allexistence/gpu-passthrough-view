"""Join Harvester PCI records with KubeVirt VMs.

This file has no network calls. It takes plain Kubernetes objects (dicts) and
returns plain Python objects, so every rule here can be unit tested.
"""

import json
import re
from dataclasses import dataclass, field

# Harvester writes the devices a running VM really received into this annotation.
# The device name in the VM spec is only a request: Kubernetes allocates by
# resource name, so the VM may get a different GPU of the same model.
ALLOCATION_ANNOTATION = "harvesterhci.io/deviceAllocationDetails"

NVIDIA_VENDOR_ID = "10de"
DISPLAY_CLASS_PREFIX = "03"  # 0300 = VGA controller, 0302 = 3D controller
BRIDGE_CLASS_PREFIX = "06"  # bridges can share an IOMMU group harmlessly
FINISHED_PHASES = {"Succeeded", "Failed"}

# States a GPU can be in.
HOST = "host"  # no claim: the host still owns it
PREPARING = "preparing"  # claimed, but passthrough is not enabled yet
AVAILABLE = "available"  # ready for a VM, and no VM has it
ASSIGNED = "assigned"  # a VM has it


@dataclass
class Gpu:
    device: str
    node: str
    pci_address: str
    model: str
    iommu_group: str
    state: str
    vm_namespace: str = ""
    vm: str = ""
    # Other devices in the same IOMMU group that are not claimed for passthrough.
    unclaimed_companions: list[str] = field(default_factory=list)


@dataclass
class WaitingVm:
    """A VM that has been started but has not received all the GPUs it asked for."""

    vm_namespace: str
    vm: str
    requested: int
    received: int


@dataclass
class View:
    gpus: list[Gpu]
    waiting_vms: list[WaitingVm]


def is_gpu(device: dict) -> bool:
    status = device.get("status") or {}
    vendor = (status.get("vendorId") or "").lower()
    class_id = status.get("classId") or ""
    return vendor == NVIDIA_VENDOR_ID and class_id.startswith(DISPLAY_CLASS_PREFIX)


def model_name(status: dict) -> str:
    """'3D controller: NVIDIA Corporation AD104GL [L4]' -> 'L4'"""
    description = status.get("description") or ""
    match = re.search(r"\[([^\]]+)\]\s*$", description)
    if match:
        return match.group(1)
    return status.get("resourceName") or description or "unknown"


def allocated_devices(vm: dict) -> list[str]:
    """Names of the PCIDevices Harvester says this VM really received."""
    raw = (vm["metadata"].get("annotations") or {}).get(ALLOCATION_ANNOTATION)
    if not raw:
        return []
    try:
        details = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(details, dict):
        return []
    names = []
    for kind in ("hostdevices", "gpus"):
        for devices in (details.get(kind) or {}).values():
            names.extend(devices or [])
    return names


def requested_resources(vmi: dict) -> list[str]:
    """Resource names requested by a VM, such as 'nvidia.com/AD104GL_L4'."""
    devices = ((vmi.get("spec") or {}).get("domain") or {}).get("devices") or {}
    requests = (devices.get("hostDevices") or []) + (devices.get("gpus") or [])
    return [request.get("deviceName", "") for request in requests]


def _key(obj: dict) -> tuple[str, str]:
    return obj["metadata"].get("namespace", ""), obj["metadata"]["name"]


def build_view(pci_devices, claims, vms, vmis) -> View:
    """Join the four Kubernetes lists into one view of GPUs and VMs."""
    claims_by_name = {claim["metadata"]["name"]: claim for claim in claims}
    active_vmis = {
        _key(vmi): vmi
        for vmi in vmis
        if (vmi.get("status") or {}).get("phase") not in FINISHED_PHASES
    }

    # Which VM really holds each device. Only started VMs count, because an old
    # annotation on a stopped VM does not hold a GPU.
    owner_of = {}
    for vm in vms:
        if _key(vm) in active_vmis:
            for device_name in allocated_devices(vm):
                owner_of[device_name] = _key(vm)

    # Devices in one IOMMU group must be passed through together.
    by_iommu_group = {}
    for device in pci_devices:
        status = device.get("status") or {}
        if status.get("iommuGroup"):
            group = (status.get("nodeName"), status["iommuGroup"])
            by_iommu_group.setdefault(group, []).append(device)

    gpus = []
    gpu_resource_names = set()
    for device in filter(is_gpu, pci_devices):
        name = device["metadata"]["name"]
        status = device["status"]
        gpu_resource_names.add(status.get("resourceName"))
        claim = claims_by_name.get(name)
        vm_namespace, vm = owner_of.get(name, ("", ""))

        if vm:
            state = ASSIGNED
        elif claim is None:
            state = HOST
        elif (claim.get("status") or {}).get("passthroughEnabled"):
            state = AVAILABLE
        else:
            state = PREPARING

        companions = []
        if claim is not None:
            group = (status.get("nodeName"), status.get("iommuGroup"))
            for other in by_iommu_group.get(group, []):
                other_name = other["metadata"]["name"]
                other_class = (other.get("status") or {}).get("classId") or ""
                if (
                    other_name != name
                    and other_name not in claims_by_name
                    and not other_class.startswith(BRIDGE_CLASS_PREFIX)
                ):
                    companions.append(other_name)

        gpus.append(
            Gpu(
                device=name,
                node=status.get("nodeName") or "",
                pci_address=status.get("address") or "",
                model=model_name(status),
                iommu_group=status.get("iommuGroup") or "",
                state=state,
                vm_namespace=vm_namespace,
                vm=vm,
                unclaimed_companions=companions,
            )
        )

    received = {}
    for gpu in gpus:
        if gpu.vm:
            owner = (gpu.vm_namespace, gpu.vm)
            received[owner] = received.get(owner, 0) + 1

    waiting = []
    for owner, vmi in active_vmis.items():
        requested = sum(r in gpu_resource_names for r in requested_resources(vmi))
        if requested > received.get(owner, 0):
            waiting.append(WaitingVm(*owner, requested, received.get(owner, 0)))

    gpus.sort(key=lambda gpu: (gpu.node, gpu.pci_address))
    waiting.sort(key=lambda vm: (vm.vm_namespace, vm.vm))
    return View(gpus, waiting)
