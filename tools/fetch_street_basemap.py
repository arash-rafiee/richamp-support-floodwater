#!/usr/bin/env python3
"""
Download the master basemap: one georeferenced grayscale street map of the
Rhode Island area, from which every map graph and the water video cut the
window they show (basemap.py). Any --backgroundChoice region inside it needs
no picture of its own; a region is just its four edges in generateGraphs.py.

Source: USGS The National Map, USGSTopo tiles (public domain). The tiles are
fetched at several zoom levels (default 11, 12 and 13, about 57, 29 and 14 m a
pixel here), joined, and their rows resampled from Web Mercator to equal steps
of latitude, so each image is a plain lon/lat grid: column and row map
linearly to longitude and latitude. The colors are turned into gray: the
brightness of the map, with water set to a darker gray so it stands apart
from land.

Writes, in maps/ (commit them so the cluster needs no internet):
    RhodeIslandBasemap_z<level>.png   one gray image per zoom level
    RhodeIslandBasemap_z<level>.pgw   world file, so GIS tools open it in place (EPSG:4326)
    basemap.json                      the box, the levels and the credit line basemap.py reads

With --borders it instead writes StateBorders.json: the land and water
borders shared by two states (Census TIGERweb state polygons), which the video
draws as dashed lines because the basemap's own state lines are too faint at
video size. Coastlines are left out; the video draws its own from the mesh.

Examples (on a machine with internet):
    python tools/fetch_street_basemap.py
    python tools/fetch_street_basemap.py --levels 11 12 13 14
    python tools/fetch_street_basemap.py --borders

Requires: numpy Pillow (standard library for the download)
"""
import argparse
import concurrent.futures
import io
import json
import math
import os
import subprocess
import tempfile
import urllib.parse
import urllib.request

import numpy as np
from PIL import Image

TILES = "https://basemap.nationalmap.gov/arcgis/rest/services/USGSTopo/MapServer/tile/{z}/{y}/{x}"
STATES_SERVICE = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/State_County/MapServer/0/query"
CREDIT = "Basemap: USGS The National Map"
NAME = "RhodeIslandBasemap"
# Every Rhode Island-area region in generateGraphs.py (New London to Sakonnet, Watch Hill to Woonsocket)
BOX = (-72.32, 40.99, -70.99, 42.05)   # west, south, east, north
WATER = np.array([203, 231, 255], dtype=np.float32)   # USGSTopo water fill
WATER_GRAY = 200        # water's gray (land is about 246)
WATER_TOLERANCE = 40    # color distance over which a pixel blends from water to its own brightness


def download(url):
    """Bytes at url; some networks reset Python's TLS handshake with these servers, so fall back to curl."""
    try:
        with urllib.request.urlopen(url, timeout=300) as response:
            return response.read()
    except OSError as error:
        print("Python download failed (" + str(error) + "); trying curl", flush=True)
        return subprocess.run(["curl", "-sSf", "-m", "300", url], check=True, capture_output=True).stdout


def tilePixel(lon, lat, z):
    """Global Web Mercator pixel (x, y) of lon/lat at zoom z (256-pixel tiles, y down from the north)."""
    size = 256 * 2 ** z
    x = (lon + 180) / 360 * size
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * size
    return x, y


def fetchTile(z, x, y, cache):
    path = os.path.join(cache, f"{z}_{y}_{x}.png")
    if not os.path.exists(path):
        data = download(TILES.format(z=z, y=y, x=x))
        Image.open(io.BytesIO(data)).verify()
        with open(path + ".part", "wb") as file:
            file.write(data)
        os.replace(path + ".part", path)
    return np.asarray(Image.open(path).convert("RGB"))


def gray(rgb):
    """Brightness of the map, with water pulled to WATER_GRAY (edges blend by color distance)."""
    rgb = rgb.astype(np.float32)
    level = rgb @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    weight = np.clip(1 - np.linalg.norm(rgb - WATER, axis=-1) / WATER_TOLERANCE, 0, 1)
    return level + weight * (WATER_GRAY - level)


