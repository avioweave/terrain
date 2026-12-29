"""Open rail map data for a region: the guide lines the detector searches around, plus bridge evidence.

Every source here is public domain (US DOT / FRA / FHWA, via the BTS National Transportation Atlas Database) or ODbL
(OpenStreetMap). Results are cached as GeoJSON (WGS84) under the cache dir; nothing here is imagery.

  osm_rail        OpenStreetMap railway=rail|disused|abandoned ways (with service/usage/bridge tags and node ids) and
                  railway=switch|buffer_stop|railway_crossing nodes                                   (ODbL)
  narn_lines      FRA North American Rail Network lines (NET: M main, Y yard, S siding, I industry ...)  (public domain)
  narn_nodes      FRA NARN nodes                                                                       (public domain)
  crossings       FRA Highway-Rail Crossing Inventory points (position: at grade, RR under, RR over)   (public domain)
  nbi             FHWA National Bridge Inventory points (service on / under, features crossed)        (public domain)
"""
import json
import os
import time
import urllib.parse
import urllib.request

USER_AGENT = os.environ.get(
    "AVT_USER_AGENT", "avioweave-terrain/0.3 (+https://github.com/avioweave/terrain)")
NTAD = "https://services.arcgis.com/xOi1kZaI0eWDREZv/arcgis/rest/services/"
NTAD_LAYERS = {
    "narn_lines": "NTAD_North_American_Rail_Network_Lines",
    "narn_nodes": "NTAD_North_American_Rail_Network_Nodes",
    "crossings": "NTAD_Railroad_Grade_Crossings",
    "nbi": "NTAD_National_Bridge_Inventory",
}
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]

SOURCES = [
    {"name": "OpenStreetMap railway ways and nodes (Overpass)", "role": "mapped track guide, switches, bridge tags",
     "license": "ODbL-1.0", "credit": "\u00a9 OpenStreetMap contributors", "link": "https://www.openstreetmap.org/copyright"},
    {"name": "FRA North American Rail Network lines and nodes (BTS NTAD)", "role": "mapped track guide (main/yard/siding/industry)",
     "license": "Public domain (US government work)", "credit": "US DOT FRA / BTS NTAD", "link": "https://doi.org/10.21949/1528950"},
    {"name": "FRA Highway-Rail Crossing Inventory (BTS NTAD)", "role": "grade separations: railroad over / under the road",
     "license": "Public domain (US government work)", "credit": "US DOT FRA / BTS NTAD"},
    {"name": "FHWA National Bridge Inventory (BTS NTAD)", "role": "bridges carrying the railroad, and roads under it",
     "license": "Public domain (US government work)", "credit": "US DOT FHWA / BTS NTAD"},
    {"name": "USDA NAIP 4-band, 0.3 m", "role": "the imagery tracks are detected in (never stored or shipped)",
     "license": "Public domain (USDA FSA)", "credit": "USDA Farm Service Agency"},
]


def _get(url, data=None, tries=4):
    last = None
    for k in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT})
            return urllib.request.urlopen(req, timeout=180).read()
        except Exception as ex:  # noqa: BLE001
            last = ex
            time.sleep(5 * (k + 1))
    raise RuntimeError(f"fetch failed {url[:120]}: {last}")


def ntad(layer, bbox):
    """All features of an NTAD layer intersecting bbox (west, south, east, north), as GeoJSON features."""
    out, off = [], 0
    while True:
        p = {"where": "1=1", "geometry": ",".join(f"{v:.6f}" for v in bbox), "geometryType": "esriGeometryEnvelope",
             "inSR": 4326, "outSR": 4326, "spatialRel": "esriSpatialRelIntersects", "outFields": "*", "f": "geojson",
             "resultOffset": off, "resultRecordCount": 1000}
        d = json.loads(_get(NTAD + NTAD_LAYERS[layer] + "/FeatureServer/0/query?" + urllib.parse.urlencode(p)))
        feats = d.get("features", [])
        out += feats
        if len(feats) < 1000 and not d.get("exceededTransferLimit"):
            break
        off += len(feats)
    return out


def osm_rail(bbox):
    w, s, e, n = bbox
    q = f"""[out:json][timeout:120];
(way["railway"~"^(rail|disused|abandoned)$"]({s},{w},{n},{e});
 node["railway"~"^(switch|buffer_stop|railway_crossing|crossing|level_crossing)$"]({s},{w},{n},{e}););
out body geom qt;"""
    last = None
    for url in OVERPASS * 3:
        try:
            return json.loads(_get(url, data=urllib.parse.urlencode({"data": q}).encode(), tries=1))
        except Exception as ex:  # noqa: BLE001
            last = ex
            time.sleep(15)
    raise RuntimeError(f"overpass failed: {last}")


