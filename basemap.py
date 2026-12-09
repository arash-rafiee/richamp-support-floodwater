"""
Map backgrounds drawn from the vector basemap in maps/vector/ (made by
tools/fetch_vector_basemap.py). It has two layers with the same four files:

  maps/vector/           detailed: the Coast Guard study area, Long Island to Cape
                         Cod Bay. USGS NHD coastline and ponds over 0.1 km2, county
                         lines (US Census), towns (US Census 2020, USGS GNIS).
  maps/vector/regional/  every other region (East Coast, Atlantic, Gulf, Florida,
                         Midwest, Hawaii): Natural Earth 1:10m coastline, big lakes,
                         state, province and country lines, cities.

A window inside the detailed box uses the detailed layer, any other window the
regional one.

crop(axis, height) draws the window [west, east, north, south] of a
--backgroundChoice region as a gray picture: land gray, water white, a thin
coastline and dashed boundary lines. Shapes are simplified to the pixel size,
so a wide window stays clean and a small one shows harbour detail.

picture(axis, fallback) is that gray map as the RGB picture the map graphs draw
(row 0 at the south edge), or the region's own picture file when no layer
covers the window.

label(ax, axis) writes the most important place names on a map, by population:
5 on a map 50 km wide or more, 3 at 10-50 km, 2 below that. Names that would
overlap other text are skipped for the next one in line.
"""
import csv
import json
import math
import os
import zipfile

import numpy as np

FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "maps", "vector")
LAYER_FOLDERS = (FOLDER, os.path.join(FOLDER, "regional"))   # first one that covers the window is used
LAND_GRAY = 0.85      # #d9d9d9
WATER_GRAY = 1.0      # white
COAST_GRAY = 0.30
BOUNDARY_COLOR = "#8c5a2b"
NAME_COLOR = "#111111"

_layers = None
_placements = {}   # label positions, worked out once per map size and reused for every frame


class _Layer:
    def __init__(self, folder):
        self.folder = folder
        with open(os.path.join(folder, "vector.json")) as file:
            self.info = json.load(file)
        self._land = self._boundaries = self._places = None

    def covers(self, axis):
        west, east, south, north = _window(axis)
        boxWest, boxSouth, boxEast, boxNorth = self.info["box"]
        return boxWest <= west and east <= boxEast and boxSouth <= south and north <= boxNorth

    def land(self):
        if self._land is None:
            from shapely.geometry import shape
            with zipfile.ZipFile(os.path.join(self.folder, "land.geojson.zip")) as archive:
                data = json.loads(archive.read("land.geojson"))
            self._land = shape(data["features"][0]["geometry"])
            if not self._land.is_valid:
                self._land = self._land.buffer(0)
        return self._land

    def boundaries(self):
        if self._boundaries is None:
            import shapely
            from shapely.geometry import shape
            path = os.path.join(self.folder, "boundaries.geojson")
            features = json.load(open(path))["features"] if os.path.exists(path) else []
            self._boundaries = shapely.union_all([shape(f["geometry"]) for f in features]) if features else False
        return self._boundaries or None

    def places(self):
        if self._places is None:
            with open(os.path.join(self.folder, "places.csv"), newline="", encoding="utf-8") as file:
                self._places = [(row["name"], int(row["population"]), float(row["lon"]), float(row["lat"]))
                                for row in csv.DictReader(file)]
        return self._places


def _allLayers():
    global _layers
    if _layers is None:
        _layers = [_Layer(folder) for folder in LAYER_FOLDERS if os.path.exists(os.path.join(folder, "vector.json"))]
    return _layers


def _layer(axis):
    """The layer that draws window axis [west, east, north, south], or None."""
    for layer in _allLayers():
        if layer.covers(axis):
            return layer
    return None


def covers(axis):
    return _layer(axis) is not None


def credit(axis=None):
    """The credit line of the layer that draws axis (of the detailed layer when axis is None)."""
    layer = _layer(axis) if axis is not None else (_allLayers() or [None])[0]
    return layer.info["credit"] if layer else ""


def _window(axis):
    west, east, north, south = axis
    return min(west, east), max(west, east), min(north, south), max(north, south)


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
    `height` rows tall and as wide as the window is on the ground; None when no layer covers it."""
    layer = _layer(axis)
    if layer is None:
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
    land = shapely.clip_by_rect(layer.land(), west - margin, south - margin, east + margin, north + margin)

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
    boundaries = layer.boundaries()
    if boundaries is not None:
        lines = shapely.clip_by_rect(boundaries, west - margin, south - margin, east + margin, north + margin).simplify(pixel / 2)
        segments = [np.asarray(part.coords) for part in shapely.get_parts(shapely.get_parts(lines))
                    if part.geom_type == "LineString" and len(part.coords) > 1]
        if segments:
            ax.add_collection(LineCollection(segments, colors=BOUNDARY_COLOR, linewidths=linePoints * 1.2,
                                             linestyles=(0, (5, 3))))
    canvas.draw()
    rgba = np.asarray(canvas.buffer_rgba())
    gray = rgba[..., :3].astype(np.float32).mean(axis=2) / 255.0   # boundary lines come out as darker gray
    return gray


def picture(axis, fallback=None, height=1400):
    """The background the map graphs draw with extent=axis: RGB, row 0 at the south edge.
    The gray vector map when a layer covers axis, else the picture file `fallback`."""
    gray = crop(axis, height)
    if gray is not None:
        return np.repeat(gray[::-1, :, None], 3, axis=2)
    if fallback and os.path.exists(fallback):
        import matplotlib.image
        return matplotlib.image.imread(fallback)
    raise FileNotFoundError(f"no vector basemap layer covers {axis} and no picture {fallback!r}; "
                            "widen REGION_BOX in tools/fetch_vector_basemap.py and rebuild")


def nameBudget(axis):
    """How many place names a map of this window shows: 5 when 50 km wide or more, 3 at 10-50 km, 2 below."""
    west, east, south, north = _window(axis)
    km = (east - west) * 111.32 * math.cos(math.radians((south + north) / 2))
    return 5 if km >= 50 else 3 if km >= 10 else 2


def label(ax, axis, fontsize=8, zorder=20):
    """Write the most important place names of window [west, east, north, south] on ax; returns them.
    The first call for a figure size measures the text against what is already on the map, which
    needs one full draw; later calls with the same figure and window reuse those positions."""
    layer = _layer(axis)
    if layer is None:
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
        inside = [p for p in layer.places() if west < p[2] < east and south < p[3] < north]
        # places by population, then villages (no population) nearest the middle first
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
