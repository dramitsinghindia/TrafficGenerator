#!/usr/bin/env python3
"""
trex_operator.py - Kubernetes Operator for TRex Traffic Generator

A Kopf-based Kubernetes operator that manages TrexCluster custom resources.
It reconciles the desired state (TRex version, ports, PPS, NIC bindings)
by creating/updating DaemonSets, Services, and ConfigMaps on the cluster.

Requires:
    pip install kopf kubernetes pyaml

Usage:
    python3 trex_operator.py
"""
import os
import sys
import logging
import yaml
import kopf
from kubernetes import client, config

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)]
)
logger = logging.getLogger("trex_operator")

# Load kube config (in-cluster or local)
try:
    config.load_incluster_config()
except Exception:
    config.load_kube_config()

crd_api = client.CustomObjectsApi()
core_api = client.CoreV1Api()
apps_api = client.AppsV1Api()

GROUP = "trex.dramitsinghindia.io"
VERSION = "v1"
PLURAL = "trexclusters"


def build_trex_daemonset(namespace, name, spec):
    """Build a DaemonSet spec for TRex server pods."""
    replicas = spec.get("replicas", 1)
    trex_version = spec.get("trexVersion", "v3.05")
    tx_ports = spec.get("txPorts", [0])
    rx_ports = spec.get("rxPorts", [1])
    hugepages = spec.get("hugepages", "1G=4")
    nic_bindings = spec.get("nicBindings", [])
    resources = spec.get("resources", {})

    # Build hugepage volume
    volume_mounts = [
        {"name": "hugepages", "mountPath": "/dev/hugepages"},
        {"name": "dev", "mountPath": "/dev"},
        {"name": "sys", "mountPath": "/sys"},
    ]
    volumes = [
        {"name": "hugepages", "emptyDir": {"medium": "HugePages"}},
        {"name": "dev", "hostPath": {"path": "/dev"}},
        {"name": "sys", "hostPath": {"path": "/sys"}},
    ]

    # Build NIC device plugin args if bindings specified
    args = [
        "trex-server",
        "-i",
        f"--version={trex_version}",
        f"--tx-ports={','.join(str(p) for p in tx_ports)}",
        f"--rx-ports={','.join(str(p) for p in rx_ports)}",
    ]
    if nic_bindings:
        args.append(f"--nic-bindings={','.join(nic_bindings)}")

    container = {
        "name": "trex-server",
        "image": f"trex:{trex_version}",
        "imagePullPolicy": "IfNotPresent",
        "command": args,
        "securityContext": {
            "privileged": True,
        },
        "resources": resources or {
            "limits": {"cpu": "4", "memory": "8Gi"},
            "requests": {"cpu": "2", "memory": "4Gi"},
        },
        "volumeMounts": volume_mounts,
        "env": [
            {"name": "TREX_VERSION", "value": trex_version},
            {"name": "HUGEPAGES", "value": hugepages},
        ],
    }

    daemonset = {
        "apiVersion": "apps/v1",
        "kind": "DaemonSet",
        "metadata": {
            "name": f"{name}-trex",
            "namespace": namespace,
            "labels": {"app": "trex", "trexCluster": name},
        },
        "spec": {
            "selector": {"matchLabels": {"app": "trex", "trexCluster": name}},
            "template": {
                "metadata": {
                    "labels": {"app": "trex", "trexCluster": name},
                },
                "spec": {
                    "containers": [container],
                    "volumes": volumes,
                    "hostNetwork": True,
                    "hostPID": True,
                },
            },
        },
    }
    return daemonset


def build_trex_service(namespace, name, spec):
    """Build a Service spec for TRex RPC access."""
    service = {
        "apiVersion": "v1",
        "kind": "Service",
        "metadata": {
            "name": f"{name}-service",
            "namespace": namespace,
            "labels": {"app": "trex", "trexCluster": name},
        },
        "spec": {
            "selector": {"app": "trex", "trexCluster": name},
            "ports": [
                {"name": "rpc", "port": 4501, "targetPort": 4501},
                {"name": "pci", "port": 4500, "targetPort": 4500},
            ],
            "type": "ClusterIP",
        },
    }
    return service


@kopf.on.create("trex.dramitsinghindia.io", "v1", "trexclusters")
@kopf.on.update("trex.dramitsinghindia.io", "v1", "trexclusters")
def trex_cluster_reconcile(spec, name, namespace, **kwargs):
    """Reconcile TrexCluster resources: create/update DaemonSet and Service."""
    logger.info(f"Reconciling TrexCluster {name} in namespace {namespace}")

    try:
        # Create/update DaemonSet
        ds = build_trex_daemonset(namespace, name, spec)
        try:
            apps_api.create_namespaced_daemon_set(namespace=namespace, body=ds)
            logger.info(f"Created DaemonSet {name}-trex")
        except client.exceptions.ApiException as e:
            if e.status == 409:
                apps_api.patch_namespaced_daemon_set(
                    name=f"{name}-trex", namespace=namespace, body=ds
                )
                logger.info(f"Patched DaemonSet {name}-trex")
            else:
                raise

        # Create/update Service
        svc = build_trex_service(namespace, name, spec)
        try:
            core_api.create_namespaced_service(namespace=namespace, body=svc)
            logger.info(f"Created Service {name}-service")
        except client.exceptions.ApiException as e:
            if e.status == 409:
                core_api.patch_namespaced_service(
                    name=f"{name}-service", namespace=namespace, body=svc
                )
                logger.info(f"Patched Service {name}-service")
            else:
                raise

        # Update status
        crd_api.patch_namespaced_custom_object_status(
            group=GROUP,
            version=VERSION,
            plural=PLURAL,
            namespace=namespace,
            name=name,
            body={"status": {"phase": "Running", "readyReplicas": spec.get("replicas", 1), "message": "TRex DaemonSet running"}},
        )
        logger.info(f"TrexCluster {name} reconciled successfully")

    except Exception as e:
        logger.error(f"Failed to reconcile TrexCluster {name}: {e}")
        try:
            crd_api.patch_namespaced_custom_object_status(
                group=GROUP,
                version=VERSION,
                plural=PLURAL,
                namespace=namespace,
                name=name,
                body={"status": {"phase": "Failed", "message": str(e)}},
            )
        except Exception:
            pass
        raise


@kopf.on.delete("trex.dramitsinghindia.io", "v1", "trexclusters")
def trex_cluster_delete(name, namespace, **kwargs):
    """Clean up DaemonSet and Service when TrexCluster is deleted."""
    logger.info(f"Deleting TrexCluster {name} in namespace {namespace}")
    try:
        apps_api.delete_namespaced_daemon_set(name=f"{name}-trex", namespace=namespace)
        logger.info(f"Deleted DaemonSet {name}-trex")
    except client.exceptions.ApiException as e:
        if e.status != 404:
            raise
    try:
        core_api.delete_namespaced_service(name=f"{name}-service", namespace=namespace)
        logger.info(f"Deleted Service {name}-service")
    except client.exceptions.ApiException as e:
        if e.status != 404:
            raise


if __name__ == "__main__":
    logger.info("Starting TRex Kubernetes Operator...")
    kopf.run(clusterwide=False)