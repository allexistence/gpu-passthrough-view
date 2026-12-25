"""Turn the view into Prometheus metrics, refreshed on every scrape."""

import logging

from prometheus_client.core import GaugeMetricFamily

log = logging.getLogger("gpuview")

GPU_LABELS = [
    "device",
    "node",
    "pci_address",
    "model",
    "iommu_group",
    "state",
    "vm_namespace",
    "vm",
]


class GpuViewCollector:
    def __init__(self, read_view):
        """read_view is a function that returns a View."""
        self._read_view = read_view

    def describe(self):
        # Stops prometheus_client from calling the cluster at start-up.
        return []

    def collect(self):
        up = GaugeMetricFamily(
            "gpu_passthrough_up", "1 if the last read of the Kubernetes API worked."
        )
        try:
            view = self._read_view()
        except Exception as error:  # keep serving, and report the failure as a metric
            log.error("could not read the cluster: %s", error)
            up.add_metric([], 0)
            yield up
            return
        up.add_metric([], 1)
        yield up

        info = GaugeMetricFamily(
            "gpu_passthrough_gpu_info",
            "One series per NVIDIA GPU, with its state and the VM that holds it.",
            labels=GPU_LABELS,
        )
        companions = GaugeMetricFamily(
            "gpu_passthrough_iommu_unclaimed_companions",
            "Devices sharing a claimed GPU's IOMMU group that are not claimed.",
            labels=["device", "node", "pci_address", "iommu_group"],
        )
        for gpu in view.gpus:
            info.add_metric([getattr(gpu, label) for label in GPU_LABELS], 1)
            companions.add_metric(
                [gpu.device, gpu.node, gpu.pci_address, gpu.iommu_group],
                len(gpu.unclaimed_companions),
            )
        yield info
        yield companions

        waiting = GaugeMetricFamily(
            "gpu_passthrough_vm_waiting_gpus",
            "GPUs a started VM asked for but has not received.",
            labels=["vm_namespace", "vm"],
        )
        for vm in view.waiting_vms:
            waiting.add_metric([vm.vm_namespace, vm.vm], vm.requested - vm.received)
        yield waiting
