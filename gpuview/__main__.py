"""Command line: `python -m gpuview table` or `python -m gpuview serve`."""

import argparse
import logging
import signal
import threading

from prometheus_client import CollectorRegistry, start_http_server

from .cluster import connect, read_view
from .exporter import GpuViewCollector
from .view import View


def format_table(view: View) -> str:
    rows = [("NODE", "PCI ADDRESS", "MODEL", "STATE", "VM")]
    for gpu in view.gpus:
        vm = f"{gpu.vm_namespace}/{gpu.vm}" if gpu.vm else "-"
        rows.append((gpu.node, gpu.pci_address, gpu.model, gpu.state, vm))
    widths = [max(len(row[i]) for row in rows) for i in range(len(rows[0]))]
    lines = [
        "  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip()
        for row in rows
    ]
    for vm in view.waiting_vms:
        lines.append(
            f"WAITING: {vm.vm_namespace}/{vm.vm} has {vm.received} of {vm.requested} GPUs"
        )
    for gpu in view.gpus:
        if gpu.unclaimed_companions:
            lines.append(
                f"IOMMU: {gpu.device} shares group {gpu.iommu_group} with unclaimed "
                + ", ".join(gpu.unclaimed_companions)
            )
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(prog="gpuview", description=__doc__)
    parser.add_argument("command", choices=["table", "serve"])
    parser.add_argument("--context", help="kubeconfig context to use")
    parser.add_argument("--port", type=int, default=9477)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    api = connect(args.context)
    if args.command == "table":
        print(format_table(read_view(api)))
        return

    registry = CollectorRegistry()
    registry.register(GpuViewCollector(lambda: read_view(api)))
    start_http_server(args.port, registry=registry)
    logging.info("serving metrics on :%s/metrics", args.port)
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    stop.wait()


if __name__ == "__main__":
    main()
