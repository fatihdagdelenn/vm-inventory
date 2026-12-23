"""
Topology API: the whole estate in ONE answer, only with relations the
platforms really report:

    network (VLAN) <- VM -> host -> datastore        host -> cluster -> platform

The page draws everything from it, so selecting, searching and colouring need
no further request. Hidden clusters are left out like on the other pages.
"""
import json
import asyncio

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import Platform, Host, VirtualMachine, Datastore, Network
from ..core.host_hw import effective_hw, supplements_by_host
from ..core.security import get_current_user
from ..core.weblinks import host_ui_url
from ..core import events
from .clusters import NONE_SENTINEL, hidden_cluster_names
from .vms import _agent_state

router = APIRouter(prefix="/api/topology", tags=["topology"])


def _split(text) -> list:
    """Comma-separated column -> values, first occurrence order, no repeats."""
    return list(dict.fromkeys(t.strip() for t in (text or "").split(",") if t.strip()))


def _pct(part, whole):
    return round(100 * part / whole) if whole and part is not None else None


def _iso(dt):
    return dt.isoformat() + "Z" if dt else None


@router.get("")
def topology(db: Session = Depends(get_db), user=Depends(get_current_user)):
    hidden = set(hidden_cluster_names(db))
    platforms = {p.id: p for p in db.query(Platform).order_by(Platform.name).all()}
    sups = supplements_by_host(db)

    hosts, by_name = {}, {}
    for h in db.query(Host).order_by(Host.name).all():
        if h.platform_id not in platforms or (h.cluster or NONE_SENTINEL) in hidden:
            continue
        sup = sups.get(h.id)
        hosts[h.id] = {
            "id": h.id, "p": h.platform_id, "c": h.cluster or "", "name": h.name or f"host-{h.id}",
            "ip": h.mgmt_ip or "", "status": h.status or "unknown",
            "cpu": round(h.cpu_usage_pct) if h.cpu_usage_pct is not None else None,
            "ram": _pct(h.ram_used_mb, h.ram_total_mb),
            "cores": h.cpu_cores, "ram_mb": h.ram_total_mb, "ram_used": h.ram_used_mb,
            "os": h.os_version or "", "hw": effective_hw(h, sup)["text"],
            "url": host_ui_url(h, getattr(sup, "web_url", None)), "nics": []}
        by_name[(h.platform_id, h.name)] = h.id

    # Datastores: one entry per row (a local store repeats its name per node).
    stores, ds_index = {}, {}
    for d in db.query(Datastore).order_by(Datastore.name).all():
        mounted = [by_name[k] for k in ((d.platform_id, n) for n in _split(d.host_names)) if k in by_name]
        if not mounted and (d.platform_id, d.node) in by_name:
            mounted = [by_name[(d.platform_id, d.node)]]
        stores[d.id] = {"id": d.id, "p": d.platform_id, "name": d.name or "", "type": d.type or "",
                        "shared": bool(d.shared), "cap": d.capacity_gb, "used": d.used_gb,
                        "pct": _pct(d.used_gb, d.capacity_gb), "status": d.status or "",
                        "hosts": set(mounted), "known": bool(mounted)}
        ds_index.setdefault((d.platform_id, d.name), []).append(d.id)

    # Networks: a VLAN is one node per platform; the port group / bridge name
    # stands in when the platform gives no VLAN id.
    vlan_names = {}
    for n in db.query(Network).all():
        if n.kind == "pnic":
            hid = by_name.get((n.platform_id, n.host_name))
            if hid:
                hosts[hid]["nics"].append({"name": n.name or "", "speed": n.link_speed or ""})
        elif n.vlan and n.name:
            vlan_names.setdefault((n.platform_id, n.vlan), set()).add(n.name)

    nets = {}

    def net_ids(pid, vlans, names):
        out = []
        for kind, values in (("vlan", vlans), ("net", names if not vlans else [])):
            for v in values:
                key = f"{pid}:{kind}:{v}"
                if key not in nets:
                    known = sorted(vlan_names.get((pid, v), ())) if kind == "vlan" else [v]
                    nets[key] = {"id": key, "p": pid, "vlan": v if kind == "vlan" else "", "names": known[:8]}
                out.append(key)
        return out

    V = VirtualMachine
    vms = []
    rows = (db.query(V.id, V.platform_id, V.host_id, V.name, V.power_state, V.ip_addresses, V.ip_manual,
                     V.guest_os, V.cpu_count, V.ram_mb, V.cpu_usage_pct, V.ram_usage_mb, V.datastore,
                     V.vlans, V.networks, V.tools_status, V.support_status, V.vuln_status,
                     V.vuln_open, V.vuln_kev, V.environment)
            .filter(V.is_template.isnot(True), V.host_id.isnot(None)).order_by(V.name).all())
    for v in rows:
        if v.host_id not in hosts:
            continue
        on = v.power_state == "running"
        ds_ids = []
        for name in _split(v.datastore):
            cand = ds_index.get((v.platform_id, name), [])
            # same name on several nodes: the one mounted on this VM's host
            hit = [i for i in cand if v.host_id in stores[i]["hosts"]] or (cand if len(cand) == 1 else [])
            for i in hit[:1]:
                ds_ids.append(i)
                if not stores[i]["known"]:          # rows without a mount list: learn it from the VMs
                    stores[i]["hosts"].add(v.host_id)
        vms.append({
            "id": v.id, "h": v.host_id, "n": v.name or f"vm-{v.id}", "s": v.power_state or "unknown",
            "ip": (_split(v.ip_addresses) or _split(v.ip_manual) or [""])[0], "os": v.guest_os or "",
            "c": v.cpu_count, "r": v.ram_mb,
            "cu": round(v.cpu_usage_pct) if on and v.cpu_usage_pct is not None else None,
            "ru": min(100, _pct(v.ram_usage_mb, v.ram_mb)) if on and v.ram_mb and v.ram_usage_mb is not None else None,
            "ds": ds_ids, "nt": net_ids(v.platform_id, _split(v.vlans), _split(v.networks)),
            "a": _agent_state(v.tools_status, platforms[v.platform_id].type or "") if v.platform_id in platforms else "none",
            "sp": v.support_status or "", "vs": v.vuln_status or "", "vo": v.vuln_open or 0,
            "vk": v.vuln_kev or 0, "env": v.environment or ""})

    ds_out = []
    for d in stores.values():
        d.pop("known")
        d["hosts"] = sorted(d["hosts"])
        if d["hosts"]:                              # only on hidden / removed hosts: not on the map
            ds_out.append(d)

    return {"platforms": [{"id": p.id, "name": p.name, "type": p.type or "", "sync": p.last_sync_status or "",
                           "last_sync": _iso(p.last_sync)} for p in platforms.values()],
            "hosts": list(hosts.values()), "vms": vms, "datastores": ds_out, "networks": list(nets.values())}


@router.get("/stream")
async def stream(request: Request, user=Depends(get_current_user)):
    """SSE: emits a 'sync' event when a full sync finishes (live refresh)."""
    async def gen():
        last = events.latest_seq()          # start from now (don't replay the past)
        yield "retry: 5000\n\n"
        while True:
            if await request.is_disconnected():
                break
            for seq, _ts, ev in events.read_since(last):
                last = seq
                kind = ev.get("kind", "message")
                yield f"event: {kind}\ndata: {json.dumps(ev)}\n\n"
            yield ": ping\n\n"              # heartbeat (against proxy timeouts)
            await asyncio.sleep(2)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache",
                                      "X-Accel-Buffering": "no"})