def buildLevel(z, box, cache, outDir):
    west, south, east, north = box
    x0, y0 = tilePixel(west, north, z)
    x1, y1 = tilePixel(east, south, z)
    tx0, ty0, tx1, ty1 = int(x0 // 256), int(y0 // 256), int(x1 // 256), int(y1 // 256)
    jobs = [(x, y) for y in range(ty0, ty1 + 1) for x in range(tx0, tx1 + 1)]
    print(f"zoom {z}: {len(jobs)} tiles", flush=True)
    mosaic = np.zeros(((ty1 - ty0 + 1) * 256, (tx1 - tx0 + 1) * 256), dtype=np.float32)
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        tiles = pool.map(lambda job: (job, fetchTile(z, job[0], job[1], cache)), jobs)
        for (x, y), tile in tiles:
            mosaic[(y - ty0) * 256:(y - ty0 + 1) * 256, (x - tx0) * 256:(x - tx0 + 1) * 256] = gray(tile)

    # Output grid: columns at even steps of longitude (Mercator x is linear in longitude),
    # rows at even steps of latitude; each output pixel is read from the Mercator mosaic
    width = int(round(x1 - x0))
    height = int(round(y1 - y0))
    lons = west + (np.arange(width) + 0.5) * (east - west) / width
    lats = north - (np.arange(height) + 0.5) * (north - south) / height
    cols = np.array([tilePixel(lon, north, z)[0] for lon in lons]) - tx0 * 256 - 0.5
    rows = np.array([tilePixel(west, lat, z)[1] for lat in lats]) - ty0 * 256 - 0.5
    def weights(positions, limit):
        positions = np.clip(positions, 0, limit - 1)
        low = np.floor(positions).astype(int)
        return low, np.minimum(low + 1, limit - 1), (positions - low).astype(np.float32)
    c0, c1, cw = weights(cols, mosaic.shape[1])
    r0, r1, rw = weights(rows, mosaic.shape[0])
    across = mosaic[:, c0] * (1 - cw) + mosaic[:, c1] * cw
    image = across[r0] * (1 - rw[:, None]) + across[r1] * rw[:, None]

    fileName = f"{NAME}_z{z}.png"
    output = os.path.join(outDir, fileName)
    Image.fromarray(np.clip(image + 0.5, 0, 255).astype(np.uint8)).save(output, optimize=True)
    dx, dy = (east - west) / width, (north - south) / height
    with open(os.path.splitext(output)[0] + ".pgw", "w") as file:   # centre of the top-left pixel
        file.write(f"{dx!r}\n0\n0\n{-dy!r}\n{west + dx / 2!r}\n{north - dy / 2!r}\n")
    print(f"Wrote {output}: {width} x {height} px, {os.path.getsize(output) // 1024} KB", flush=True)
    return {"zoom": z, "file": fileName, "width": width, "height": height}


def writeStateBorders(output, box):
    """Save the borders shared by two states inside box [west, south, east, north] as lon/lat polylines."""
    import json
    from collections import defaultdict
    query = urllib.parse.urlencode({
        "geometry": ",".join(str(value) for value in box), "geometryType": "esriGeometryEnvelope", "inSR": 4326,
        "spatialRel": "esriSpatialRelIntersects", "outFields": "STUSAB", "outSR": 4326,
        "returnGeometry": "true", "f": "geojson",
    })
    features = json.loads(download(STATES_SERVICE + "?" + query))["features"]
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
    parser.add_argument("--borders", action="store_true", help="write StateBorders.json instead of the basemap")
    parser.add_argument("--box", type=float, nargs=4, metavar=("WEST", "SOUTH", "EAST", "NORTH"),
                        help=f"area (default {BOX} for the basemap, -76 38.5 -69 43 for --borders)")
    parser.add_argument("--levels", type=int, nargs="+", default=[11, 12, 13], help="USGS zoom levels to save")
    parser.add_argument("--cache", default=os.path.join(tempfile.gettempdir(), "usgs_topo_tiles"),
                        help="folder for downloaded tiles, so a rerun does not fetch them again")
    args = parser.parse_args()

    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if args.borders:
        writeStateBorders(os.path.join(repo, "StateBorders.json"), args.box or [-76.0, 38.5, -69.0, 43.0])
        return
    box = tuple(args.box or BOX)
    outDir = os.path.join(repo, "maps")
    os.makedirs(outDir, exist_ok=True)
    os.makedirs(args.cache, exist_ok=True)
    levels = [buildLevel(z, box, args.cache, outDir) for z in sorted(args.levels)]
    west, south, east, north = box
    index = {"source": "USGS The National Map, USGSTopo (public domain), " + TILES.split("/tile/")[0],
             "credit": CREDIT, "west": west, "east": east, "south": south, "north": north,
             "grid": "plain lon/lat (EPSG:4326): rows at even steps of latitude, row 0 at the north edge",
             "levels": levels}
    with open(os.path.join(outDir, "basemap.json"), "w") as file:
        json.dump(index, file, indent=2)
    print("Wrote", os.path.join(outDir, "basemap.json"), flush=True)


if __name__ == "__main__":
    main()
