# GPU Passthrough View

See which passed-through GPU belongs to which Harvester VM, and how busy it is, in one Grafana dashboard.

```text
NODE        PCI ADDRESS   MODEL           STATE      VM
gpu-node-1  0000:17:00.0  A100 PCIe 80GB  assigned   ai-team/train-01
gpu-node-1  0000:65:00.0  A100 PCIe 80GB  assigned   ai-team/train-01
gpu-node-1  0000:ca:00.0  A100 PCIe 80GB  available  -
gpu-node-2  0000:31:00.0  L4              assigned   ai-team/infer-01
...
WAITING: ai-team/train-02 has 0 of 2 GPUs
IOMMU: gpu-node-2-0000b2000 shares group 63 with unclaimed gpu-node-2-0000b2001
```

> **Status: early version.** It has been tested with simulated data only, not on real GPU hardware. If you run Harvester with GPUs, please try it and open an issue with what you find.

## Why it exists

When you pass a GPU through to a VM, the host gives it up. Tools on the host, such as the DCGM exporter, can no longer see it. The answers end up in two places:

- **Kubernetes** knows which GPU went to which VM, but not how busy it is.
- **The VM** knows how busy the GPU is, but not which physical GPU it has.

This project joins the two. It answers:

- Which GPUs are free, in use, or still owned by the host?
- Which VMs hold a GPU but do nothing with it?
- Which VMs are waiting for a GPU?
- Which VMs send no GPU metrics?
- Which GPUs share an IOMMU group with a device that was not claimed?

## Try it on a laptop, without a GPU

You need Docker, [kind](https://kind.sigs.k8s.io/), kubectl, make, and Python 3.10 or later. Ports 3000 and 9090 must be free.

```bash
make demo     # start a small cluster with made-up GPUs and VMs
make table    # print the table above
make check    # test every dashboard query
make clean    # delete the cluster
```

After `make demo`, open <http://localhost:3000/d/gpu-passthrough-view>. The demo has no login, so keep it on your own machine.

The made-up VMs each show one situation:

| VM | What it shows |
|---|---|
| `train-01` | Two busy GPUs in one VM |
| `infer-01` | A GPU that is held but idle |
| `render-01` | A GPU that is too hot, using the newer DCGM metric names |
| `workstation-01` | No metrics from the VM, and an unclaimed IOMMU neighbour |
| `train-02` | Waiting for two GPUs when only one is free |

## How it works

```text
 Kubernetes API                            Inside each VM
 PCIDevice, PCIDeviceClaim,                dcgm-exporter
 VirtualMachine, VirtualMachineInstance        |
        |                                      |
   gpuview exporter                            |
        |                                      |
        +------------> Prometheus <------------+
                           |
                        Grafana
```

For detailed diagrams, see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). For what each file does, see [docs/FILES.md](docs/FILES.md).

Two details matter:

1. **The VM spec can name the wrong GPU.** Kubernetes hands out devices by model, so a VM can receive a different GPU from the one in its spec. Harvester writes the real one into the VM annotation `harvesterhci.io/deviceAllocationDetails`, and this project reads that.
2. **A GPU's PCI address inside a VM differs from its address on the host.** So the metrics are matched per VM, not per GPU. For a VM with several GPUs, the main table shows the VM's average use, hottest GPU, and total power.

dcgm-exporter 4.9.0 renamed its metrics (for example, `DCGM_FI_DEV_GPU_UTIL` became `DCGM_FI_DEV_GPU_UTIL_RATIO`). The dashboard supports both.

## Install on a real Harvester cluster

**Do not run `make demo` or apply anything from `sim/` on a real cluster.** `sim/crds.yaml` would replace the real Harvester and KubeVirt definitions.

You need the `pcidevices-controller` and `rancher-monitoring` add-ons.

1. Build the image for your servers and push it to a registry the cluster can reach:

   ```bash
   docker build --platform linux/amd64 -t REGISTRY/gpu-passthrough-view:0.1.0 .
   docker push REGISTRY/gpu-passthrough-view:0.1.0
   ```

2. Change `image:` in `deploy/exporter.yaml` to that name, then:

   ```bash
   kubectl apply -f deploy/exporter.yaml -f deploy/servicemonitor.yaml
   ```

   The exporter can only list four resource types. It cannot change anything or read secrets.

3. In Grafana, choose **Dashboards > New > Import** and upload `dashboards/gpu-passthrough-view.json`.

4. For each VM with a GPU, run [dcgm-exporter](https://github.com/NVIDIA/dcgm-exporter) inside the VM and add the VM to Prometheus. The two labels are required, because they connect the metrics to the right GPU:

   ```yaml
   - job_name: dcgm-my-vm
     static_configs:
       - targets: ["VM_IP_ADDRESS:9400"]
         labels: {vm_namespace: my-namespace, vm: my-vm}
   ```

Without step 4 you still see which VM has which GPU, but not how busy it is.

## Metrics

| Metric | Meaning |
|---|---|
| `gpu_passthrough_gpu_info` | One series per GPU, with node, address, model, state, and VM as labels |
| `gpu_passthrough_vm_waiting_gpus` | GPUs a started VM asked for but has not received |
| `gpu_passthrough_iommu_unclaimed_companions` | Unclaimed devices in the same IOMMU group as a claimed GPU |
| `gpu_passthrough_up` | 1 if the Kubernetes API could be read |

A GPU's state is `host` (not claimed), `preparing` (claimed, not ready), `available` (free for a VM), or `assigned` (held by a VM).

## Limits

- Harvester only. Plain KubeVirt does not have the `PCIDevice` resources this reads.
- NVIDIA GPUs only.
- Whole GPUs only. vGPU and MIG are not supported.

## Ideas for later

- Find GPU VMs automatically instead of listing each one in Prometheus
- Match metrics to the exact GPU in VMs with several GPUs
- Alert rules for idle, hot, and waiting GPUs
- A Helm chart
- vGPU support

## Contributing

Bug reports from real hardware are the most useful contribution. Please remove hostnames and other private details first.

| Folder | Contents |
|---|---|
| `gpuview/view.py` | The rules that join GPUs and VMs. Start here. |
| `gpuview/` | Cluster access, metrics, and the command line |
| `dashboards/` | The Grafana dashboard |
| `deploy/` | Files for a real cluster |
| `sim/` | The made-up cluster and metrics |

Run `make test` before you open a pull request.

## License

Apache 2.0. This is an independent project, not affiliated with SUSE, NVIDIA, or Grafana Labs.
