"""avioweave-terrain rail layer: detect railroad tracks in NAIP guided by open rail maps, and write a track graph.

  python -m avt.rail.run all configs/<region>.rail.json <out dir> [--workers 6] [--corrections FILE ...]

Manual corrections (docs/FORMAT-rail.md, "Corrections input"): GeoJSON files listed in the config's `corrections`
and/or given with --corrections (repeatable) are applied in the graph stage.

Stages (each resumable; caches under AVT_CACHE or the config's `cache`):
  prepare   fetch guide maps (OSM, FRA NARN, FRA crossings, NBI), build search axes
  sample    straightened NAIP strips along every axis (range reads; derived imagery stays in the cache)
  template  learn the region's track cross-section from mapped isolated tracks
  detect    track curves in every strip -> deduplicated, joined polylines
  graph     mapped graph + detections (+ manual corrections) -> switches, sidings, yards, crossovers, crossings,
            bridges
  write     <out>/rail/graph.json (whole region), <out>/rail/tracks.geojson (for viewers),
            <out>/cells/z11/<x>/<y>/rail.pmtiles (one archive per cell), <out>/rail/report.json
  signals   signals and crossing safety (FRA crossing inventory, OSM, rules; docs/SIGNALS.md):
            <out>/rail/signals.json, <out>/rail/signals.geojson, <out>/cells/z11/<x>/<y>/signals.pmtiles
"""
import argparse
import hashlib
import json
import os
import pickle
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from shapely.geometry import shape

from .. import __version__
from . import cells as CE
from . import collect as CL
from . import corrections as CR
from . import corridor as K
from . import graph as GR
from . import guides as G
from . import sources as S
from . import template as T


def load_config(path):
    cfg = json.load(open(path))
    cfg["cache"] = os.path.expanduser(os.environ.get("AVT_CACHE", cfg.get("cache", "data/rail-cache")))
    cfg["cache"] = os.path.join(cfg["cache"], cfg["id"])
    os.makedirs(cfg["cache"], exist_ok=True)
    return cfg


def log(cfg, msg):
    line = time.strftime("%H:%M:%S ") + msg
    print(line, flush=True)
    with open(os.path.join(cfg["cache"], "run.log"), "a") as f:
        f.write(line + "\n")


def boundary(cfg):
    b = cfg.get("boundary")
    if b:
        g = json.load(open(os.path.expanduser(b)))
        return shape(g["features"][0]["geometry"] if "features" in g else g.get("geometry", g))
    from shapely.geometry import box
    return box(*cfg["bbox"])


def prepare(cfg):
    area_ll = boundary(cfg)
    src = S.fetch_all(area_ll.buffer(0.02).bounds, cfg["cache"])
    c = area_ll.centroid
    proj = G.Projector(cfg.get("epsg") or G.utm_epsg(c.x, c.y))
    area = proj.geom(area_ll).buffer(cfg.get("pad_m", 800))
    tracks = G.dedupe_narn(G.mapped_tracks(src, proj, area))
    axes = G.widen_for_yards(G.build_axes([t for t in tracks if not t.get("dup_of_osm")]), tracks)
    st = {"tracks": len(tracks), "axes": len(axes), "axes_km": round(sum(a.length for a in axes) / 1000, 1)}
    pickle.dump({"axes": axes, "tracks": tracks, "epsg": proj.epsg}, open(os.path.join(cfg["cache"], "guides.pkl"), "wb"))
    log(cfg, f"prepare: {st}")
    return st


def _guides(cfg):
    return pickle.load(open(os.path.join(cfg["cache"], "guides.pkl"), "rb"))


def sample(cfg, workers=6):
    g = _guides(cfg)
    proj = G.Projector(g["epsg"])
    ll = proj.to_lonlat(np.vstack([a.xy for a in g["axes"]]))
    bbox = (ll[:, 0].min() - .01, ll[:, 1].min() - .01, ll[:, 0].max() + .01, ll[:, 1].max() + .01)
    naip = K.Naip(bbox, g["epsg"])
    json.dump({"year": naip.year, "items": naip.item_ids()}, open(os.path.join(cfg["cache"], "naip.json"), "w"))
    jobs = [(a, k) for a in g["axes"] for k in range(int(np.ceil(a.length / K.CHUNK_M)))]
    cap = int(cfg.get("cache_cap_gb", 4) * 2 ** 30)

    def run(job):
        try:
            K.load_or_sample(naip, job[0], cfg["cache"], job[1])
        except Exception as ex:  # noqa: BLE001
            log(cfg, f"sample error {job[0].id} {job[1]}: {ex}")
    with ThreadPoolExecutor(workers) as ex:
        list(ex.map(run, jobs))
    K.prune_cache(cfg["cache"], cap)
    log(cfg, f"sample: {len(jobs)} strips, NAIP {naip.year}, cache {K.cache_bytes(cfg['cache']) // 2 ** 20} MB")


