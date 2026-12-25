"""Run every dashboard query against Prometheus and compare it with the demo.

Usage: python scripts/check_dashboard.py http://localhost:9090
The expected values describe the made-up cluster in sim/cluster.yaml.
"""

import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

DASHBOARD = Path(__file__).parent.parent / "dashboards" / "gpu-passthrough-view.json"

EXPECTED_STATS = {
    "GPUs": 7,
    "In use by a VM": 5,
    "Free for a VM": 1,
    "Owned by the host": 1,
    "GPUs VMs are waiting for": 2,
    "Collector": 1,
}
EXPECTED_ROWS = {
    "Which VM has which GPU": 7,
    "Idle VMs holding a GPU": 1,
    "VMs with no GPU metrics": 1,
    "VMs waiting for a GPU": 1,
    "Unclaimed IOMMU neighbours": 1,
    "GPU use": 4,
    "GPU temperature": 4,
    "GPU memory used": 4,
    "GPU power": 4,
}


def query(prometheus, expression):
    for variable in ("$node", "$vm_namespace"):
        expression = expression.replace(variable, ".*")
    url = f"{prometheus}/api/v1/query?" + urllib.parse.urlencode({"query": expression})
    with urllib.request.urlopen(url, timeout=10) as response:
        return json.load(response)["data"]["result"]


def problems(prometheus):
    found = []
    for panel in json.loads(DASHBOARD.read_text())["panels"]:
        title = panel["title"]
        for index, target in enumerate(panel["targets"]):
            result = query(prometheus, target["expr"])
            if not result:
                found.append(f"{title} (query {target['refId']}): no data")
            elif title in EXPECTED_STATS:
                value = float(result[0]["value"][1])
                if value != EXPECTED_STATS[title]:
                    found.append(f"{title}: {value}, not {EXPECTED_STATS[title]}")
            elif index == 0 and len(result) != EXPECTED_ROWS[title]:
                found.append(f"{title}: {len(result)} rows, not {EXPECTED_ROWS[title]}")
    return found


def main():
    prometheus = sys.argv[1].rstrip("/")
    deadline = time.time() + 120  # Prometheus needs a few scrapes first
    while True:
        try:
            found = problems(prometheus)
        except OSError as error:
            found = [f"Prometheus did not answer: {error}"]
        if not found:
            print("All dashboard panels return the expected data.")
            return
        if time.time() > deadline:
            sys.exit("Problems found:\n- " + "\n- ".join(found))
        time.sleep(5)


if __name__ == "__main__":
    main()