def osm_cross(bbox):
    """Roads and waterways within 60 m of any railway in bbox (what tracks cross: level crossings and bridges)."""
    w, s, e, n = bbox
    q = f"""[out:json][timeout:180];
way["railway"~"^(rail|disused)$"]({s},{w},{n},{e})->.r;
(way["highway"](around.r:60);way["waterway"~"^(river|stream|canal|drain|ditch)$"](around.r:60);
 way["natural"="water"](around.r:60););
out body geom qt;"""
    last = None
    for url in OVERPASS * 3:
        try:
            return json.loads(_get(url, data=urllib.parse.urlencode({"data": q}).encode(), tries=1))
        except Exception as ex:  # noqa: BLE001
            last = ex
            time.sleep(15)
    raise RuntimeError(f"overpass failed: {last}")


def osm_to_geojson(raw):
    feats = []
    for el in raw.get("elements", []):
        t = el.get("tags", {})
        if el["type"] == "way" and el.get("geometry"):
            feats.append({"type": "Feature", "id": f"w{el['id']}",
                          "geometry": {"type": "LineString", "coordinates": [[g["lon"], g["lat"]] for g in el["geometry"]]},
                          "properties": {"osm_way": el["id"], "nodes": el.get("nodes", []), **t}})
        elif el["type"] == "node":
            feats.append({"type": "Feature", "id": f"n{el['id']}", "geometry": {"type": "Point", "coordinates": [el["lon"], el["lat"]]},
                          "properties": {"osm_node": el["id"], **t}})
    return {"type": "FeatureCollection", "features": feats}


# ------------------------------------------------------------------------------- signals / crossing-safety facts
# The full FRA Highway-Rail Crossing Inventory (Form 6180.71, current record per crossing) on data.transportation.gov:
# unlike the NTAD point layer it lists the warning devices, whether the track is signaled, timetable speed and train
# counts. Public domain (US government work).
FRA_INVENTORY = "https://data.transportation.gov/resource/m2f8-22s6.json"
# Fields kept from the inventory. Phone numbers, free-text narratives (they can name people or places), agency
# contacts and, for private crossings, the road/street name (it can be an owner's name) are dropped.
FRA_KEEP = (
    "crossingid", "reasondescription", "revisiondate", "crossingtype", "crossingposition", "crossingpurpose",
    "crossingclosed", "railroadcode", "railroadname", "railroaddivision", "railroadsubdivision", "branchname",
    "linesegment", "railroadmilepostprefix", "railroadmilepostnumber", "nearesttimetablestation",
    "maximumtimetablespeed", "minimumspeedrangeovercrossing", "maximumspeedrangeovercrossing",
    "totaldaylightthrutrains", "totalnighttimethrutrains", "totalswitchingtrains", "trainsperweek",
    "movementsperday", "numberofmaintracks", "numberofsidingtracks", "numberofyardtracks",
    "numberofindustrytracks", "numberoftransittracks", "othertrack", "typeoftrainservice1", "tracksignaled",
    "traindetection1", "whistleban", "waysidehorn", "signsorsignals", "numbercrossbuckassemblies",
    "numberstopsigns", "numberyieldsigns", "advancewarnings", "advancewarningtext1", "enssigndisplayed",
    "privatecrossingsigns", "othermutcdsigns", "othermutcdsignstypetext1", "countroadwaygatearms",
    "countpedestriangatearms", "gateconfiguration", "countcantileveroverlane", "countcantilevernolane",
    "cantileveredtypestructure", "countflashinglightpair", "countmastmountedflashinglight",
    "mastmountedflashinglighttype", "countotherflashinglights", "numberofbells", "crossingilluminated",
    "highwaypaved", "highwaysystem", "roadatcrossingtype", "publicaccess", "developmenttype", "highwayspeedlimit",
    "smallestcrossingangle", "hwytrafficsgnlinterconn", "latitude", "longitude", "latlongsource", "url",
    "statename", "countyname")
OSM_RAIL_DETAIL_NODES = "signal|milestone|derail|crossing|level_crossing|railway_crossing|switch|buffer_stop|owner_change"


def fra_inventory(state, county):
    """Current FRA crossing inventory records for one county (statename / countyname as FRA spells them)."""
    out, off = [], 0
    while True:
        q = urllib.parse.urlencode({"statename": state, "countyname": county, "$limit": 1000, "$offset": off,
                                    "$order": "crossingid"})
        rows = json.loads(_get(FRA_INVENTORY + "?" + q))
        out += rows
        if len(rows) < 1000:
            return out
        off += len(rows)


