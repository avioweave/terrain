"""Roads + markings for pilot boxes: extract, match against the decals catalog, write JSON results and review images.

usage: python -m avt.roads_pipeline run <name>... --data DIR --out DIR --decals PATH [--review DIR]
       python -m avt.roads_pipeline proposals <name>... --data DIR --out DIR --decals PATH
                                                    (cluster unmatched candidates across boxes)
       python -m avt.roads_pipeline package <name>... --data DIR --out DIR --package DIR
                                                    (cells/z11/<x>/<y>/roads.pmtiles and markings.pmtiles)

--decals is a checkout of avioweave-decals (its Python package and catalog/catalog.json are used). Without it the
symbol matching step is skipped and every symbol blob is reported as an unmatched candidate.
"""
import argparse
import json
import os
import sys
import time

import numpy as np

from . import markings as M
from . import roads as R


def load_decals(path):
    if not path:
        return None, None
    sys.path.insert(0, os.path.abspath(path))
    import avioweave_decals as D  # noqa: E402
    cat = D.load_catalog(os.path.join(path, "catalog", "catalog.json"))
    return cat, D


def run_box(name, data, out, cat, D, log=print):
    t0 = time.time()
    box = R.extract_box(name, data, f"{data}/{name}.imgonly.npy", log=log)
    runs = []
    for r in box["segments"]:
        runs += M.line_runs(r)
    if cat is None:
        cat = {"_by_id": {}, "items": []}

        def matcher(*a, **k):
            return []
    else:
        matcher = D.match
    inst, cands, stats, pm = M.detect_blobs(box["naip"], box["segments"], box["areas"], cat, matcher, runs=runs,
                                             log=log)
    stats["line_runs"] = len(runs)
    stats["seconds"] = round(time.time() - t0, 1)
    result = {"name": name, "crs": box["crs"], "bbox_wgs84": box["meta"]["bbox_wgs84"],
              # "naip" keeps its name for compatibility; "source" says which imagery it really is (naip / vbmp)
              "naip": {"source": box["meta"].get("source", "naip"), "year": box["meta"]["year"],
                       "resolution_m": box["meta"]["resolution_m"],
                       "items": [i["item_id"] for i in box["meta"]["items"]]},
              "segments": [R.public_segment(r) for r in box["segments"]],
              "areas": [{"fid": a["fid"], "kind": a["kind"], "refined": a["refined"],
                         "reason": a.get("reason"), "area_m2": round(a["poly"].area, 1),
                         "rings": [[[round(x, 2), round(y, 2)] for x, y in a["poly"].exterior.coords]]
                         if a["poly"].geom_type == "Polygon" else
                         [[[round(x, 2), round(y, 2)] for x, y in g.exterior.coords] for g in a["poly"].geoms]}
                        for a in box["areas"]],
              "line_runs": runs, "instances": inst, "stats": stats,
              "catalog_version": cat.get("version") if cat else None}
    os.makedirs(out, exist_ok=True)
    json.dump(result, open(f"{out}/{name}.roads.json", "w"))
    np.savez_compressed(f"{out}/{name}.candidates.npz",
                        meta=json.dumps([{k: v for k, v in c.items() if k != "mask"} for c in cands]),
                        **{f"m{i}": c["mask"].astype(np.uint8) for i, c in enumerate(cands)})
    log(f"{name}: {json.dumps(stats)}")
    return result, box, pm


