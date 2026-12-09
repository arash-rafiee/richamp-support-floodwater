"""
Map backgrounds drawn from the vector basemap in maps/vector/ (made by
tools/fetch_vector_basemap.py): land with the coastline and the ponds over
0.1 km2 (USGS NHD), county lines (US Census) and place names (US Census,
USGS GNIS) for the Coast Guard study area, Long Island to Cape Cod.

crop(axis, height) draws the window [west, east, north, south] of a
--backgroundChoice region as a gray picture: land gray, water white, a thin
coastline and dashed county lines. Shapes are simplified to the pixel size,
so a wide window stays clean and a small one shows harbour detail.

label(ax, axis) writes the most important place names on a map, by Census
2020 population: 5 on a map 50 km wide or more, 3 at 10-50 km, 2 below that.
Names that would overlap other text are skipped for the next one in line.

Both do nothing (crop returns None) for a region outside the vector basemap;
the caller then uses the region's own picture.
"""
import csv
import json
import math
import os
import zipfile

import numpy as np

FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "maps", "vector")
INFO = os.path.join(FOLDER, "vector.json")
LAND_GRAY = 0.85      # #d9d9d9
WATER_GRAY = 1.0      # white
COAST_GRAY = 0.30
COUNTY_COLOR = "#8c5a2b"
NAME_COLOR = "#111111"

_info = None
_land = None
_counties = None
_places = None
_placements = {}   # label positions, worked out once per map size and reused for every frame


def index():
    """vector.json, or None when the vector basemap has not been made."""
    global _info
    if _info is None:
        _info = json.load(open(INFO)) if os.path.exists(INFO) else {}
    return _info or None


def credit():
    info = index()
    return info["credit"] if info else ""


def covers(axis):
    info = index()
    if not info:
        return False
    west, east, north, south = axis
    boxWest, boxSouth, boxEast, boxNorth = info["box"]
    return (boxWest <= min(west, east) and max(west, east) <= boxEast
            and boxSouth <= min(north, south) and max(north, south) <= boxNorth)


def _window(axis):
    west, east, north, south = axis
    return min(west, east), max(west, east), min(north, south), max(north, south)


def _loadLand():
    global _land
    if _land is None:
        from shapely.geometry import shape
        with zipfile.ZipFile(os.path.join(FOLDER, "land.geojson.zip")) as archive:
            data = json.loads(archive.read("land.geojson"))
        _land = shape(data["features"][0]["geometry"])
        if not _land.is_valid:
            _land = _land.buffer(0)
    return _land


def _loadCounties():
    global _counties
    if _counties is None:
        import shapely
        from shapely.geometry import shape
        path = os.path.join(FOLDER, "county_lines.geojson")
        features = json.load(open(path))["features"] if os.path.exists(path) else []
        _counties = shapely.union_all([shape(f["geometry"]) for f in features]) if features else None
    return _counties


def _loadPlaces():
    global _places
    if _places is None:
        with open(os.path.join(FOLDER, "places.csv"), newline="", encoding="utf-8") as file:
            _places = [(row["name"], int(row["population"]), float(row["lon"]), float(row["lat"]))
                       for row in csv.DictReader(file)]
    return _places


def _polygons(geometry):
    import shapely
    parts = shapely.get_parts(shapely.get_parts(geometry))   # collections and multipolygons into polygons
    return [part for part in parts if part.geom_type == "Polygon" and not part.is_empty]


def _landPath(land, pixel, lonScale):
    """The land as one matplotlib path, simplified to the pixel size; specks and ponds under ~2 pixels dropped."""
    from matplotlib.path import Path
    from shapely.geometry import Polygon
    from shapely.geometry.polygon import orient
    smallest = (2 * pixel) ** 2 / lonScale   # in square degrees
    vertices, codes = [], []
    for polygon in _polygons(land):
        if polygon.area < smallest:
            continue
        holes = [ring for ring in polygon.interiors if Polygon(ring).area >= smallest]
        polygon = orient(Polygon(polygon.exterior, holes).simplify(pixel / 2), 1.0)
        for piece in _polygons(polygon):
            for ring in [piece.exterior, *piece.interiors]:
                xy = np.asarray(ring.coords)
                if len(xy) < 4:
                    continue
                vertices.append(xy)
                codes.append([Path.MOVETO] + [Path.LINETO] * (len(xy) - 2) + [Path.CLOSEPOLY])
    if not vertices:
        return None
    return Path(np.concatenate(vertices), np.concatenate(codes))


