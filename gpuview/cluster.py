"""Read the four lists we need from the Kubernetes API. Read-only."""

from kubernetes import client, config

from .view import View, build_view

HARVESTER = ("devices.harvesterhci.io", "v1beta1")
KUBEVIRT = ("kubevirt.io", "v1")


def connect(context: str | None = None) -> client.CustomObjectsApi:
    """Use the pod's service account in a cluster, or your kubeconfig on a laptop."""
    if context:
        config.load_kube_config(context=context)
    else:
        try:
            config.load_incluster_config()
        except config.ConfigException:
            config.load_kube_config()
    return client.CustomObjectsApi()


def read_view(api: client.CustomObjectsApi) -> View:
    def items(group_version, plural):
        response = api.list_cluster_custom_object(*group_version, plural, _request_timeout=10)
        return response["items"]

    return build_view(
        pci_devices=items(HARVESTER, "pcidevices"),
        claims=items(HARVESTER, "pcideviceclaims"),
        vms=items(KUBEVIRT, "virtualmachines"),
        vmis=items(KUBEVIRT, "virtualmachineinstances"),
    )
