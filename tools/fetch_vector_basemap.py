"""
Download and trim the vector basemap that basemap.py draws the map backgrounds from.

It covers the Coast Guard study area (Long Island to Cape Cod) and is saved to
maps/vector/:
  land.geojson.zip      land with the coastline and ponds cut out (USGS NHD 1:24,000
                        water, ~8 m detail; ponds and reservoirs over POND_KM2 only)
  county_lines.geojson  county boundaries on land (US Census)
  places.csv            towns and villages with their 2020 population, used to pick
                        the most important names (US Census, USGS GNIS)
  vector.json           the box, credit line and settings

Run it once (about an hour; the USGS server is slow and drops connections, so the
NHD tiles are cached and a rerun resumes):
    python tools/fetch_vector_basemap.py
    python tools/fetch_vector_basemap.py --borders     # also StateBorders.json for the water video

Needs geopandas and shapely (both in the floodwater env).
"""
import argparse
import csv
import io
import json
import math
import os
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections import defaultdict
from datetime import date

import numpy as np

BOX = (-73.75, 40.5, -69.85, 42.15)   # west, south, east, north
STATES = {"09": "CT", "25": "MA", "36": "NY", "44": "RI"}
NHD = "https://hydro.nationalmap.gov/arcgis/rest/services/nhd/MapServer"
TIGER = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb"
GNIS = "https://prd-tnm.s3.amazonaws.com/StagedProducts/GeographicNames/DomesticNames/DomesticNames_{}_Text.zip"
CARTOGRAPHIC_STATES = "https://www2.census.gov/geo/tiger/GENZ2023/shp/cb_2023_us_state_500k.zip"
CREDIT = "Map data: USGS NHD and GNIS, US Census"
TILE = 0.5           # NHD is fetched in tiles of this many degrees
DETAIL = 0.00008     # shapes are simplified to about 8 m
SEAM = 0.00003       # water is grown ~3 m to close the gaps between NHD pieces
POND_KM2 = 0.1       # ponds and reservoirs smaller than this stay land
SEA_KEEP = 0.02      # land more than ~2 km off the real shore is sea (NHD sea stops at the 3-mile state limit)
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "maps", "vector")


def download(url, tries=6):
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(url, timeout=180) as response:
                return response.read()
        except (urllib.error.URLError, OSError) as error:   # the USGS server often resets connections
            if attempt == tries - 1:
                raise RuntimeError(f"{url}: {error}")
            time.sleep(6 * (attempt + 1))


def query(service, layer, box, where="1=1", fields="*", offset=None, geometry=True, order="OBJECTID"):
    """All features of an ArcGIS layer inside box [west, south, east, north], as GeoJSON features."""
    features, start = [], 0
    while True:
        parameters = {"where": where, "geometry": ",".join(map(str, box)), "geometryType": "esriGeometryEnvelope",
                      "inSR": "4326", "outSR": "4326", "spatialRel": "esriSpatialRelIntersects", "outFields": fields,
                      "returnGeometry": str(geometry).lower(), "f": "geojson", "resultOffset": start,
                      "resultRecordCount": 1000, "geometryPrecision": 5}
        if offset:
            parameters["maxAllowableOffset"] = offset
        if order:   # paging is only stable in a fixed order
            parameters["orderByFields"] = order
        answer = json.loads(download(f"{service}/{layer}/query?" + urllib.parse.urlencode(parameters)))
        if "error" in answer:
            raise RuntimeError(answer["error"])
        page = answer.get("features", [])
        features += page
        if len(page) < 1000:
            return features
        start += 1000


def cached(path, make):
    if not os.path.exists(path):
        data = make()
        with open(path + ".part", "wb") as file:
            file.write(data if isinstance(data, bytes) else json.dumps(data).encode())
        os.replace(path + ".part", path)
    with open(path, "rb") as file:
        return file.read()


