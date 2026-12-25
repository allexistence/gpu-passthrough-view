# File responsibilities

What each file does, and which files to change together. For how the parts fit, see [ARCHITECTURE.md](ARCHITECTURE.md).

## Exporter: `gpuview/`

| File | Responsibility |
|---|---|
| `view.py` | All the rules: what counts as a GPU, who holds it, its state, which VMs are waiting, and IOMMU companions. No network calls. Start here. |
| `cluster.py` | Connects to Kubernetes, lists the four resource types, and passes them to `view.py`. |
| `exporter.py` | Turns the result into Prometheus metrics on every scrape. |
| `__main__.py` | The `table` and `serve` commands, and the layout of the terminal table. |
| `__init__.py` | Package description and version number. |

## Dashboard: `dashboards/`

| File | Responsibility |
|---|---|
| `gpu-passthrough-view.json` | The Grafana dashboard. Its queries join the exporter's metrics with the DCGM metrics. |

## Real clusters: `deploy/`

| File | Responsibility |
|---|---|
| `exporter.yaml` | Namespace, service account, list-only permissions, Deployment and Service. The demo uses it too. |
| `servicemonitor.yaml` | Tells the Prometheus Operator to scrape the exporter every 30 seconds. Not used by the demo. |

## Demo only: `sim/`

Never apply these to a real cluster.

| File | Responsibility |
|---|---|
| `kind.yaml` | The kind cluster, with ports 3000 and 9090 open on your machine only. |
| `crds.yaml` | Simplified copies of the Harvester and KubeVirt resource definitions. |
| `cluster.yaml` | The made-up GPUs, claims and VMs. The unit tests use it too. |
| `fake_dcgm.py` | Made-up GPU metrics, with one path per VM. |
| `prometheus.yml` | What the demo Prometheus scrapes, including the `vm_namespace` and `vm` labels. |
| `monitoring.yaml` | Runs the fake DCGM server, Prometheus and Grafana. |

## Tests and checks

| File | Responsibility |
|---|---|
| `tests/test_view.py` | Unit tests for the rules, metrics and table. No cluster needed. |
| `scripts/check_dashboard.py` | Runs every dashboard query against the running demo and compares the results with expected values. |
| `.github/workflows/ci.yaml` | On each pull request and push to `main`, runs the unit tests and the full demo. |

## Build and settings

| File | Responsibility |
|---|---|
| `Makefile` | The `demo`, `table`, `check`, `test` and `clean` commands. |
| `Dockerfile` | One image for both the exporter and the fake DCGM server. |
| `requirements.txt` | Python packages the exporter needs. |
| `pyproject.toml` | Settings for the ruff linter. |
| `.dockerignore`, `.gitignore` | Files to leave out of the image build and out of git. |

## Which files change together

| To change | Edit | Also check |
|---|---|---|
| A rule about GPUs or VMs | `gpuview/view.py` | `tests/test_view.py` |
| A metric or label | `gpuview/exporter.py` | Dashboard queries, tests, and the metrics table in the README |
| A dashboard panel | `dashboards/gpu-passthrough-view.json` | Expected values in `scripts/check_dashboard.py`, which looks panels up by title |
| The made-up cluster | `sim/cluster.yaml` | `tests/test_view.py`, `scripts/check_dashboard.py`, and for VMs also `sim/fake_dcgm.py` and `sim/prometheus.yml` |
| Which Kubernetes resources are read | `gpuview/cluster.py` | The ClusterRole in `deploy/exporter.yaml`, and `sim/crds.yaml` |
| The exporter's port | `gpuview/__main__.py` | `deploy/exporter.yaml` and `sim/prometheus.yml` |

Before you open a pull request, run `make test`. If you changed the dashboard, metrics or demo, also run `make demo` and `make check`.