def scrub_fra(r):
    """Keep FRA_KEEP; drop the road name of private crossings (it can be an owner's name)."""
    keep = {k: r[k] for k in FRA_KEEP if r.get(k) not in (None, "")}
    if r.get("crossingtype") == "Public":
        for k in ("street", "highwayname"):
            if r.get(k):
                keep[k] = r[k]
    return keep


def osm_rail_detail(bbox):
    """OSM railway detail nodes (signals, mileposts, derails, crossings with crossing:* tags) in bbox."""
    w, s, e, n = bbox
    q = f"""[out:json][timeout:120];
(node["railway"~"^({OSM_RAIL_DETAIL_NODES})$"]({s},{w},{n},{e});
 node["railway:signal:direction"]({s},{w},{n},{e});
 node["crossing:barrier"]({s},{w},{n},{e}););
out body qt;"""
    last = None
    for url in OVERPASS * 3:
        try:
            return json.loads(_get(url, data=urllib.parse.urlencode({"data": q}).encode(), tries=1))
        except Exception as ex:  # noqa: BLE001
            last = ex
            time.sleep(15)
    raise RuntimeError(f"overpass failed: {last}")


SAFETY_SOURCES = [
    {"name": "FRA Highway-Rail Crossing Inventory, current records (data.transportation.gov m2f8-22s6)",
     "role": "crossing warning devices, track signaled yes/no, timetable speed, mileposts, train counts, quiet zones",
     "license": "Public domain (US government work)", "credit": "US DOT Federal Railroad Administration",
     "link": "https://data.transportation.gov/d/m2f8-22s6"},
    {"name": "OpenStreetMap railway detail nodes (Overpass)", "role": "mapped signals, mileposts, derails, crossing tags",
     "license": "ODbL-1.0", "credit": "\u00a9 OpenStreetMap contributors", "link": "https://www.openstreetmap.org/copyright"},
]


def fetch_safety(bbox, cache, counties, refresh=False):
    """FRA inventory records for every (state, county) in `counties` plus OSM rail detail nodes, cached as
    cache/fra_inventory.json and cache/osm_rail_detail.geojson. Returns {"fra_inventory": [...], "osm_detail": FC}."""
    os.makedirs(cache, exist_ok=True)
    out = {}
    path = os.path.join(cache, "fra_inventory.json")
    if os.path.exists(path) and not refresh:
        out["fra_inventory"] = json.load(open(path))["records"]
    else:
        recs = []
        for st, co in sorted(counties):
            recs += [scrub_fra(r) for r in fra_inventory(st, co)]
        json.dump({"fetched_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "counties": sorted(counties),
                   "source": FRA_INVENTORY, "records": recs}, open(path + ".tmp", "w"))
        os.replace(path + ".tmp", path)
        out["fra_inventory"] = recs
    path = os.path.join(cache, "osm_rail_detail.geojson")
    if os.path.exists(path) and not refresh:
        out["osm_detail"] = json.load(open(path))
    else:
        fc = osm_to_geojson(osm_rail_detail(bbox))
        fc["fetched_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        json.dump(fc, open(path + ".tmp", "w"))
        os.replace(path + ".tmp", path)
        out["osm_detail"] = fc
    return out


def fetch_all(bbox, cache, refresh=False):
    """Fetch (or load cached) every guide source for bbox into cache/<name>.geojson; returns {name: FeatureCollection}."""
    os.makedirs(cache, exist_ok=True)
    out = {}
    for name in ["osm_rail", "osm_cross", *NTAD_LAYERS]:
        path = os.path.join(cache, name + ".geojson")
        if os.path.exists(path) and not refresh:
            out[name] = json.load(open(path))
            continue
        if name == "osm_rail":
            fc = osm_to_geojson(osm_rail(bbox))
        elif name == "osm_cross":
            fc = osm_to_geojson(osm_cross(bbox))
        else:
            fc = {"type": "FeatureCollection", "features": ntad(name, bbox)}
            for f in fc["features"]:      # railroad company phone numbers are not needed downstream
                for k in [k for k in f["properties"] if "Telephone" in k or "PHONE" in k.upper()]:
                    f["properties"].pop(k, None)
        fc["fetched_utc"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        fc["bbox"] = list(bbox)
        json.dump(fc, open(path + ".tmp", "w"))
        os.replace(path + ".tmp", path)
        out[name] = fc
    return out
