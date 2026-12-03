"""Web-UI links for clusters (phase 176).

A cluster name on the VM page opens the platform's own management UI:

- an operator-set address (ClusterLink, Cluster visibility dialog) wins;
- vCenter: the vSphere Client page of that cluster,
  ``https://<vc>/ui/app/cluster;nav=h/urn:vmomi:ClusterComputeResource:<moref>:<instanceUuid>/summary``
  (the same URL shape the vSphere Client shows in the address bar; MoRef and
  instanceUuid come from the sync). Without them: ``https://<vc>/ui/``;
- Proxmox: the cluster UI of the platform address, ``https://<host>:<port>/``
  (every node serves the whole cluster's UI).

Only http(s) URLs are produced (``weblinks.normalize_web_url`` rules).
"""
from urllib.parse import quote

from .weblinks import _bracket_v6, address_url


def _host_part(p) -> str:
    """Host of the platform address without scheme / path ('' when unusable)."""
    host = (getattr(p, "host", "") or "").strip()
    if "://" in host:
        host = host.split("://", 1)[1]
    host = host.split("/", 1)[0]
    return host


def _split_port(host: str):
    """('pve1', '8006') / ('[fd00::1]', '') - a port written into the
    address field wins over the platform's port column."""
    if host.startswith("["):
        h, _, rest = host.partition("]")
        return h + "]", rest.lstrip(":")
    if host.count(":") == 1:
        h, _, port = host.partition(":")
        return h, port
    return _bracket_v6(host), ""            # bare IPv6 or plain name


def platform_ui_url(p) -> str:
    """Management UI root of a platform: vCenter /ui/, Proxmox :8006/."""
    raw = _host_part(p)
    if not raw:
        return ""
    host, port = _split_port(raw)
    ptype = getattr(p, "type", "") or ""
    port = port or str(getattr(p, "port", "") or "")
    if ptype == "proxmox":
        return address_url(f"{host}:{port or 8006}/") or ""
    if ptype == "vcenter":
        hp = host if port in ("", "443") else f"{host}:{port}"
        base = address_url(hp)
        return (base.rstrip("/") + "/ui/") if base else ""
    return address_url(host if not port else f"{host}:{port}") or ""


def vcenter_cluster_url(p, cluster_ref: str) -> str:
    """vSphere Client deep link to a cluster's summary page ('' when the
    platform's instanceUuid or the cluster MoRef is unknown)."""
    uuid = (getattr(p, "instance_uuid", "") or "").strip()
    ref = (cluster_ref or "").strip()
    root = platform_ui_url(p)
    if not (uuid and ref and root):
        return ""
    urn = f"urn:vmomi:ClusterComputeResource:{ref}:{uuid}"
    return root + "app/cluster;nav=h/" + quote(urn, safe=":") + "/summary"


class ClusterLinker:
    """Resolves (platform_id, cluster name) -> UI URL for one request.

    Loads the manual links, platforms and known cluster MoRefs once; ``url``
    is then a dict lookup, cheap enough for every VM row of a page."""

    def __init__(self, db):
        from ..models import ClusterLink, Host, Platform
        self.manual = {r.name: r.url for r in db.query(ClusterLink).all()}
        self.platforms = {p.id: p for p in db.query(Platform).all()}
        self.refs = {}
        for pid, cl, ref in db.query(Host.platform_id, Host.cluster, Host.cluster_ref) \
                              .filter(Host.cluster_ref.isnot(None)).all():
            if cl and ref:
                self.refs.setdefault((pid, cl), ref)

    def auto(self, platform_id, cluster) -> str:
        p = self.platforms.get(platform_id)
        if p is None or not cluster:
            return ""
        if p.type == "vcenter":
            deep = vcenter_cluster_url(p, self.refs.get((platform_id, cluster)))
            if deep:
                return deep
        return platform_ui_url(p)

    def url(self, platform_id, cluster) -> str:
        if not cluster:
            return ""
        return self.manual.get(cluster) or self.auto(platform_id, cluster)
