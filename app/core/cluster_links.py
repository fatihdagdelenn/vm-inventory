"""Web-UI links for clusters (phase 176) and single VMs (phase 178).

A cluster name on the VM page opens the platform's own management UI:

- an operator-set address (ClusterLink, Cluster visibility dialog) wins;
- vCenter: the vSphere Client page of that cluster,
  ``https://<vc>/ui/app/cluster;nav=h/urn:vmomi:ClusterComputeResource:<moref>:<instanceUuid>/summary``
  (the same URL shape the vSphere Client shows in the address bar; MoRef and
  instanceUuid come from the sync). Without them: ``https://<vc>/ui/``;
- Proxmox: the cluster UI of the platform address, ``https://<host>:<port>/``
  (every node serves the whole cluster's UI).

A VM link opens the VM itself, selected in the platform's tree:

- vCenter: ``/ui/app/vm;nav=h/urn:vmomi:VirtualMachine:<moref>:<instanceUuid>/summary``;
- Proxmox: ``/#v1:0:=qemu%2F105:4:::::7::`` - the UI keeps its state in the
  hash (pve-manager www/manager6/StateProvider.js, same field order in PVE 7,
  8 and 9): tree view, selected guest, log tab, node / storage / SDN / pool
  tab, VM tab, container tab, datacenter tab. Tab 7 = Hardware (VM), 20 =
  Resources (container): where CPU and memory are edited.

A console link (phase 190) opens the VM's screen; both UIs ask for their own
login when the browser has no session there:

- Proxmox: ``/?console=kvm&novnc=1&vmid=105&vmname=x&node=pve1&resize=off``
  (what pve-manager's own Console button opens, ``PVE.Utils.openVNCViewer``);
- vCenter: ``/ui/webconsole.html?vmId=<moref>&vmName=x&numMksConnections=0&serverGuid=<instanceUuid>&locale=en-US``
  (what "Launch web console" requests, as in the vCenter access logs quoted in
  Broadcom KB 403659; the first try, without numMksConnections, was refused).

A host is selected in the tree the same way as a VM: ``HostSystem:<moref>`` /
``node/<name>``.

Only http(s) URLs are produced (``weblinks.normalize_web_url`` rules).
"""
from urllib.parse import quote, urlencode, urlsplit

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


def vcenter_vm_url(root: str, instance_uuid: str, moref: str) -> str:
    if not (root and instance_uuid and moref):
        return ""
    urn = f"urn:vmomi:VirtualMachine:{moref}:{instance_uuid}"
    return root + "app/vm;nav=h/" + quote(urn, safe=":") + "/summary"


def proxmox_vm_url(root: str, kind: str, vmid: str) -> str:
    """Guest selected in the tree, Hardware / Resources tab open."""
    if not (root and vmid and kind in ("qemu", "lxc")):
        return ""
    tabs = "7:" if kind == "qemu" else ":20"          # kvmtab:lxctab
    return f"{root}#v1:0:={quote(f'{kind}/{vmid}', safe='')}:4:::::{tabs}:"


def vcenter_console_url(root: str, instance_uuid: str, moref: str, name: str) -> str:
    if not (root and instance_uuid and moref):
        return ""
    return root + "webconsole.html?" + urlencode({"vmId": moref, "vmName": name, "numMksConnections": 0, "serverGuid": instance_uuid, "locale": "en-US"}, quote_via=quote)


def proxmox_console_url(root: str, kind: str, vmid: str, node: str, name: str) -> str:
    if not (root and vmid and node and kind in ("qemu", "lxc")):
        return ""
    return root + "?" + urlencode({"console": "kvm" if kind == "qemu" else "lxc", "novnc": 1, "vmid": vmid, "vmname": name, "node": node, "resize": "off"}, quote_via=quote)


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

    def _root(self, p, cluster) -> str:
        """UI root for VM links. An operator-set cluster address (a VIP, an
        outside name) is the one users can reach, so its server part wins."""
        manual = self.manual.get(cluster or "")
        if manual:
            u = urlsplit(manual)
            if p.type == "proxmox":
                return f"{u.scheme}://{u.netloc}/"
            if p.type == "vcenter" and (u.path == "/ui" or u.path.startswith("/ui/")):
                return f"{u.scheme}://{u.netloc}/ui/"
        return platform_ui_url(p)

    def vm_url(self, vm) -> str:
        """Management UI page of one VM; '' when it cannot be built (vCenter
        id or guest type not synced yet) - never a page that is not the VM's."""
        p = self.platforms.get(vm.platform_id)
        if p is None:
            return ""
        if p.type == "vcenter":
            return vcenter_vm_url(self._root(p, vm.cluster), (p.instance_uuid or "").strip(),
                                  (vm.external_id or "").strip())
        if p.type == "proxmox":
            return proxmox_vm_url(self._root(p, vm.cluster), vm.vm_kind or "", (vm.vmid or "").strip())
        return ""

    def console_url(self, vm, node: str) -> str:
        """Screen of one VM; '' when it cannot be built."""
        p = self.platforms.get(vm.platform_id)
        if p is None:
            return ""
        if p.type == "vcenter":
            return vcenter_console_url(self._root(p, vm.cluster), (p.instance_uuid or "").strip(), (vm.external_id or "").strip(), vm.name or "")
        if p.type == "proxmox":
            return proxmox_console_url(self._root(p, vm.cluster), vm.vm_kind or "", (vm.vmid or "").strip(), node or "", vm.name or "")
        return ""

    def host_url(self, h) -> str:
        """The host selected in the tree of vSphere / Proxmox."""
        p = self.platforms.get(h.platform_id)
        if p is None:
            return ""
        root, uuid, ref = self._root(p, h.cluster), (p.instance_uuid or "").strip(), (h.external_id or "").strip()
        if p.type == "vcenter" and root and uuid and ref.startswith("host-"):
            return root + "app/host;nav=h/" + quote(f"urn:vmomi:HostSystem:{ref}:{uuid}", safe=":") + "/summary"
        if p.type == "proxmox" and root and h.name:
            return f"{root}#v1:0:={quote(f'node/{h.name}', safe='')}:4::::::::"
        return ""