def waterTiles(cache):
    west, south, east, north = BOX
    tiles = [(round(x, 3), round(y, 3), round(min(x + TILE, east), 3), round(min(y + TILE, north), 3))
             for x in np.arange(west, east, TILE) for y in np.arange(south, north, TILE)]
    features = {}
    for number, tile in enumerate(tiles, 1):
        path = os.path.join(cache, f"tile_{tile[0]}_{tile[1]}.json")
        if not os.path.exists(path):
            print(f"NHD tile {number}/{len(tiles)} {tile}", flush=True)
        # sea, bays, rivers and canals (Area layer), then lakes, reservoirs and estuaries (Waterbody layer)
        tileFeatures = json.loads(cached(path, lambda: query(NHD, 9, tile, "FTYPE IN (445,460,312,336)", "OBJECTID,FTYPE", DETAIL) +
                                         query(NHD, 12, tile, "FTYPE IN (390,436,493) AND AREASQKM>=0.005",
                                               "OBJECTID,FTYPE,AREASQKM", DETAIL)))
        for feature in tileFeatures:   # tiles overlap: each feature once
            features[(feature["properties"].get("FTYPE"), feature["properties"].get("OBJECTID"))] = feature
    return list(features.values())


def buildLand(cache):
    import geopandas
    import shapely
    from shapely.geometry import box, shape
    from shapely.ops import unary_union
    water = []
    for feature in waterTiles(cache):
        properties = feature["properties"]
        if not feature.get("geometry"):
            continue
        if properties.get("FTYPE") in (390, 436) and (properties.get("AREASQKM") or 0) < POND_KM2:
            continue
        water.append(shape(feature["geometry"]).buffer(0))
    print(len(water), "water shapes kept", flush=True)
    water = unary_union(water).buffer(SEAM, quad_segs=1, join_style="mitre")
    stateFeatures = json.loads(cached(os.path.join(cache, "states.json"), lambda: query(
        f"{TIGER}/State_County/MapServer", 0, BOX, f"STATE IN ({','.join(repr(s) for s in STATES)})", "NAME", DETAIL, order=None)))
    states = unary_union([shape(f["geometry"]).buffer(0) for f in stateFeatures if f.get("geometry")])
    cartographic = os.path.join(cache, "cb_2023_us_state_500k.zip")
    cached(cartographic, lambda: download(CARTOGRAPHIC_STATES))
    shore = geopandas.read_file("zip://" + cartographic)
    shore = unary_union(shore[shore.STATEFP.isin(list(STATES))].to_crs(4326).geometry.buffer(0)).buffer(SEA_KEEP)
    print("cutting the water out of the land", flush=True)
    land = states.difference(water).intersection(shore).intersection(box(*BOX)).simplify(SEAM).buffer(0)
    return shapely.set_precision(land, 0.00001)   # 5 decimals, stays valid


def buildCountyLines(land):
    import shapely
    from shapely.geometry import shape, mapping
    counties = query(f"{TIGER}/State_County/MapServer", 1, BOX, f"STATE IN ({','.join(repr(s) for s in STATES)})",
                     "NAME,STATE", 0.0006, order=None)
    features = []
    for county in counties:
        lines = shape(county["geometry"]).boundary.simplify(0.0005).intersection(land)   # county lines on land only
        lines = shapely.set_precision(lines, 0.00001)
        if not lines.is_empty:
            features.append({"type": "Feature", "properties": {"name": county["properties"]["NAME"]},
                             "geometry": mapping(lines)})
    return {"type": "FeatureCollection", "features": features}


def buildPlaces(cache):
    """Census towns and places with their 2020 population, then GNIS villages (no population)."""
    west, south, east, north = BOX
    where = f"STATE IN ({','.join(repr(s) for s in STATES)}) AND POP100>0"
    towns = {}
    for layer in (20, 26, 28):   # county subdivisions (New England towns), incorporated places, census designated places
        for feature in query(f"{TIGER}/tigerWMS_Census2020/MapServer", layer, BOX, where,
                             "BASENAME,NAME,POP100,INTPTLAT,INTPTLON,STATE", geometry=False):
            p = feature["properties"]
            if p["STATE"] == "36" and p["NAME"].endswith(" town"):
                continue   # New York towns are large areas, not places
            key = (p["BASENAME"], p["STATE"])
            if key not in towns or p["POP100"] > towns[key][1]:
                towns[key] = (p["BASENAME"], int(p["POP100"]), float(p["INTPTLON"]), float(p["INTPTLAT"]))
    rows = list(towns.values())
    known = {row[0] for row in rows}
    for code in STATES.values():
        archive = zipfile.ZipFile(io.BytesIO(cached(os.path.join(cache, f"DomesticNames_{code}_Text.zip"),
                                                    lambda code=code: download(GNIS.format(code)))))
        text = archive.open([n for n in archive.namelist() if n.endswith(".txt")][0])
        for p in csv.DictReader(io.TextIOWrapper(text, encoding="utf-8"), delimiter="|"):
            if p["feature_class"] != "Populated Place" or "(historical)" in p["feature_name"] or p["feature_name"] in known:
                continue
            try:
                lon, lat = float(p["prim_long_dec"]), float(p["prim_lat_dec"])
            except ValueError:
                continue
            if west < lon < east and south < lat < north:
                rows.append((p["feature_name"], 0, lon, lat))
                known.add(p["feature_name"])
    rows.sort(key=lambda row: -row[1])
    return rows


