# Architecture

How GPU Passthrough View works, from the Kubernetes API to the Grafana panel. For what each file does, see [FILES.md](FILES.md).

## The whole system

No single place knows both who has a GPU and how busy it is. The exporter publishes the first half, dcgm-exporter inside each VM publishes the second, and the dashboard's queries join them.

```mermaid
flowchart TB
    subgraph cluster["Harvester cluster"]
        api["Kubernetes API<br/>PCIDevice, PCIDeviceClaim,<br/>VirtualMachine, VirtualMachineInstance"]
        exporter["gpuview exporter<br/>port 9477"]
        subgraph guest["Each VM with a GPU"]
            dcgm["dcgm-exporter<br/>port 9400"]
        end
    end
    prom["Prometheus"]
    grafana["Grafana dashboard"]

    exporter -->|"lists 4 resource types"| api
    prom -->|"scrapes: who has which GPU"| exporter
    prom -->|"scrapes: how busy it is"| dcgm
    grafana -->|"PromQL joins on vm_namespace and vm"| prom
```

Arrows point from the side that makes the request. The exporter never contacts a VM, and it never writes to the cluster: its ClusterRole allows only `list` on those four resource types.

## Inside the exporter

```mermaid
flowchart TB
    main["__main__.py<br/>command line"]
    cluster["cluster.py<br/>reads the API"]
    view["view.py<br/>joins GPUs and VMs"]
    exporter["exporter.py<br/>makes metrics"]
    table["Terminal table"]
    metrics["/metrics"]

    main --> cluster
    cluster -->|"4 lists of dicts"| view
    view -->|"View: gpus, waiting_vms"| table
    view -->|"View: gpus, waiting_vms"| exporter
    exporter --> metrics
```

All the rules are in `view.py`, which makes no network calls. That is why the unit tests need no cluster.

There are two commands:

- `python -m gpuview table` reads the cluster once and prints a table.
- `python -m gpuview serve` serves metrics until it is stopped.

## What happens on each scrape

```mermaid
sequenceDiagram
    title One Prometheus scrape
    participant P as Prometheus
    participant E as exporter.py
    participant C as cluster.py
    participant K as Kubernetes API
    participant V as view.py

    P->>E: GET /metrics
    E->>C: read_view()
    C->>K: list the 4 resource types
    alt The API answers
        K-->>C: 4 lists
        C->>V: build_view(...)
        V-->>C: View
        C-->>E: View
        E-->>P: gpu_passthrough_up 1, plus GPU, IOMMU and waiting metrics
    else Any read fails
        K--xC: error or timeout
        C--xE: exception
        E-->>P: gpu_passthrough_up 0 only
    end
```

Nothing is cached, so each scrape shows the cluster as it is now. If a read fails, the exporter reports `gpu_passthrough_up 0` and leaves out the other metrics, so it never repeats old data.

## How a GPU gets its state

```mermaid
flowchart TD
    device["PCIDevice"] --> isgpu{"NVIDIA vendor ID 10de<br/>and display class 03xx?"}
    isgpu -->|no| skip["Not listed"]
    isgpu -->|yes| held{"Named in the allocation<br/>annotation of a started VM?"}
    held -->|yes| assigned["assigned"]
    held -->|no| claimed{"Has a PCIDeviceClaim?"}
    claimed -->|no| host["host"]
    claimed -->|yes| enabled{"passthroughEnabled?"}
    enabled -->|yes| available["available"]
    enabled -->|no| preparing["preparing"]
```

- **The owner comes from the annotation, not the VM spec.** Kubernetes allocates by model, so a VM can receive a different GPU from the one its spec names. Harvester records the real one in `harvesterhci.io/deviceAllocationDetails`.
- **Only started VMs count.** A VM is started if it has a VirtualMachineInstance whose phase is not `Succeeded` or `Failed`. A stopped VM can still carry an old annotation, which is ignored.
- **A VM is waiting** if it is started and has received fewer GPUs than it requested.
- **An IOMMU companion** is an unclaimed device in the same group, on the same node, as a claimed GPU. PCI bridges are ignored.

## How the two halves are joined

A GPU's PCI address inside a VM differs from its address on the host, so the address cannot be used to match them. The dashboard matches on two labels instead: `vm_namespace` and `vm`.

```mermaid
flowchart TB
    info["gpu_passthrough_gpu_info<br/>node, pci_address, model, state,<br/>vm_namespace, vm"]
    dcgm["DCGM metrics<br/>gpu, UUID"]
    labels["Prometheus scrape config<br/>adds vm_namespace, vm"]
    join(["Join on vm_namespace, vm"])
    panel["Which VM has which GPU"]

    dcgm --> labels --> join
    info --> join
    join --> panel
```

- The exporter sets both labels itself. For the DCGM metrics, they come from your Prometheus scrape config. If they are missing or misspelled, the VM appears under "VMs with no GPU metrics".
- The match is per VM, not per GPU. In a VM with several GPUs, every row of the main table shows the same average use, highest temperature and total power.
- Queries accept both the old and the new DCGM metric names, which changed in dcgm-exporter 4.9.0.

## The demo

`make demo` runs the real exporter and dashboard in a kind cluster. Only the inputs are made up.

```mermaid
flowchart TB
    subgraph kind["kind cluster: gpu-view"]
        crds["sim/crds.yaml<br/>simplified CRDs"]
        objects["sim/cluster.yaml<br/>made-up GPUs and VMs"]
        api["Kubernetes API"]
        exporter["gpuview exporter<br/>deploy/exporter.yaml"]
        fake["sim/fake_dcgm.py<br/>made-up GPU metrics"]
        prom["Prometheus<br/>sim/prometheus.yml"]
        grafana["Grafana<br/>dashboards/"]
    end
    browser["localhost:3000"]
    check["make check<br/>localhost:9090"]

    crds --> api
    objects --> api
    exporter --> api
    prom --> exporter
    prom --> fake
    grafana --> prom
    browser --> grafana
    check --> prom
```

The exporter and the fake DCGM server use the same image with different arguments. Never apply anything from `sim/` to a real cluster: `sim/crds.yaml` would replace the real Harvester and KubeVirt definitions.