def crop(axis, height=1400):
    """Gray map of axis [west, east, north, south] as floats 0..1, row 0 at the north edge,
    `height` rows tall and as wide as the window is on the ground; None when the vector
    basemap does not cover it."""
    if not covers(axis):
        return None
    import shapely
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.collections import LineCollection
    from matplotlib.figure import Figure
    from matplotlib.patches import PathPatch
    west, east, south, north = _window(axis)
    lonScale = math.cos(math.radians((south + north) / 2))
    rows = int(height)
    cols = max(int(round(rows * (east - west) * lonScale / (north - south))), 1)
    pixel = (north - south) / rows   # degrees of latitude per pixel
    margin = 3 * pixel
    land = shapely.clip_by_rect(_loadLand(), west - margin, south - margin, east + margin, north + margin)

    dpi = 100
    fig = Figure(figsize=(cols / dpi, rows / dpi), dpi=dpi, facecolor=str(WATER_GRAY))
    canvas = FigureCanvasAgg(fig)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_axis_off()
    ax.set_xlim(west, east)
    ax.set_ylim(south, north)
    linePoints = max(0.6, rows / 1400) * 72 / dpi   # about one pixel, a little more on big pictures
    path = _landPath(land, pixel, lonScale)
    if path is not None:
        ax.add_patch(PathPatch(path, facecolor=str(LAND_GRAY), edgecolor=str(COAST_GRAY), linewidth=linePoints))
    counties = _loadCounties()
    if counties is not None:
        lines = shapely.clip_by_rect(counties, west - margin, south - margin, east + margin, north + margin).simplify(pixel / 2)
        segments = [np.asarray(part.coords) for part in shapely.get_parts(shapely.get_parts(lines))
                    if part.geom_type == "LineString" and len(part.coords) > 1]
        if segments:
            ax.add_collection(LineCollection(segments, colors=COUNTY_COLOR, linewidths=linePoints * 1.2,
                                             linestyles=(0, (5, 3))))
    canvas.draw()
    rgba = np.asarray(canvas.buffer_rgba())
    gray = rgba[..., :3].astype(np.float32).mean(axis=2) / 255.0   # county lines come out as darker gray
    return gray


def nameBudget(axis):
    """How many place names a map of this window shows: 5 when 50 km wide or more, 3 at 10-50 km, 2 below."""
    west, east, south, north = _window(axis)
    km = (east - west) * 111.32 * math.cos(math.radians((south + north) / 2))
    return 5 if km >= 50 else 3 if km >= 10 else 2


def label(ax, axis, fontsize=11, zorder=20):
    """Write the most important place names of window [west, east, north, south] on ax; returns them.
    The first call for a figure size measures the text against what is already on the map, which
    needs one full draw; later calls with the same figure and window reuse those positions."""
    if not covers(axis):
        return []
    from matplotlib import patheffects
    west, east, south, north = _window(axis)
    fig = ax.figure
    key = (west, east, south, north, tuple(np.round(fig.get_size_inches(), 3)), fig.dpi, fontsize,
           tuple(np.round(ax.get_position().bounds, 4)))
    halo = [patheffects.withStroke(linewidth=2.5, foreground="white")]
    style = dict(fontsize=fontsize, fontweight="bold", color=NAME_COLOR, va="center", ha="left",
                 path_effects=halo, zorder=zorder, clip_on=True)
    if key not in _placements:
        fig.canvas.draw()   # final positions of the map and of the text already on it
        renderer = fig.canvas.get_renderer()
        frame = ax.get_window_extent(renderer)
        taken = [text.get_window_extent(renderer) for text in ax.texts if text.get_visible() and text.get_text().strip()]
        centerLon, centerLat = (west + east) / 2, (south + north) / 2
        inside = [p for p in _loadPlaces() if west < p[2] < east and south < p[3] < north]
        # Census places by population, then villages (no population) nearest the middle first
        inside.sort(key=lambda p: (-p[1], (p[2] - centerLon) ** 2 + (p[3] - centerLat) ** 2))
        chosen, used = [], set()
        for name, population, lon, lat in inside:
            if len(chosen) >= nameBudget(axis):
                break
            if name in used:
                continue
            text = ax.text(lon, lat, "  " + name, **style)
            box = text.get_window_extent(renderer).expanded(1.08, 1.3)
            text.remove()
            if (box.x0 < frame.x0 or box.x1 > frame.x1 or box.y0 < frame.y0 or box.y1 > frame.y1
                    or any(box.overlaps(other) for other in taken)):
                continue
            chosen.append((name, lon, lat))
            taken.append(box)
            used.add(name)
        _placements[key] = chosen
    for name, lon, lat in _placements[key]:
        ax.plot(lon, lat, "o", markersize=3.5, color=NAME_COLOR, markeredgecolor="white", markeredgewidth=0.6,
                zorder=zorder, scalex=False, scaley=False)
        ax.text(lon, lat, "  " + name, **style)
    return [name for name, _, _ in _placements[key]]