def writeStateBorders(output, box):
    """Save the borders shared by two states inside box [west, south, east, north] as lon/lat polylines."""
    query_ = urllib.parse.urlencode({
        "geometry": ",".join(str(value) for value in box), "geometryType": "esriGeometryEnvelope", "inSR": 4326,
        "spatialRel": "esriSpatialRelIntersects", "outFields": "STUSAB", "outSR": 4326,
        "returnGeometry": "true", "f": "geojson",
    })
    features = json.loads(download(f"{TIGER}/State_County/MapServer/0/query?" + query_))["features"]
    # The state polygons share vertices along common borders, so an edge that
    # belongs to two states is a border and one that belongs to one is coast.
    point = lambda coordinate: (round(coordinate[0], 6), round(coordinate[1], 6))
    owners = defaultdict(set)
    for feature in features:
        geometry = feature["geometry"]
        polygons = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
        for polygon in polygons:
            for ring in polygon:
                for start, end in zip(ring, ring[1:]):
                    if point(start) != point(end):
                        owners[frozenset((point(start), point(end)))].add(feature["properties"]["STUSAB"])
    neighbors = defaultdict(list)
    for edge, states in owners.items():
        if len(states) > 1:
            start, end = tuple(edge)
            neighbors[start].append(end)
            neighbors[end].append(start)
    # Chain the border edges into polylines, starting from line ends first
    used = set()
    lines = []
    for start in sorted(neighbors, key=lambda vertex: len(neighbors[vertex]) == 2):
        for nextVertex in neighbors[start]:
            if frozenset((start, nextVertex)) in used:
                continue
            line = [start]
            current = start
            while True:
                used.add(frozenset((current, nextVertex)))
                line.append(nextVertex)
                current = nextVertex
                options = [vertex for vertex in neighbors[current] if frozenset((current, vertex)) not in used]
                if len(neighbors[current]) != 2 or not options:
                    break
                nextVertex = options[0]
            lines.append([list(vertex) for vertex in line])
    with open(output, "w") as file:
        json.dump({"source": "US Census TIGERweb state boundaries", "box": list(box), "lines": lines}, file)
    print("Wrote", output, len(lines), "border lines,", sum(len(line) for line in lines), "points", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cache", default=os.path.join(tempfile.gettempdir(), "vector_basemap_cache"),
                        help="folder for the downloaded NHD tiles and name lists (a rerun resumes from it)")
    parser.add_argument("--out", default=OUT, help="output folder (default maps/vector)")
    parser.add_argument("--borders", action="store_true", help="also write StateBorders.json for the water video")
    args = parser.parse_args()
    os.makedirs(args.cache, exist_ok=True)
    os.makedirs(args.out, exist_ok=True)
    from shapely.geometry import mapping

    land = buildLand(args.cache)
    landJson = json.dumps({"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {}, "geometry": mapping(land)}]})
    with zipfile.ZipFile(os.path.join(args.out, "land.geojson.zip"), "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("land.geojson", landJson)
    with open(os.path.join(args.out, "county_lines.geojson"), "w") as file:
        json.dump(buildCountyLines(land), file)
    with open(os.path.join(args.out, "places.csv"), "w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["name", "population", "lon", "lat"])
        for name, population, lon, lat in buildPlaces(args.cache):
            writer.writerow([name, population, f"{lon:.5f}", f"{lat:.5f}"])
    with open(os.path.join(args.out, "vector.json"), "w") as file:
        json.dump({"box": list(BOX), "credit": CREDIT, "pond_km2": POND_KM2, "detail_deg": DETAIL,
                   "made": date.today().isoformat()}, file, indent=1)
    for name in sorted(os.listdir(args.out)):
        print(f"{name:24s} {os.path.getsize(os.path.join(args.out, name)) / 1e6:6.2f} MB", flush=True)
    if args.borders:
        writeStateBorders(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "StateBorders.json"),
                          (-76.0, 38.5, -69.0, 43.0))
    return 0


if __name__ == "__main__":
    sys.exit(main())