def template(cfg):
    g = _guides(cfg)
    tmpl, st = T.learn(g["axes"], g["tracks"], cfg["cache"])
    np.save(os.path.join(cfg["cache"], "template.npy"), tmpl)
    log(cfg, f"template: {st} {np.round(tmpl, 2).tolist()}")


def detect(cfg):
    g = _guides(cfg)
    tmpl = np.load(os.path.join(cfg["cache"], "template.npy"))
    pcs = CL.detect_all(g["axes"], cfg["cache"], tmpl, log=lambda m: None)
    d = CL.join(CL.dedupe(pcs))
    pickle.dump(d, open(os.path.join(cfg["cache"], "detected.pkl"), "wb"))
    log(cfg, f"detect: {len(pcs)} pieces -> {len(d)} tracks, {sum(CL._len if False else len(x['xy']) for x in d) * 1.8 / 1000:.1f} km")


def build_graph(cfg):
    g0 = _guides(cfg)
    proj = G.Projector(g0["epsg"])
    area_ll = boundary(cfg)
    src = S.fetch_all(area_ll.buffer(0.02).bounds, cfg["cache"])
    area = proj.geom(area_ll).buffer(cfg.get("pad_m", 800))
    det = pickle.load(open(os.path.join(cfg["cache"], "detected.pkl"), "rb"))
    g = GR.mapped_graph(src, proj, g0["tracks"], area)
    log(cfg, f"graph: mapped {len(g.nodes)} nodes, {len(g.edges)} edges")
    GR.heal_gaps(g, log=lambda m: log(cfg, m))
    GR.confirm(g, det)
    cands = GR.new_tracks(g, det, roads=GR.road_mask(src, proj), log=lambda m: log(cfg, m))
    added = GR.splice(g, cands)
    log(cfg, f"graph: spliced {len(added)} detected tracks")
    cpaths = [os.path.expanduser(c) for c in (cfg.get("corrections") or [])]
    cfeats, cfiles = CR.load(cpaths)
    capplied = CR.apply(g, cfeats, lambda lo, la: proj.fwd.transform(lo, la), log=lambda m: log(cfg, m)) if cfeats else []
    if cfeats:
        log(cfg, f"graph: {len(cfeats)} corrections from {len(cfiles)} file(s)")
    xings, bridges = GR.crossings_and_bridges(g, src, proj)
    sws = GR.switches(g)
    dms = GR.diamonds(g)
    GR.parallel_groups(g)
    GR.classify(g, sws)
    yds = GR.yards(g)
    pickle.dump({"g": g, "unconnected": getattr(g, "unconnected", []), "switches": sws, "diamonds": dms, "xings": xings, "bridges": bridges, "yards": yds,
                 "corrections": {"files": cfiles, "applied": capplied}, "epsg": g0["epsg"]}, open(os.path.join(cfg["cache"], "graph.pkl"), "wb"))
    log(cfg, f"graph: {len(g.nodes)} nodes, {len(g.edges)} edges, {len(sws)} switches, {len(yds)} yards, "
             f"{len(bridges)} bridges, {len(xings)} crossings")


def git_info():
    here = os.path.dirname(os.path.abspath(__file__))
    try:
        commit = subprocess.check_output(["git", "-C", here, "rev-parse", "HEAD"], text=True).strip()
        dirty = bool(subprocess.check_output(["git", "-C", here, "status", "--porcelain", "--", "avt"], text=True).strip())
        tag = subprocess.run(["git", "-C", here, "describe", "--tags", "--always"], text=True, capture_output=True).stdout.strip()
    except Exception:  # noqa: BLE001
        commit, dirty, tag = None, None, None
    return {"name": "avioweave-terrain", "version": __version__, "commit": commit, "describe": tag, "dirty": dirty}


