"""
Background maps cut from the master basemap (maps/basemap.json, made by
tools/fetch_street_basemap.py): one georeferenced gray street map of the
Rhode Island area, saved at several zoom levels on a plain lon/lat grid.

crop(axis, height) returns the window [west, east, north, south] of a
--backgroundChoice region, resampled to about `height` rows from the coarsest
level that still has that many, or None when the region is not inside the
master map (the caller then uses the region's own picture).
"""
import json
import os

import numpy as np
from PIL import Image

Image.MAX_IMAGE_PIXELS = None   # the finest level is about 64 million pixels
MAPS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "maps")
INDEX = os.path.join(MAPS, "basemap.json")
_index = None
_images = {}


def index():
    """basemap.json, or None when no master map has been made."""
    global _index
    if _index is None:
        _index = json.load(open(INDEX)) if os.path.exists(INDEX) else {}
    return _index or None


def credit():
    info = index()
    return info["credit"] if info else ""


def covers(axis):
    info = index()
    if not info:
        return False
    west, east, north, south = axis
    return (info["west"] <= min(west, east) and max(west, east) <= info["east"]
            and info["south"] <= min(north, south) and max(north, south) <= info["north"])


def crop(axis, height=1400):
    """Gray map of axis [west, east, north, south] as floats 0..1, row 0 at the north edge,
    about `height` rows tall; None when the master map does not cover it."""
    if not covers(axis):
        return None
    info = index()
    west, east, north, south = axis
    west, east, south, north = min(west, east), max(west, east), min(north, south), max(north, south)
    levels = sorted(info["levels"], key=lambda level: level["height"])
    spanY = (info["north"] - info["south"])
    for level in levels:   # coarsest level with enough rows, else the finest
        if (north - south) / spanY * level["height"] >= height:
            break
    if level["file"] not in _images:
        _images[level["file"]] = Image.open(os.path.join(MAPS, level["file"]))
        _images[level["file"]].load()
    image = _images[level["file"]]
    # pixel edges of the window in this level (fractional; resize reads the exact box)
    px = lambda lon: (lon - info["west"]) / (info["east"] - info["west"]) * level["width"]
    py = lambda lat: (info["north"] - lat) / spanY * level["height"]
    box = (px(west), py(north), px(east), py(south))
    # always `height` rows: downsampled from a level with more, or smoothly enlarged from the
    # finest when the window is smaller than that (very small regions look soft)
    rows = int(height)
    cols = max(int(round(rows * (box[2] - box[0]) / (box[3] - box[1]))), 1)
    window = image.resize((cols, rows), Image.Resampling.LANCZOS, box=box)
    return np.asarray(window, dtype=np.float32) / 255.0
