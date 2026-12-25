"""Pretend to be the DCGM exporter inside several VMs.

Each VM has its own path, for example /ai-team/train-01/metrics. As in real
life, the metrics do NOT say which VM they came from: Prometheus adds that when
it scrapes (see the scrape config in sim/monitoring.yaml).

dcgm-exporter 4.9.0 renamed its metrics and changed some units. One VM here uses
the new names so that the dashboard is tested against both.
"""

import math
import random
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MIB = 1024 * 1024

# gpus, model, typical utilisation %, temperature C, power W, memory used/total MiB
VMS = {
    "ai-team/train-01": dict(
        gpus=2,
        model="NVIDIA A100 80GB PCIe",
        util=91,
        temp=68,
        power=270,
        used=71000,
        total=81920,
        new_names=False,
    ),
    # Holds a GPU but does nothing with it.
    "ai-team/infer-01": dict(
        gpus=1,
        model="NVIDIA L4",
        util=0,
        temp=36,
        power=16,
        used=450,
        total=23034,
        new_names=False,
    ),
    # Running too hot, and on dcgm-exporter 4.9 or later.
    "render/render-01": dict(
        gpus=1,
        model="NVIDIA L4",
        util=78,
        temp=88,
        power=71,
        used=15000,
        total=23034,
        new_names=True,
    ),
    # render/workstation-01 is missing on purpose: no exporter in that VM.
}


def wobble(value, amount, seed):
    """Move a value gently over time so the graphs look alive."""
    wave = math.sin(time.time() / 60 + seed) * amount
    return max(0.0, value + wave + random.uniform(-amount, amount) / 4)


def render(vm_name):
    vm = VMS[vm_name]
    hostname = vm_name.split("/")[1]
    lines, seen = [], set()

    def add(name, labels, value):
        if name not in seen:
            seen.add(name)
            lines.append(f"# TYPE {name} gauge")
        lines.append(f"{name}{{{labels}}} {value:.4f}")

    # Prometheus wants all series of one metric together, so loop by metric first.
    metrics = {}
    for index in range(vm["gpus"]):
        busy = vm["util"] > 0
        util = min(100.0, wobble(vm["util"], 6, index)) if busy else 0.0
        temp = wobble(vm["temp"], 2, index)
        power = wobble(vm["power"], 5, index)
        used = min(vm["total"], wobble(vm["used"], 50, index))
        free = vm["total"] - used
        if vm["new_names"]:
            values = {
                "DCGM_FI_DEV_GPU_UTIL_RATIO": util / 100,
                "DCGM_FI_DEV_GPU_TEMP_CELSIUS": temp,
                "DCGM_FI_DEV_BOARD_POWER_WATTS": power,
                "DCGM_FI_DEV_FB_USED_BYTES": used * MIB,
                "DCGM_FI_DEV_FB_FREE_BYTES": free * MIB,
            }
        else:
            values = {
                "DCGM_FI_DEV_GPU_UTIL": util,
                "DCGM_FI_DEV_GPU_TEMP": temp,
                "DCGM_FI_DEV_POWER_USAGE": power,
                "DCGM_FI_DEV_FB_USED": used,
                "DCGM_FI_DEV_FB_FREE": free,
            }
        # The address inside the VM differs from the address on the host.
        labels = (
            f'gpu="{index}",UUID="GPU-fake-{hostname}-{index}",'
            f'pci_bus_id="00000000:{index + 8:02X}:00.0",device="nvidia{index}",'
            f'modelName="{vm["model"]}",Hostname="{hostname}"'
        )
        for name, value in values.items():
            metrics.setdefault(name, []).append((labels, value))
    for name, series in metrics.items():
        for labels, value in series:
            add(name, labels, value)
    return "\n".join(lines) + "\n"


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        vm_name = self.path.strip("/").removesuffix("/metrics")
        if vm_name not in VMS:
            self.send_error(404, "unknown VM")
            return
        body = render(vm_name).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; version=0.0.4")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print("fake DCGM exporter on :9400", flush=True)
    ThreadingHTTPServer(("", 9400), Handler).serve_forever()