def _chains(g):
    """Track ids: maximal chains of edges through nodes that are not switches/diamonds/ends."""
    inc = g.incident()
    seen, tid = {}, 0
    stop = {"switch", "diamond", "complex", "end"}
    for e0 in g.edges:
        if e0 in seen:
            continue
        tid += 1
        stack = [e0]
        while stack:
            e = stack.pop()
            if e in seen:
                continue
            seen[e] = f"t{tid}"
            for nid in (g.edges[e]["a"], g.edges[e]["b"]):
                if g.nodes[nid]["kind"] in stop or len(inc[nid]) != 2:
                    continue
                stack += [x for x in inc[nid] if x not in seen]
    return seen


def export(cfg, outdir):
    d = pickle.load(open(os.path.join(cfg["cache"], "graph.pkl"), "rb"))
    g = d["g"]
    proj = G.Projector(d["epsg"])

    def ll(xy):
        a = proj.to_lonlat(np.asarray(xy))
        return [[round(float(x), 7), round(float(y), 7)] for x, y in a]
    track_of = _chains(g)
    nodes = []
    for n in g.nodes.values():
        lo, la = ll([n["xy"]])[0]
        rec = {"id": n["id"], "lon": lo, "lat": la, "kind": n["kind"]}
        for k in ("placed_by", "fra", "listed", "osm_tagged", "frog_angle_deg_est", "bumper", "observed", "corrections"):
            if n.get(k) is not None:
                rec[k] = n[k]
        nodes.append(rec)
    edges = []
    for e in g.edges.values():
        xy = CL.resample(e["xy"], 4.0) if len(e["xy"]) > 2 else e["xy"]
        rec = {"id": e["id"], "a": e["a"], "b": e["b"], "pts": ll(xy), "length_m": round(GR._len(e["xy"]), 1),
               "type": e["kind"], "track": track_of.get(e["id"]), "parallel_group": e.get("parallel_group"),
               "yard": e.get("yard"), "bridge": bool(e.get("bridge")), "bridge_inferred": bool(e.get("bridge_inferred")),
               "tunnel": bool(e.get("tunnel")), "source": e.get("source"), "confidence": e.get("confidence"),
               "coverage": e.get("coverage"), "review": bool(e.get("review")), "mapped_by": e.get("mapped_by", []),
               "name": e.get("name")}
        if e.get("detection"):
            rec["detection"] = e["detection"]
        if e.get("notes"):
            rec["notes"] = e["notes"]
        for k in ("usage", "observed", "corrections"):
            if e.get(k) is not None:
                rec[k] = e[k]
        edges.append(rec)
    bridges = []
    for k, b in enumerate(d["bridges"]):
        bridges.append({"id": f"b{k + 1}", "edges": b["edges"], "pts": ll(b["xy"][[0, -1]]), "length_m": b["length_m"],
                        "over": b["over"], "over_names": b["over_names"], "class": b["class"], "class_evidence": b["class_evidence"],
                        "evidence": b["evidence"], "inferred": bool(b.get("inferred"))})
    xings = []
    for x in d["xings"]:
        lo, la = ll([x["xy"]])[0]
        rec = {"kind": x["kind"], "lon": lo, "lat": la, "edge": x.get("edge"), "node": x.get("node")}
        for k in ("road", "fra", "water", "clearance_m", "nbi"):
            if x.get(k) is not None:
                rec[k] = x[k]
        xings.append(rec)
    yards = [{"id": y["id"], "name": y["name"], "edges": y["edges"], "max_tracks_side_by_side": y["max_tracks_side_by_side"],
              "area_m2": y["area_m2"], "outline": ll(np.array(y["outline"].exterior.coords))} for y in d["yards"]]
    by_src = {}
    for e in edges:
        by_src.setdefault(e["source"], [0, 0.0])
        by_src[e["source"]][0] += 1
        by_src[e["source"]][1] += e["length_m"]
    stats = {"nodes": len(nodes), "edges": len(edges), "switches": len(d["switches"]),
             "switches_detected": sum(1 for s in d["switches"] if s["placed_by"] == "detected"),
             "diamonds": len(d["diamonds"]), "yards": len(yards), "bridges": len(bridges),
             "bridges_inferred": sum(1 for b in bridges if b["inferred"]),
             "crossings": {k: sum(1 for x in xings if x["kind"] == k) for k in sorted({x["kind"] for x in xings})},
             "edges_by_source": {k: {"count": v[0], "km": round(v[1] / 1000, 2)} for k, v in by_src.items()},
             "edges_by_type": {k: sum(1 for e in edges if e["type"] == k) for k in sorted({e["type"] for e in edges})},
             "review": sum(1 for e in edges if e["review"]),
             "candidates_unconnected": len(d.get("unconnected", [])),
             "parallel_groups": len({e["parallel_group"] for e in edges if e["parallel_group"]}),
             "observed_edges": sum(1 for e in edges if e.get("observed")),
             "bumpers": sum(1 for n in nodes if n.get("bumper")),
             "edges_by_usage": {k: sum(1 for e in edges if e.get("usage") == k) for k in sorted({e["usage"] for e in edges if e.get("usage")})},
             "corrections": len(d.get("corrections", {}).get("applied", []))}
    naip = json.load(open(os.path.join(cfg["cache"], "naip.json"))) if os.path.exists(os.path.join(cfg["cache"], "naip.json")) else {}
    doc = {"format": "avioweave-rail-graph", "format_version": 1, "region": {"id": cfg["id"], "name": cfg.get("name")},
           "crs": "EPSG:4326", "curve": "centripetal Catmull-Rom through pts (pts every ~4 m)",
           "nodes": nodes, "edges": edges, "switches": d["switches"], "diamonds": d["diamonds"], "bridges": bridges,
           "crossings": xings, "yards": yards,
           "candidates": [{"pts": ll(c["xy"][::3]), "length_m": round(c["length_m"], 1), "mean_score": round(c["score"], 3),
                           "why": "looks like track but touches no mapped or detected track; not in the graph"}
                          for c in d.get("unconnected", [])],
           "stats": stats, "sources": S.SOURCES,
           "corrections": d.get("corrections") or {"files": [], "applied": []},
           "imagery": {"naip_year": naip.get("year"), "naip_items": naip.get("items")},
           "generator": git_info(), "built_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    os.makedirs(os.path.join(outdir, "rail"), exist_ok=True)
    gp = os.path.join(outdir, "rail", "graph.json")
    json.dump(doc, open(gp + ".tmp", "w"), separators=(",", ":"))
    os.replace(gp + ".tmp", gp)
    feats = [{"type": "Feature", "geometry": {"type": "LineString", "coordinates": e["pts"]},
              "properties": {k: v for k, v in e.items() if k != "pts"}} for e in edges]
    feats += [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [n["lon"], n["lat"]]}, "properties": n}
              for n in nodes if n["kind"] != "junction"]
    json.dump({"type": "FeatureCollection", "features": feats}, open(os.path.join(outdir, "rail", "tracks.geojson"), "w"))
    written = CE.write_cells(doc, outdir, z=cfg.get("cell_zoom", 11), generator=doc["generator"])
    with open(os.path.join(outdir, "rail", "files.sha256"), "w") as f:
        for rel in ["rail/graph.json", "rail/tracks.geojson"] + [w["path"] for w in written]:
            f.write(hashlib.sha256(open(os.path.join(outdir, rel), "rb").read()).hexdigest() + "  " + rel + "\n")
    report = {"stats": stats, "cells": written}
    json.dump(report, open(os.path.join(outdir, "rail", "report.json"), "w"), indent=1)
    log(cfg, f"write: {json.dumps(stats)}; {len(written)} cell archives")
    return doc


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=["prepare", "sample", "template", "detect", "graph", "write", "signals", "all"])
    ap.add_argument("config")
    ap.add_argument("out", nargs="?", default="out/rail-package")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--corrections", action="append", default=[], help="manual corrections GeoJSON (repeatable)")
    ap.add_argument("--rules", help="signal rules JSON for the signals stage (default configs/rail-signals/na-freight-generic.json)")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    if a.corrections:
        cfg["corrections"] = list(cfg.get("corrections") or []) + a.corrections
    stages = ["prepare", "sample", "template", "detect", "graph", "write", "signals"] if a.stage == "all" else [a.stage]
    for st in stages:
        {"prepare": lambda: prepare(cfg), "sample": lambda: sample(cfg, a.workers), "template": lambda: template(cfg),
         "detect": lambda: detect(cfg), "graph": lambda: build_graph(cfg), "write": lambda: export(cfg, a.out),
         "signals": lambda: _signals(cfg, a.out, a.rules)}[st]()


def _signals(cfg, out, rules):
    from . import signals as SG
    SG.build(cfg, out, rules, log=lambda m: log(cfg, m))   # config `corrections` (incl. --corrections) already merged


if __name__ == "__main__":
    sys.exit(main())