def proposals(out, D, names, min_members=3, min_area=1.0, min_length=1.5, max_fill=0.55, top=40):
    """Cluster unmatched candidates from all boxes; write new-shape-proposals.json (never auto-added).

    Only symbol-like blobs are considered: at least `min_area` m2 and `min_length` m long, and made of strokes
    (area / bounding box <= `max_fill`); smaller blobs are a few pixels and all look alike, solid ones are cars."""
    descs, refs = [], []
    skipped = 0
    for n in names:
        p = f"{out}/{n}.candidates.npz"
        if not os.path.exists(p):
            continue
        z = np.load(p)
        meta = json.loads(str(z["meta"]))
        rj = f"{out}/{n}.roads.json"
        res_m = json.load(open(rj))["naip"]["resolution_m"] if os.path.exists(rj) else 0.3
        for i, m in enumerate(meta):
            d = D.describe(z[f"m{i}"].astype(np.float32), res_m)
            if d is None:
                continue
            fill = d["area_m2"] / max(d["length_m"] * d["width_m"], 1e-6)
            if d["area_m2"] < min_area or d["length_m"] < min_length or fill > max_fill:
                skipped += 1
                continue
            descs.append(d)
            refs.append(dict(m, box=n, index=i))
    groups = D.cluster(descs) if descs else []
    props = []
    for g in groups[:top]:
        if len(g) < min_members:
            continue
        mean = np.mean([descs[i]["grid"] for i in g], axis=0)
        props.append({"members": len(g), "boxes": sorted({refs[i]["box"] for i in g}),
                      "median_length_m": round(float(np.median([descs[i]["length_m"] for i in g])), 2),
                      "median_width_m": round(float(np.median([descs[i]["width_m"] for i in g])), 2),
                      "colors": sorted({refs[i]["color"] for i in g}),
                      "contexts": sorted({str(refs[i]["context"]) for i in g}),
                      "nearest_catalog": refs[g[0]].get("best"),
                      "mean_grid_24": [[round(float(v), 2) for v in row] for row in mean],
                      "examples": [{k: refs[i][k] for k in ("box", "x", "y", "area_m2")} for i in g[:8]]})
    report = {"note": "Proposed new catalog shapes from unmatched paint blobs, clustered across boxes. Review only: "
                      "nothing here is added to avioweave-decals automatically.",
              "candidates": len(descs), "skipped_small_or_solid": skipped, "clusters": len(groups),
              "proposals": props,
              "singletons": sum(1 for g in groups if len(g) == 1)}
    return report


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["run", "proposals", "package"])
    ap.add_argument("--package", help="map package directory (cells/ is written inside it)")
    ap.add_argument("names", nargs="*")
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--decals", default=os.environ.get("AVT_DECALS"))
    ap.add_argument("--all-symbols", action="store_true",
                    help="package: also write experimental road symbols (arrows, stop bars, crosswalks, words)")
    a = ap.parse_args(argv)
    if a.cmd == "package":
        from . import roadtiles
        results = [json.load(open(f"{a.out}/{n}.roads.json")) for n in a.names]
        from . import __version__
        meta = {"generator": f"avioweave-terrain {__version__}", "boxes": a.names,
                "catalog_version": results[0].get("catalog_version") if results else None}
        syms = None if a.all_symbols else roadtiles.PACKAGED_SYMBOLS
        meta["symbols"] = "all" if syms is None else list(syms)
        cells = roadtiles.build_layers(results, os.path.join(a.package, "cells"), meta, symbols=syms)
        frag = {"layers": {"roads": {"format": "pmtiles-mvt", "version": roadtiles.LAYER_FORMAT_VERSION,
                                     "zooms": list(roadtiles.ROADS_ZOOMS),
                                     "vector_layers": ["road_surface", "road_center", "road_color", "paved_area"]},
                           "markings": {"format": "pmtiles-mvt", "version": roadtiles.LAYER_FORMAT_VERSION,
                                        "zooms": list(roadtiles.MARKINGS_ZOOMS),
                                        "vector_layers": ["marking_line", "marking_symbol"],
                                        "catalog": "avioweave-decals", "catalog_version": meta["catalog_version"],
                                        "symbols": meta["symbols"]}},
                "cells": cells,
                "bytes": {L: sum(c[L]["bytes"] for c in cells.values() if L in c) for L in ("roads", "markings")}}
        json.dump(frag, open(os.path.join(a.package, "roads-layers.json"), "w"), indent=1)
        print(json.dumps(frag["bytes"]), len(cells), "cells")
        return
    cat, D = load_decals(a.decals)
    if a.cmd == "run":
        for n in a.names:
            run_box(n, a.data, a.out, cat, D)
    else:
        rep = proposals(a.out, D, a.names)
        json.dump(rep, open(f"{a.out}/new-shape-proposals.json", "w"), indent=1)
        print(json.dumps({k: rep[k] for k in ("candidates", "clusters", "singletons")}), len(rep["proposals"]))


if __name__ == "__main__":
    main()
