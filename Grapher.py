import os
import json
import math
import numpy as np
import matplotlib
import matplotlib.ticker
import matplotlib.pyplot as plt
import matplotlib.image as mpimg
import matplotlib.dates as mdates
import matplotlib.colors as mcolors
from matplotlib.cm import ScalarMappable
from matplotlib.figure import Figure
from matplotlib.tri import Triangulation
from matplotlib.patches import Patch, Rectangle
from datetime import datetime, timezone, timedelta
import imageio
import re
import gc
from geographiclib.geodesic import Geodesic
import basemap


SMALL_SIZE = 14
MEDIUM_SIZE = 18
BIGGER_SIZE = 22

plt.rc('font', size=SMALL_SIZE)          # controls default text sizes
plt.rc('axes', titlesize=SMALL_SIZE)     # fontsize of the axes title
plt.rc('axes', labelsize=MEDIUM_SIZE)    # fontsize of the x and y labels
plt.rc('xtick', labelsize=SMALL_SIZE)    # fontsize of the tick labels
plt.rc('ytick', labelsize=SMALL_SIZE)    # fontsize of the tick labels
plt.rc('legend', fontsize=SMALL_SIZE)    # legend fontsize
plt.rc('figure', titlesize=BIGGER_SIZE)  # fontsize of the figure title

_bannerInstalled = False
_bannerLines = None   # set by installFigureBanner; map movies stamp their one figure with it

# ---------------------------------------------------------------------------
# Output units (--unit). All data and calculations stay metric; imperial only
# changes what is shown: axis/colorbar labels and ticks, numbers in titles,
# the statistics table and CSV, and the map video scale bar.
# ---------------------------------------------------------------------------
UNIT_SYSTEM = "metric"
FEET_PER_METER = 3.28084
MPH_PER_MPS = 2.23694
INCHES_PER_MM = 1 / 25.4
# (label pattern, imperial replacement, factor), first match wins. Labels in
# degrees, seconds, 1/m^2s^2 or without a unit are left as they are.
UNIT_LABEL_RULES = [
    (r"\(m/s\)", "(mph)", MPH_PER_MPS),
    (r"Meters/Second", "Miles/Hour", MPH_PER_MPS),
    (r"\(mm/hr\)", "(in/hr)", INCHES_PER_MM),
    (r"\(mm\)", "(in)", INCHES_PER_MM),
    (r"\(m(\s+NAVD88)?\)", r"(ft\1)", FEET_PER_METER),
    (r"\(meters\)", "(feet)", FEET_PER_METER),
    (r"\bMeters\b", "Feet", FEET_PER_METER),
]


def setUnitSystem(name):
    """Set UNIT_SYSTEM from --unit; accepts metric/metrics/si and imperial/imperical/us."""
    global UNIT_SYSTEM
    name = (name or "metric").strip().lower()
    if name in ("metric", "metrics", "si"):
        UNIT_SYSTEM = "metric"
    elif name in ("imperial", "imperical", "us", "english"):
        UNIT_SYSTEM = "imperial"
    elif name in ("both", "dual", "metric+imperial"):
        UNIT_SYSTEM = "both"
    else:
        raise ValueError("--unit must be metric, imperial or both, not " + repr(name))
    if UNIT_SYSTEM in ("imperial", "both"):
        installUnitConversion()
    return UNIT_SYSTEM


def imperial():
    return UNIT_SYSTEM == "imperial"


# ---------------------------------------------------------------------------
# NWS coastal flood categories on the station water level graphs (--floodBands)
# ---------------------------------------------------------------------------
FLOOD_BANDS = False
FLOOD_LEVELS_URL = "https://api.tidesandcurrents.noaa.gov/mdapi/prod/webapi/stations/{id}/{what}.json?units=metric"
FLOOD_CATEGORIES = [("Minor", "nws_minor", "#fff3a6"), ("Moderate", "nws_moderate", "#ffd2a1"),
                    ("Major", "nws_major", "#f7c6e8")]
_floodLevelCache = {}


def setFloodBands(on):
    global FLOOD_BANDS
    FLOOD_BANDS = bool(on)


def floodLevels(stationId):
    """[(name, level in m NAVD88, colour), ...] for a NOAA station, or None.

    NOAA CO-OPS gives the NWS flood levels and the datums relative to the station datum (STND);
    level - NAVD88 puts them in NAVD88, the datum of the graphs. Any failure (no network, a NEST
    sensor, a station without published levels or without NAVD88) returns None: no bands.
    """
    if stationId in _floodLevelCache:
        return _floodLevelCache[stationId]
    result = None
    try:
        import urllib.request

        def get(what):
            with urllib.request.urlopen(FLOOD_LEVELS_URL.format(id=stationId, what=what), timeout=20) as r:
                return json.loads(r.read().decode())
        levels = get("floodlevels")
        navd = {d["name"]: d["value"] for d in get("datums").get("datums", [])}.get("NAVD88")
        if navd is not None:
            found = [(name, float(levels[key]) - float(navd), color) for name, key, color in FLOOD_CATEGORIES
                     if levels.get(key) is not None]
            result = found or None
    except Exception as error:
        print(f"Flood levels for station {stationId} not available: {error}", flush=True)
    _floodLevelCache[stationId] = result
    return result


def drawFloodBands(ax, stationId):
    """Shade the NWS flood categories on a water level axes (m NAVD88) and label each level in m and ft.
    The axes is stretched to show at least the minor level."""
    levels = floodLevels(stationId) if (FLOOD_BANDS and stationId) else None
    if not levels:
        return
    low, high = ax.get_ylim()
    top = max(high, levels[0][1] + 0.12 * (levels[0][1] - low))
    ax.set_ylim(low, top)
    bounds = [level for _, level, _ in levels] + [max(top, levels[-1][1]) + 100.0]
    for (name, level, color), upper in zip(levels, bounds[1:]):
        ax.axhspan(level, upper, color=color, alpha=0.55, zorder=0, linewidth=0)
        if level <= top:
            ax.axhline(level, color="0.35", linewidth=0.8, zorder=1)
            ax.text(0.005, level, f" {name}: {level:.2f} m ({level * FEET_PER_METER:.1f} ft) NAVD88",
                    transform=ax.get_yaxis_transform(), ha="left", va="bottom", fontsize=9, color="0.2", zorder=2)


def addImperialAxis(ax):
    """--unit both: keep the metric y axis on the left and add the same axis in imperial on the right.

    Only axes whose y label has a metric unit (UNIT_LABEL_RULES) get one. Colour bars and axes
    that already use the right side (a twinx partner, or a label already on the right) are skipped.
    """
    if getattr(ax, "richampImperialAxis", False) or hasattr(ax, "_colorbar"):
        return
    if ax.yaxis.get_label_position() == "right" or not ax.get_visible():
        return
    box = ax.get_position()
    for other in ax.figure.axes:   # a twinx partner sits in exactly the same box
        if other is not ax and not getattr(other, "richampImperialPartner", False) \
                and np.allclose(other.get_position().bounds, box.bounds):
            return
    label = ax.yaxis.get_label().get_text()
    for pattern, replacement, factor in UNIT_LABEL_RULES:
        if re.search(pattern, label):
            ax.richampImperialAxis = True
            right = ax.secondary_yaxis("right", functions=(lambda v, f=factor: v * f,
                                                            lambda v, f=factor: v / f))
            right.richampImperialPartner = True
            right.set_ylabel(re.sub(pattern, replacement, label, count=1),
                             fontsize=ax.yaxis.label.get_fontsize())
            right.tick_params(labelsize=ax.yaxis.get_ticklabels()[0].get_fontsize()
                              if ax.yaxis.get_ticklabels() else None)
            return


def lengthText(meters, digits=2):
    """A length for a title, e.g. "1.23 m" or "4.04 ft"."""
    if imperial():
        return f"{round(meters * FEET_PER_METER, digits)} ft"
    return f"{round(meters, digits)} m"


def rainText(millimeters, digits=2):
    """A rain depth for a title, e.g. "12.3 mm" or "0.48 in"."""
    if imperial():
        return f"{round(millimeters * INCHES_PER_MM, digits)} in"
    return f"{round(millimeters, digits)} mm"


class ConvertedLocator(matplotlib.ticker.Locator):
    """Round tick values in the display unit for an axis whose data stay metric."""

    def __init__(self, factor):
        self.factor = factor
        self.inner = matplotlib.ticker.MaxNLocator(nbins="auto", steps=[1, 2, 2.5, 5, 10])

    def __call__(self):
        low, high = self.axis.get_view_interval()
        return self.tick_values(low, high)

    def tick_values(self, vmin, vmax):
        self.inner.set_axis(self.axis)
        return np.asarray(self.inner.tick_values(vmin * self.factor, vmax * self.factor)) / self.factor


def convertAxisUnits(axis):
    """Relabel one metric axis to imperial and put its ticks on round imperial values."""
    if getattr(axis, "richampUnitsConverted", False):
        return
    label = axis.get_label().get_text()
    for pattern, replacement, factor in UNIT_LABEL_RULES:
        if re.search(pattern, label):
            axis.richampUnitsConverted = True
            axis.set_label_text(re.sub(pattern, replacement, label, count=1))
            axis.set_major_locator(ConvertedLocator(factor))
            axis.set_major_formatter(matplotlib.ticker.FuncFormatter(
                lambda value, position, factor=factor: f"{round(value * factor, 6):g}".replace("-", "−")))
            axis.set_minor_locator(matplotlib.ticker.NullLocator())
            return


def convertFigureUnits(fig):
    """Convert every metric axis and colorbar of fig to imperial (no-op for metric).
    --unit both: add an imperial axis on the right of each metric y axis instead."""
    if UNIT_SYSTEM == "both":
        for ax in list(fig.axes):
            addImperialAxis(ax)
        return
    if not imperial():
        return
    for ax in fig.axes:
        convertAxisUnits(ax.xaxis)
        convertAxisUnits(ax.yaxis)


_unitsInstalled = False


def installUnitConversion():
    """Convert axis units on every figure Grapher saves, like installFigureBanner does for the banner."""
    global _unitsInstalled
    if _unitsInstalled:
        return
    originalSavefig = Figure.savefig

    def savefigWithUnits(self, *args, **kwargs):
        convertFigureUnits(self)
        return originalSavefig(self, *args, **kwargs)

    Figure.savefig = savefigWithUnits
    _unitsInstalled = True


def stampFigureBanner(fig, bannerLines):
    """Reserve space at the top of fig and draw bannerLines there.

    The figure is grown by the banner height and every existing axes is moved
    back to the inch geometry it had before the resize, so the banner never
    lands on top of an axes title.
    """
    if getattr(fig, "richampBannerDrawn", False):
        return
    fig.richampBannerDrawn = True
    pad = 0.12          # inches of whitespace above and below the banner
    lineHeight = 0.28   # inches per banner line
    bannerHeight = 2 * pad + lineHeight * len(bannerLines)
    width, height = fig.get_size_inches()
    # Remove the empty margin above the figure's content (matplotlib's default top margin over
    # the title). A tight crop drops it when there is no banner, but with the banner at the top
    # it would stay as a gap between the banner and the title.
    try:
        fig.canvas.draw()
        contentTop = fig.get_tightbbox(fig.canvas.get_renderer()).y1   # inches from the bottom
    except Exception:
        contentTop = height
    spare = height - contentTop - pad
    # Read every axes box before the figure is resized: get_position() re-fits a fixed-aspect map
    # to the current figure size, which would move it away from its colour bar.
    boxes = [(ax, ax.get_position()) for ax in fig.axes]
    if spare > 0.05:
        trimmedHeight = height - spare
        fig.set_size_inches(width, trimmedHeight, forward=False)
        boxes = [(ax, matplotlib.transforms.Bbox.from_bounds(box.x0, box.y0 * height / trimmedHeight,
                                                             box.width, box.height * height / trimmedHeight))
                 for ax, box in boxes]
        height = trimmedHeight
    newHeight = height + bannerHeight
    fig.set_size_inches(width, newHeight, forward=False)
    scale = height / newHeight
    for ax, box in boxes:
        ax.set_position([box.x0, box.y0 * scale, box.width, box.height * scale])
    try:
        renderer = fig.canvas.get_renderer()
    except AttributeError:  # a backend that cannot measure text; skip the fitting
        renderer = None
    maxWidth = 0.98 * width * fig.dpi
    for index, line in enumerate(bannerLines):
        text = fig.text(
            0.5,
            1.0 - (pad + lineHeight * index) / newHeight,
            line,
            ha="center",
            va="top",
            fontsize=SMALL_SIZE if index == 0 else SMALL_SIZE - 3,
            fontweight="bold" if index == 0 else "normal",
        )
        # A long storm name overruns the narrower figures, so shrink to fit
        while renderer is not None and text.get_fontsize() > 6:
            if text.get_window_extent(renderer=renderer).width <= maxWidth:
                break
            text.set_fontsize(text.get_fontsize() - 1)


def installFigureBanner(banner):
    """Draw banner at the top of every figure Grapher saves.

    Wrapping Figure.savefig stamps all of the graphs from one place instead of
    touching each of the ~78 individual title/savefig pairs.
    """
    global _bannerInstalled
    if not banner or _bannerInstalled:
        return
    bannerLines = banner.split("\n")
    global _bannerLines
    _bannerLines = bannerLines
    originalSavefig = Figure.savefig

    def savefigWithBanner(self, *args, **kwargs):
        stampFigureBanner(self, bannerLines)
        return originalSavefig(self, *args, **kwargs)

    Figure.savefig = savefigWithBanner
    _bannerInstalled = True


MAP_VIDEO_FPS = 10
MAP_DPI = 150      # resolution of every map image (swaths, frames, station map)

# ---------------------------------------------------------------------------
# Water-surface elevation video (--maps). Only the look is set here; the
# ADCIRC values, wet/dry masking and timing come straight from the run.
# ---------------------------------------------------------------------------
WATER_VIDEO_HEIGHT_PX = 1080         # output frame height
# None fits the frame width to the map, so a tall region has no empty side
# bands. Set e.g. 1920 for a fixed 16:9 frame (the map is centered in it).
WATER_VIDEO_WIDTH_PX = None
WATER_VIDEO_DPI = 100                # with the frame size this sets the font scale
WATER_VIDEO_FPS = MAP_VIDEO_FPS
WATER_VIDEO_EXTENT = None            # [west, east, south, north]; None = --backgroundChoice axis
# Color limits are the same for every frame. vcenter=0 keeps 0 m at the
# blue/red boundary even when the scale is not symmetric, so set-down (blue)
# and surge (red) read apart.
# None takes the limit from the run's wet extremes (over all frames, rounded
# outward to WATER_VIDEO_AUTO_ROUND m); set numbers, e.g. -1.0 and 3.0, to
# compare runs on one scale.
WATER_VIDEO_VMIN = None
WATER_VIDEO_VMAX = None
WATER_VIDEO_AUTO_ROUND = 0.25
WATER_VIDEO_TICK_STEP = None         # None picks 0.1/0.25/0.5/1 m from the range
WATER_VIDEO_CMAP = "RdBu_r"
WATER_VIDEO_CMAP_TRIM = 0.12         # fraction of the pale middle removed each side of 0; 0 keeps it
WATER_VIDEO_DATUM = "NAVD88"         # RICHAMP zeta is m NAVD88; "" leaves the datum out of the label
WATER_VIDEO_TITLE = "ADCIRC Water-Surface Elevation"   # "" hides it
WATER_VIDEO_TIME_FORMAT = "%Y-%m-%d %H:%M UTC"
WATER_VIDEO_TIME_COLOR = "#c40000"   # the timestamp is the part that changes, so it is red
WATER_VIDEO_HEADER_BOX_ALPHA = 0.75  # dimmed white box behind title and time; 0 drops the box
# Extra lines under the timestamp, off by default, e.g.
# ["GFS 12Z Forecast", "Forecast initialized: 2026-09-24 12Z"]
WATER_VIDEO_ANNOTATIONS = []
WATER_VIDEO_FIELD_ALPHA = 0.95       # opacity of the ADCIRC field
WATER_VIDEO_LAND_COLOR = "#c4c4c4"   # dry land / outside the mesh; mid gray stays gray if a player brightens video
WATER_VIDEO_COASTLINE = True         # thin line around the always-wet area
WATER_VIDEO_COASTLINE_COLOR = "#555555"
# Gray land / white water map (coastline, lakes, boundary lines) drawn from the vector basemap,
# maps/vector/ from tools/fetch_vector_basemap.py (USGS NHD and US Census near the coast,
# Natural Earth for the wide regions)
WATER_VIDEO_STREET_BASEMAP = True
WATER_VIDEO_STREET_SHADE = 0.8       # multiplies the basemap brightness; lower is darker gray land
WATER_VIDEO_STREET_CREDIT = True     # credit line of the basemap layer (its vector.json) in the corner
WATER_VIDEO_STATE_BORDERS = "StateBorders.json"   # from tools/fetch_vector_basemap.py --borders; "" hides them
WATER_VIDEO_BASEMAP = False          # True draws the --backgroundChoice photo under the field
WATER_VIDEO_BASEMAP_ALPHA = 0.35     # how strongly the faded photo shows
WATER_VIDEO_FONT = "DejaVu Sans"
WATER_VIDEO_FONT_SIZES = {"title": 15, "time": 28, "annotation": 13,
                          "cbar_label": 14, "cbar_ticks": 11, "ticks": 11, "legend": 11, "station": 9,
                          "city": 11, "water": 11, "region": 13, "scale": 10}
# Reference labels drawn on the map (only those inside the extent show).
# (name, longitude, latitude, kind, horizontal alignment); kind "city" gets a
# dot, "water" is italic blue-gray, "region" is light gray capitals.
WATER_VIDEO_PLACES = [
    ("Providence", -71.4128, 41.8240, "city", "left"),
    ("Warwick", -71.4162, 41.7001, "city", "right"),
    ("Bristol", -71.2662, 41.6771, "city", "left"),
    ("Fall River", -71.1550, 41.7015, "city", "right"),
    ("Newport", -71.3128, 41.4901, "city", "left"),
    ("Narragansett", -71.4495, 41.4501, "city", "right"),
    ("Westerly", -71.8273, 41.3776, "city", "left"),
    ("New London", -72.0995, 41.3557, "city", "right"),
    ("Montauk", -71.9545, 41.0359, "city", "left"),
    ("Block Island", -71.5330, 41.1650, "water", "left"),
    ("Narragansett\nBay", -71.4000, 41.5850, "water", "center"),
    ("Rhode Island Sound", -71.3300, 41.3400, "water", "center"),
    ("Block Island Sound", -71.7300, 41.2300, "water", "center"),
    ("RHODE ISLAND", -71.6200, 41.7800, "region", "center"),
    ("MA", -71.2300, 41.9300, "region", "center"),
    ("CT", -71.8550, 41.7000, "region", "center"),
]
WATER_VIDEO_PLACES_MAX_DEGREES = 2.5  # place labels only on maps narrower than this (they pile up on basin maps)
WATER_VIDEO_SCALE_BAR_KM = None      # None picks a round length for the extent; 0 hides it


def findFfmpeg():
    """Path of an ffmpeg program that is already present, or None. Nothing is installed."""
    import shutil
    path = shutil.which("ffmpeg")
    if path:
        return path
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


def writeVideo(outputBase, makeFrames, width, height, fps, title="ADCIRC water-surface elevation"):
    """Write frames as outputBase.mp4 (H.264) when ffmpeg exists, else outputBase.avi (MJPEG).

    makeFrames() returns a fresh iterator of (height, width, 3) uint8 frames; it
    is called again for the .avi if the ffmpeg encode fails part way.
    """
    import subprocess
    ffmpeg = findFfmpeg()
    if ffmpeg:
        outputFile = outputBase + ".mp4"
        command = [ffmpeg, "-y", "-loglevel", "error",
                   "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", str(fps), "-i", "-",
                   "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
                   "-movflags", "+faststart", "-metadata", "title=" + title, outputFile]
        process = None
        try:
            process = subprocess.Popen(command, stdin=subprocess.PIPE)
            for frame in makeFrames():
                process.stdin.write(np.ascontiguousarray(frame).tobytes())
            process.stdin.close()
            if process.wait() == 0:
                print("Wrote " + outputFile, flush=True)
                return outputFile
        except (OSError, ValueError) as error:
            print("ffmpeg failed (" + str(error) + ")", flush=True)
            if process is not None:
                process.kill()
                process.wait()
        print("ffmpeg could not write " + outputFile + "; writing an .avi instead", flush=True)
        if os.path.exists(outputFile):
            os.remove(outputFile)
    outputFile = outputBase + ".avi"
    writeMjpegAvi(outputFile, makeFrames(), width, height, fps)
    print("Wrote " + outputFile, flush=True)
    return outputFile


def writeMjpegAvi(outputFile, frames, width, height, fps):
    """Write RGB uint8 frames as a Motion JPEG .avi using only Pillow.

    Needs no ffmpeg or extra package. Each frame is its own JPEG inside a
    plain RIFF/AVI 1.0 container with an idx1 index, which VLC, Windows Media
    Player and PowerPoint all play.
    """
    import struct
    from io import BytesIO
    from PIL import Image

    def chunk(fourcc, payload):
        return fourcc + struct.pack("<I", len(payload)) + payload + (b"\0" if len(payload) % 2 else b"")

    with open(outputFile, "wb") as f:
        # Headers are written with a zero frame count and patched at the end
        def headers(frameCount, maxFrameBytes):
            avih = struct.pack("<10I4I", int(1e6 / fps), maxFrameBytes * fps, 0, 0x10, frameCount,
                               0, 1, maxFrameBytes, width, height, 0, 0, 0, 0)
            strh = (b"vidsMJPG" + struct.pack("<IHHIIIIIIiI", 0, 0, 0, 0, 1, fps, 0, frameCount,
                                              maxFrameBytes, -1, 0)
                    + struct.pack("<4h", 0, 0, width, height))
            strf = struct.pack("<IiiHH4sIiiII", 40, width, height, 1, 24, b"MJPG", width * height * 3, 0, 0, 0, 0)
            strl = b"LIST" + struct.pack("<I", 4 + len(chunk(b"strh", strh)) + len(chunk(b"strf", strf))) + b"strl" \
                + chunk(b"strh", strh) + chunk(b"strf", strf)
            hdrl = b"hdrl" + chunk(b"avih", avih) + strl
            return b"LIST" + struct.pack("<I", len(hdrl)) + hdrl

        f.write(b"RIFF\0\0\0\0AVI ")
        f.write(headers(0, 0))
        moviStart = f.tell()
        f.write(b"LIST\0\0\0\0movi")
        index = []
        maxFrameBytes = 0
        for frame in frames:
            buffer = BytesIO()
            Image.fromarray(frame).save(buffer, format="JPEG", quality=92)
            data = buffer.getvalue()
            index.append((f.tell() - (moviStart + 8), len(data)))
            maxFrameBytes = max(maxFrameBytes, len(data))
            f.write(chunk(b"00dc", data))
        moviEnd = f.tell()
        f.write(b"idx1" + struct.pack("<I", 16 * len(index)))
        for offset, size in index:
            f.write(b"00dc" + struct.pack("<III", 0x10, offset, size))
        fileEnd = f.tell()
        f.seek(4)
        f.write(struct.pack("<I", fileEnd - 8))
        f.seek(12)
        f.write(headers(len(index), maxFrameBytes))
        f.seek(moviStart + 4)
        f.write(struct.pack("<I", moviEnd - moviStart - 8))


def writeMapAnimation(graph_directory, framePrefix, frameCount, name):
    """Stitch graph_directory/<framePrefix><i>.png into <name>.avi and remove the frames.

    The floodwater conda environment has no video encoder (no ffmpeg), so the
    video is a Motion JPEG .avi written with Pillow alone. bbox_inches="tight"
    frames can differ by a few pixels as the time label changes, so each frame
    is padded with white to the largest size, rounded up to a multiple of 16.
    Some players (KMPlayer) garble or refuse MJPEG at widths such as 1130, and
    the tight box gives a different size on every run.
    """
    from PIL import Image
    frameFiles = [graph_directory + framePrefix + str(index) + ".png" for index in range(frameCount)]
    if not frameFiles:
        return
    sizes = []
    for frameFile in frameFiles:
        with Image.open(frameFile) as frame:
            sizes.append(frame.size)
    width = -(-max(size[0] for size in sizes) // 16) * 16
    height = -(-max(size[1] for size in sizes) // 16) * 16

    def paddedFrames():
        for frameFile in frameFiles:
            with Image.open(frameFile) as frame:
                image = np.asarray(frame.convert("RGB"))
            canvas = np.full((height, width, 3), 255, dtype=np.uint8)
            canvas[:image.shape[0], :image.shape[1]] = image
            yield canvas

    outputFile = graph_directory + name + ".avi"
    writeMjpegAvi(outputFile, paddedFrames(), width, height, MAP_VIDEO_FPS)
    print("Wrote " + outputFile, flush=True)
    for frameFile in frameFiles:
        os.remove(frameFile)


def roundColorbarTicks(colorbar, maxTicks=8, mapAx=None):
    """Put the ticks of a map colour bar on round values (1, 2, 2.5 or 5 x 10^n) and print them plainly.

    With mapAx, the bar is also made exactly as tall as the map drawn in mapAx. A true-scale map
    is shorter than the slot plt.colorbar fills; a taller bar would stick out above the map title.
    """
    colorbar.locator = matplotlib.ticker.MaxNLocator(nbins=maxTicks, steps=[1, 2, 2.5, 5, 10])
    colorbar.formatter = matplotlib.ticker.FormatStrFormatter("%g")
    colorbar.update_ticks()
    if mapAx is not None:
        mapAx.figure.canvas.draw()
        mapBox = mapAx.get_position()
        barBox = colorbar.ax.get_position()
        # a plain box from here on: no 20:1 bar shape and no locator re-placing it at each draw
        colorbar.ax.set_axes_locator(None)
        colorbar.ax.set_box_aspect(None)
        colorbar.ax.set_position([barBox.x0, mapBox.y0, barBox.width, mapBox.height])
    return colorbar


def fitFigureToMap(fig, ax):
    """Shrink fig's height to the map drawn in ax. A true-scale map (fixed aspect) can be shorter
    than the slot the figure gives it; the empty band would sit between the banner and the title."""
    for _ in range(3):
        fig.canvas.draw()
        width, height = fig.get_size_inches()
        spare = (ax.get_position(original=True).height - ax.get_position().height) * height
        if spare < 0.02:
            return
        fig.set_size_inches(width, height - spare)


def groundAspect(south, north):
    """Axes aspect (latitude units per longitude unit) that draws a lon/lat map at true ground scale."""
    return 1.0 / math.cos(math.radians((south + north) / 2))


def loadMapArrays(dataset):
    """Swap {"npy": path} entries Reader.saveMapArrays left in map_data back to numpy arrays."""
    mapData = dataset.get("map_data") if isinstance(dataset, dict) else None
    if mapData:
        for key, value in mapData.items():
            if isinstance(value, dict) and "npy" in value:
                mapData[key] = np.load(value["npy"])
    return dataset


class MeshRasterizer:
    """Linear interpolation of node values onto a fixed pixel grid of the plot area.

    Each pixel's containing triangle and barycentric weights are found once;
    after that a frame is a gather and a weighted sum. This draws the same
    linear-within-triangle shading as tripcolor(shading="gouraud"). A pixel is
    blank when its triangle is masked or has a node at the -99999 dry value.
    """

    DRY = -99999.0

    def __init__(self, longitudes, latitudes, triangles, maskedTriangles, plotAxis, width=1200):
        longitudes = np.asarray(longitudes, dtype=np.float64)
        latitudes = np.asarray(latitudes, dtype=np.float64)
        triangles = np.asarray(triangles)
        west, east, south, north = plotAxis
        self.extent = [west, east, south, north]
        self.width = int(width)
        self.height = max(1, int(round(self.width * (north - south) / (east - west))))
        pixelX = west + (np.arange(self.width) + 0.5) * (east - west) / self.width
        pixelY = south + (np.arange(self.height) + 0.5) * (north - south) / self.height
        gridX, gridY = np.meshgrid(pixelX, pixelY)
        gridX = gridX.ravel()
        gridY = gridY.ravel()
        triangleIds = Triangulation(longitudes, latitudes, triangles=triangles).get_trifinder()(gridX, gridY)
        if len(maskedTriangles):
            masked = np.asarray(maskedTriangles, dtype=bool)
            triangleIds = np.where((triangleIds >= 0) & ~masked[np.maximum(triangleIds, 0)], triangleIds, -1)
        inside = triangleIds >= 0
        self.pixels = np.flatnonzero(inside)
        self.nodes = triangles[triangleIds[inside]]
        x0, x1, x2 = (longitudes[self.nodes[:, k]] for k in range(3))
        y0, y1, y2 = (latitudes[self.nodes[:, k]] for k in range(3))
        px = gridX[inside]
        py = gridY[inside]
        det = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        w0 = ((y1 - y2) * (px - x2) + (x2 - x1) * (py - y2)) / det
        w1 = ((y2 - y0) * (px - x2) + (x0 - x2) * (py - y2)) / det
        self.weights = np.stack([w0, w1, 1.0 - w0 - w1], axis=1).astype(np.float32)

    def values(self, nodeValues):
        """(height, width) float32 image of nodeValues, NaN where nothing is drawn."""
        nodeValues = np.asarray(nodeValues, dtype=np.float32)
        cornerValues = nodeValues[self.nodes]
        dry = (cornerValues == self.DRY).any(axis=1)
        image = np.full(self.width * self.height, np.nan, dtype=np.float32)
        image[self.pixels] = np.where(dry, np.nan, (cornerValues * self.weights).sum(axis=1))
        return image.reshape(self.height, self.width)

    def imshow(self, ax, nodeValues, **kwargs):
        return ax.imshow(self.values(nodeValues), extent=self.extent, origin="lower",
                         interpolation="nearest", **kwargs)


def waterStatistics(modelTimes, modelValues, obsTimes, obsValues, maxGapSeconds=3600):
    """Model-vs-observation error statistics at the model output times.

    The observation is linearly interpolated to each model time between its two
    neighbouring readings; times outside the record, across a gap longer than
    maxGapSeconds, or where either value is missing or dry (-99999) are skipped.
    Returns {"n", "bias", "mae", "rmse", "r"} with bias = mean(model - observed),
    or None when nothing pairs.
    """
    def seconds(times):
        return np.array([t.timestamp() if hasattr(t, "timestamp") else float(t) for t in times], dtype=np.float64)

    def clean(values):
        values = np.array([np.nan if v is None else v for v in values], dtype=np.float64)
        values[values < -9000] = np.nan
        return values

    if len(modelTimes) == 0 or len(obsTimes) < 2:
        return None
    modelSeconds, model = seconds(modelTimes), clean(modelValues)
    obsSeconds, obs = seconds(obsTimes), clean(obsValues)
    keep = np.isfinite(obs)
    obsSeconds, obs = obsSeconds[keep], obs[keep]
    order = np.argsort(obsSeconds)
    obsSeconds, obs = obsSeconds[order], obs[order]
    if len(obsSeconds) < 2:
        return None
    # obsSeconds[before] <= model time < obsSeconds[after]; a time on the last reading uses it directly
    after = np.searchsorted(obsSeconds, modelSeconds, side="right")
    inside = (after > 0) & ((after < len(obsSeconds)) | (modelSeconds == obsSeconds[-1]))
    after = np.clip(after, 1, len(obsSeconds) - 1)
    before = after - 1
    gap = obsSeconds[after] - obsSeconds[before]
    exact = (obsSeconds[before] == modelSeconds) | (obsSeconds[after] == modelSeconds)
    inside &= (gap <= maxGapSeconds) | exact
    weight = np.where(gap > 0, (modelSeconds - obsSeconds[before]) / np.where(gap > 0, gap, 1), 0)
    obsAtModel = obs[before] + weight * (obs[after] - obs[before])
    paired = inside & np.isfinite(model) & np.isfinite(obsAtModel)
    if not paired.any():
        return None
    error = model[paired] - obsAtModel[paired]
    n = int(paired.sum())
    r = float(np.corrcoef(model[paired], obsAtModel[paired])[0, 1]) if n > 2 else float("nan")
    return {"n": n, "bias": float(error.mean()), "mae": float(np.abs(error).mean()),
            "rmse": float(np.sqrt((error ** 2).mean())), "r": r}


def drawStatisticsTable(ax, rows, observedLabel, title=None):
    """Draw a "Full-period statistics" table on an empty axes.

    rows are (label, color, stats) with stats from waterStatistics. title replaces
    the "Full-period statistics vs <observedLabel>" header when given.
    """
    ax.axis("off")
    # Compact block on the left, like a journal table, rather than spread over the full width
    columns = [("Model", 0.0, "left"), ("n", 0.26, "right"), ("Bias", 0.35, "right"),
               ("MAE", 0.43, "right"), ("RMSE", 0.51, "right"), ("r", 0.58, "right")]
    tableRight = columns[-1][1]
    lineHeight = 1.0 / (len(rows) + 2.6)
    y = 1.0
    ax.text(0.0, y, title if title else "Full-period statistics vs " + observedLabel, transform=ax.transAxes, ha="left", va="top",
            fontsize=10.5, fontweight="bold", color="0.15")
    y -= lineHeight
    for name, x, align in columns:
        ax.text(x, y, name, transform=ax.transAxes, ha=align, va="top", fontsize=9.5, color="0.35")
    ax.plot([0.0, tableRight], [y - 0.8 * lineHeight] * 2, transform=ax.transAxes, color="0.75", linewidth=0.6)
    for label, color, stats in rows:
        y -= lineHeight
        factor = FEET_PER_METER if imperial() else 1.0
        values = [str(stats["n"]), f"{stats['bias'] * factor:+.3f}", f"{stats['mae'] * factor:.3f}",
                  f"{stats['rmse'] * factor:.3f}",
                  "–" if not np.isfinite(stats["r"]) else f"{stats['r']:.2f}"]
        ax.text(0.0, y - 0.2 * lineHeight, label, transform=ax.transAxes, ha="left", va="top", fontsize=10,
                fontweight="bold", color=color)
        for (name, x, align), value in zip(columns[1:], values):
            ax.text(x, y - 0.2 * lineHeight, value, transform=ax.transAxes, ha=align, va="top", fontsize=10,
                    color="0.15")
    ax.text(tableRight, 0.0, "Errors in " + ("ft" if imperial() else "m") + "; bias = model − observed", transform=ax.transAxes, ha="right", va="bottom",
            fontsize=8.5, color="0.45")


def surgeResidual(modelTimes, modelValues, tideTimes, tideValues):
    """Model water level minus the NOAA predicted tide, at the model times inside the prediction's span.

    Times are timezone-aware datetimes; the prediction is interpolated linearly onto the model times.
    Returns (times, residuals) or None when the two do not overlap.
    """
    modelSeconds = np.array([t.timestamp() for t in modelTimes])
    values = np.array(modelValues, dtype=float)
    values[values < -50] = np.nan  # ADCIRC's -99999 for a dry node
    tideSeconds = np.array([t.timestamp() for t in tideTimes])
    tide = np.array(tideValues, dtype=float)
    keep = np.isfinite(tide)
    tideSeconds, tide = tideSeconds[keep], tide[keep]
    if len(tide) < 2:
        return None
    order = np.argsort(tideSeconds)
    tideSeconds, tide = tideSeconds[order], tide[order]
    inside = (modelSeconds >= tideSeconds[0]) & (modelSeconds <= tideSeconds[-1]) & np.isfinite(values)
    if not inside.any():
        return None
    picked = np.flatnonzero(inside)
    return [modelTimes[i] for i in picked], values[picked] - np.interp(modelSeconds[picked], tideSeconds, tide)


def drawSurgeTable(ax, rows):
    """Draw the "Highest surge" table on an empty axes; rows are (label, color, peak, peakTime)."""
    ax.axis("off")
    columns = [("Model", 0.0, "left"), ("Highest surge", 0.36, "right"), ("Time (UTC)", 0.58, "right")]
    tableRight = columns[-1][1]
    lineHeight = 1.0 / (len(rows) + 2.6)
    y = 1.0
    ax.text(0.0, y, "Highest surge (model − NOAA predicted tide)", transform=ax.transAxes, ha="left", va="top",
            fontsize=10.5, fontweight="bold", color="0.15")
    y -= lineHeight
    for name, x, align in columns:
        ax.text(x, y, name, transform=ax.transAxes, ha=align, va="top", fontsize=9.5, color="0.35")
    ax.plot([0.0, tableRight], [y - 0.8 * lineHeight] * 2, transform=ax.transAxes, color="0.75", linewidth=0.6)
    factor = FEET_PER_METER if imperial() else 1.0
    for label, color, peak, peakTime in rows:
        y -= lineHeight
        ax.text(0.0, y - 0.2 * lineHeight, label, transform=ax.transAxes, ha="left", va="top", fontsize=10,
                fontweight="bold", color=color)
        for (name, x, align), value in zip(columns[1:], [f"{peak * factor:+.2f} " + ("ft" if imperial() else "m"),
                                                         f"{peakTime:%b} {peakTime.day} {peakTime:%H:%M}"]):
            ax.text(x, y - 0.2 * lineHeight, value, transform=ax.transAxes, ha=align, va="top", fontsize=10,
                    color="0.15")


def compactDateRange(start, end):
    """Format a date span as "Sep 13–20, 2026", widening as months/years differ."""
    if start.year != end.year:
        return f"{start:%b} {start.day}, {start.year} – {end:%b} {end.day}, {end.year}"
    if start.month != end.month:
        return f"{start:%b} {start.day} – {end:%b} {end.day}, {end.year}"
    if start.day != end.day:
        return f"{start:%b} {start.day}–{end.day}, {end.year}"
    return f"{start:%b} {start.day}, {end.year}"


def compactTimeRange(start, end):
    """Format a time span as "Nov 21 12:00 – Nov 26 12:00, 2026", with the year once when both share it."""
    if start.year != end.year:
        return f"{start:%b} {start.day}, {start.year} {start:%H:%M} – {end:%b} {end.day}, {end.year} {end:%H:%M}"
    return f"{start:%b} {start.day} {start:%H:%M} – {end:%b} {end.day} {end:%H:%M}, {end.year}"


def bannerSubtitle(banner, fallbackStart=None, fallbackEnd=None):
    """Condense the two line storm banner into "GFS | Nov 21 12:00 – Nov 26 12:00, 2026 UTC".

    The banner window is "YYYY-MM-DD HH:MM – YYYY-MM-DD HH:MM UTC"; when the
    banner has none, the plotted data's own first and last time is used.
    """
    lines = [line for line in (banner or "").split("\n") if line.strip()]
    source = ""
    start, end = fallbackStart, fallbackEnd
    withHours = True
    for line in lines:
        stamps = re.findall(r"\d{4}-\d{2}-\d{2}(?:[ T]\d{2}:\d{2})?", line)
        if len(stamps) == 2:
            withHours = all(":" in stamp for stamp in stamps)  # a date-only window stays date-only
            start, end = [datetime.strptime(stamp.replace("T", " "), "%Y-%m-%d %H:%M" if ":" in stamp else "%Y-%m-%d")
                          for stamp in stamps]
        elif not source:
            source = line
    parts = []
    if source:
        parts.append(source)
    if start is not None and end is not None:
        parts.append((compactTimeRange(start, end) if withHours else compactDateRange(start, end)) + " UTC")
    return " | ".join(parts)


# ---------------------------------------------------------------------------
# Station wind figure (--windFigureExists): speed, the direction the wind comes
# from, a day-by-hour barb grid and a wind rose. Also used by tools/wind_slides.
# ---------------------------------------------------------------------------
WIND_FIGURE_SIZE = (11.2, 5.5)          # inches; the deck's picture box, so text keeps its size on a slide
WIND_LINE_COLOR = "C0"
WIND_GRID_LINE = "#C8D2DC"
WIND_CELL_SHADES = ("#E8EEF4", "white")  # chessboard cells of the barb grid
WIND_KEY_FILL = "#F4F7FA"
WIND_ROSE_FILL = "#FAFAFA"
WIND_BARB_HOURS = (0, 6, 12, 18)        # rows of the barb grid, bottom to top
WIND_BARB_SCALE = dict(half=5, full=10, flag=50)   # in the display unit (m/s, or mph with --unit imperial)
WIND_ROSE_SECTORS = 16
WIND_ROSE_COLORS = plt.cm.YlOrRd(np.linspace(0.25, 0.95, 5))
WIND_OBSERVED_COLOR = "C1"              # NOAA observed, as on the water graphs
WIND_FORECAST_LABELS = {"GFS": "GFS", "FORT": "ADCIRC wind (fort.74)", "POST": "RICHAMP wind"}


def windDisplayUnit():
    """(unit, factor from m/s, rose speed-bin edges) for the barbs and the rose."""
    if imperial():
        return "mph", MPH_PER_MPS, [0, 5, 10, 15, 20]
    return "m/s", 1.0, [0, 2, 4, 6, 8]


def binLabels(edges):
    """["< 2", "2-4", ..., "> 8"] for bin edges [0, 2, 4, 6, 8]."""
    return ([f"< {edges[1]}"] + [f"{lo}-{hi}" for lo, hi in zip(edges[1:-1], edges[2:])]
            + [f"> {edges[-1]}"])


def drawWindBarbGrid(ax, times, u, v, valid):
    """Barbs in a chessboard: one column per day (centred on the hours the run covers), rows WIND_BARB_HOURS."""
    start, end = times[0], times[-1]
    dayStarts = [t.replace(hour=0, minute=0, second=0, microsecond=0) for t in times]
    days = sorted(set(dayStarts))
    centres = {}
    for column, day in enumerate(days):
        left = mdates.date2num(max(day, start))
        right = mdates.date2num(min(day + timedelta(days=1), end))
        if right - left < 1 / 24:    # e.g. a run that ends at 00Z: no column for that last instant
            continue
        # barbs in the middle of the part of the day that is shown: noon for a whole day, and inside
        # the plot for the part days at the start and end (never on the edge, where they were cut off)
        centres[day] = (left + right) / 2
        for row in range(len(WIND_BARB_HOURS)):
            ax.add_patch(Rectangle((left, row - 0.5), right - left, 1, zorder=0, lw=0.5, edgecolor=WIND_GRID_LINE,
                                   facecolor=WIND_CELL_SHADES[(column + row) % 2]))
    xs, ys, us, vs = [], [], [], []
    for k, t in enumerate(times):
        if t.hour in WIND_BARB_HOURS and t.minute == 0 and valid[k] and dayStarts[k] in centres:
            xs.append(centres[dayStarts[k]])
            ys.append(WIND_BARB_HOURS.index(t.hour))
            us.append(u[k])
            vs.append(v[k])
    if xs:
        ax.barbs(xs, ys, us, vs, color=WIND_LINE_COLOR, length=5.2, linewidth=1.0, pivot="middle",
                 barb_increments=WIND_BARB_SCALE, sizes=dict(emptybarb=0.1), zorder=3, clip_on=False)
    ax.set_ylim(-0.5, len(WIND_BARB_HOURS) - 0.5)
    ax.set_yticks(range(len(WIND_BARB_HOURS)))
    ax.set_yticklabels([f"{hour:02d}Z" for hour in WIND_BARB_HOURS])
    ax.set_ylabel("Barbs", fontsize=10.5)
    ax.tick_params(axis="y", length=0, labelsize=10)
    ax.tick_params(axis="x", labelsize=10)
    ax.xaxis.set_major_locator(mdates.DayLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))


def windowText(start, end):
    """"next 5 days" for a 120 h window, "next 36 hours" when it is not whole days."""
    hours = round((end - start).total_seconds() / 3600)
    if hours >= 24 and hours % 24 == 0:
        days = hours // 24
        return f"next {days} day" + ("s" if days > 1 else "")
    return f"next {hours} hours"


def drawWindRose(ax, legendAx, speed, fromDir, edges, unit, title="Wind rose"):
    """Wind rose of the hours given: share of hours per 22.5 degree sector the wind comes from, stacked by speed."""
    ax.set_theta_zero_location("N")
    ax.set_theta_direction(-1)
    sectorWidth = 360 / WIND_ROSE_SECTORS
    sector = ((fromDir + sectorWidth / 2) % 360 // sectorWidth).astype(int)
    speedBin = np.digitize(speed, edges[1:])          # 0 .. len(edges) - 1
    angles = np.deg2rad(np.arange(WIND_ROSE_SECTORS) * sectorWidth)
    base = np.zeros(WIND_ROSE_SECTORS)
    for j, color in enumerate(WIND_ROSE_COLORS[:len(edges)]):
        share = np.bincount(sector[speedBin == j], minlength=WIND_ROSE_SECTORS) / len(speed) * 100
        ax.bar(angles, share, width=np.deg2rad(sectorWidth) * 0.92, bottom=base, color=color,
               edgecolor="white", lw=0.5, zorder=3)
        base += share
    step = 5 if base.max() <= 25 else 10
    ringMax = max(step, int(np.ceil(base.max() / step) * step))
    rings = list(range(step, ringMax + 1, step))
    ax.set_ylim(0, ringMax)
    ax.set_yticks(rings)
    ax.set_yticklabels([f"{ring}%" for ring in rings], fontsize=7.5, color="grey")
    ax.set_rlabel_position(157.5)
    ax.set_xticks(np.deg2rad([0, 90, 180, 270]))
    ax.set_xticklabels(["N", "E", "S", "W"], fontsize=9.5)
    ax.tick_params(axis="x", pad=-3)
    ax.grid(color="#DDDDDD", lw=0.6)
    ax.spines["polar"].set_color("#B0B0B0")
    ax.set_facecolor(WIND_ROSE_FILL)
    ax.set_title(title + "\n(% of hours)", fontsize=10, fontweight="bold", pad=16)
    legendAx.axis("off")
    legendAx.legend(handles=[Patch(color=c, label=l) for c, l in zip(WIND_ROSE_COLORS, binLabels(edges))],
                    loc="center left", fontsize=9, frameon=False, handlelength=1.4, handleheight=1.1,
                    title=unit, title_fontsize=9, borderaxespad=0)


def drawWindBarbKey(ax, unit):
    """Sample barbs for half feather, full feather, full + half and flag."""
    half, full, flag = WIND_BARB_SCALE["half"], WIND_BARB_SCALE["full"], WIND_BARB_SCALE["flag"]
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")
    ax.add_patch(Rectangle((0.02, 0.03), 0.96, 0.94, facecolor=WIND_KEY_FILL, edgecolor=WIND_GRID_LINE, lw=0.8))
    ax.text(0.07, 0.9, f"Barbs ({unit})", fontsize=11, fontweight="bold", va="top")
    samples = [(half, f"{half} half"), (full, f"{full} full"), (full + half, f"{full + half}"), (flag, f"{flag} flag")]
    for k, (value, label) in enumerate(samples):
        x, y = (0.17 if k < 2 else 0.6), 0.64 - (k % 2) * 0.3
        ax.barbs([x], [y], [value], [0], length=6, color=WIND_LINE_COLOR, linewidth=1.2, pivot="middle",
                 barb_increments=WIND_BARB_SCALE)
        ax.text(x + 0.11, y, label, va="center", fontsize=10.5)
    ax.text(0.07, 0.07, "staff points to where wind comes from", fontsize=8.5, color="0.4", va="bottom")


def drawStationWindFigure(path, times, speed, fromDir, u, v, title, subtitle="", observed=None,
                          forecastLabel=None):
    """One station's wind figure, saved to path. Inputs are hourly, in m/s, fromDir in degrees the wind
    comes FROM. observed = (times, speeds, fromDirs) adds the NOAA observed wind to the speed and direction
    panels (dashed line, dots); the barbs and the rose stay forecast only. Returns False (and draws nothing)
    when the station has no valid hour."""
    times = list(times)
    speed, fromDir, u, v = (np.asarray(values, dtype=float) for values in (speed, fromDir, u, v))
    # hours without wind (e.g. a station outside the wind grid) are left out
    valid = np.isfinite(speed) & np.isfinite(fromDir) & np.isfinite(u) & np.isfinite(v)
    if not times or not valid.any():
        return False
    unit, factor, edges = windDisplayUnit()

    fig = plt.figure(figsize=WIND_FIGURE_SIZE)
    fig.richampBannerDrawn = True   # the heading below replaces the banner band
    # --unit both puts an mph axis right of the speed panel: leave room for it before the rose
    gs = fig.add_gridspec(3, 2, width_ratios=[2.6, 1], height_ratios=[1, 1, 1.3], hspace=0.12,
                          wspace=0.2 if UNIT_SYSTEM == "both" else 0.1,
                          left=0.07, right=0.985, top=0.83, bottom=0.075)
    fig.suptitle(title, fontsize=15, fontweight="bold", y=0.985)
    if subtitle:
        fig.text(0.5, 0.905, subtitle, ha="center", fontsize=11.5, color="0.25")

    ax = fig.add_subplot(gs[0, 0])
    ax.plot(times, speed, color=WIND_LINE_COLOR, lw=1.8, label=forecastLabel or "Forecast")
    top = np.nanmax(speed)
    if observed is not None:
        obsTimes = list(observed[0])
        obsSpeed = np.asarray(observed[1], dtype=float)
        obsDir = np.asarray(observed[2], dtype=float)
        ax.plot(obsTimes, obsSpeed, color=WIND_OBSERVED_COLOR, lw=1.5, ls="--", label="NOAA observed")
        inWindow = [times[0] <= t <= times[-1] for t in obsTimes]
        if any(inWindow) and np.isfinite(obsSpeed[inWindow]).any():
            top = max(top, np.nanmax(obsSpeed[inWindow]))
        # in the free space right of the heading, so it never covers the data
        fig.legend(*ax.get_legend_handles_labels(), loc="upper right", bbox_to_anchor=(0.985, 0.985),
                   fontsize=10, frameon=False, handlelength=2.2)
    ax.set_ylabel("Speed\n(m/s)", fontsize=10.5)    # turned into mph by --unit imperial at savefig
    ax.set_ylim(0, max(1.0, top) * 1.15)
    ax.set_xlim(times[0], times[-1])
    ax.grid(alpha=0.3)
    ax.tick_params(labelbottom=False, labelsize=10)

    # dots, not a line, so crossing north does not draw a false jump
    axd = fig.add_subplot(gs[1, 0], sharex=ax)
    axd.scatter(times, fromDir, s=5, color=WIND_LINE_COLOR, zorder=3)
    if observed is not None:
        axd.scatter(obsTimes, obsDir, s=5, color=WIND_OBSERVED_COLOR, zorder=4)
    axd.set_ylim(-20, 380)
    axd.set_yticks([0, 90, 180, 270, 360])
    axd.set_yticklabels(["N", "E", "S", "W", "N"])
    axd.set_ylabel("Wind\nfrom", fontsize=10.5)
    axd.grid(alpha=0.3)
    axd.tick_params(labelbottom=False, labelsize=10)

    drawWindBarbGrid(fig.add_subplot(gs[2, 0], sharex=ax), times, u * factor, v * factor, valid)
    roseGrid = gs[0:2, 1].subgridspec(1, 2, width_ratios=[3.0, 1], wspace=0.22)
    drawWindRose(fig.add_subplot(roseGrid[0], projection="polar"), fig.add_subplot(roseGrid[1]),
                 speed[valid] * factor, fromDir[valid], edges, unit,
                 title="Wind rose, " + windowText(times[0], times[-1]))
    drawWindBarbKey(fig.add_subplot(gs[2, 1]), unit)

    fig.savefig(path, dpi=200)
    plt.close(fig)
    return True


class Grapher:
    DATE_FORMAT = "%m/%d/%y-%HZ"    
    CONVERT_TO_WATER_DEPTH = False
        
    def extractLatitudeIndex(self, nodeIndex):
        return int(nodeIndex[1: nodeIndex.find(",")])
    
    def extractLongitudeIndex(self, nodeIndex):
        return int(nodeIndex[nodeIndex.find(",") + 1: nodeIndex.find(")")])
    
    def drawWindFigures(self, graph_directory):
        """--windFigureExists: one figure per wind station, <station>_wind.png (see drawStationWindFigure)."""
        for index in range(len(self.windFromDirections)):
            stationName = self.obsLabels[index]
            stationId = str(self.windIds[index]) if index < len(self.windIds) else ""
            if stationId in ("0", "None"):
                stationId = ""
            title = self.titlePrefix + stationName + (" — Station " + stationId if stationId else "")
            subtitle = bannerSubtitle(self.stormBanner, self.windTimes[0], self.windTimes[-1])
            observed = None
            if self.obsExists and index < len(self.obsDatapointsTimes):
                observed = (self.obsDatapointsTimes[index], self.obsDatapointsSpeeds[index],
                            self.obsDatapointsDirections[index])
            drawn = drawStationWindFigure(graph_directory + stationName + "_wind.png", self.windTimes,
                                          self.datapointsSpeeds[index], self.windFromDirections[index],
                                          self.windU[index], self.windV[index], title, subtitle,
                                          observed=observed, forecastLabel=WIND_FORECAST_LABELS.get(self.windType))
            if not drawn:
                print("No wind at " + stationName + "; no wind figure drawn", flush=True)

    def vectorSpeed(self, x,y):
        return math.sqrt(x**2 + y**2)
    
    def vectorDirection(self, x,y):
        degrees = math.degrees(math.atan2(-y,x))
        if(degrees < 0):
            return degrees + 360
        return degrees
    
    def unixTimeToDeltaHours(self, timestamp, startDate):
        startDateTimestamp = datetime.timestamp(startDate)
#         Difference in timestamp between startDate and 1938 date
        timestampDelta = timestamp - startDateTimestamp
#         startDateTimestamp - (-987120000.0)
#         return datetime.fromtimestamp(timestamp, timezone.utc)
#         timestamp = (-987120000.0) + timestampDelta
        return datetime.fromtimestamp(timestamp, timezone.utc)
        delta = datetime.fromtimestamp(timestamp, timezone.utc) - startDate
        return delta.total_seconds()/3600
    
    def backgroundImage(self, height=1400):
        """The --backgroundChoice background for the map graphs, stored south-up (row 0 at the
        south edge) as they draw it with extent=self.backgroundAxis: the gray vector map
        (basemap.py), or the region's own picture file if no basemap layer covers the region."""
        return basemap.picture(self.backgroundAxis, self.backgroundMap, height)

    def drawStationMap(self, graph_directory):
        """closest_points.png: every station of the run drawn on the --backgroundChoice map,
        numbered, with the numbered list of names beside the map; the point the model is read
        at for each station (mesh node, STOFS point) is a small cross joined to the station."""
        img = self.backgroundImage()
        west, east, north, south = self.backgroundAxis
        mapAspect = groundAspect(south, north)
        aspectRatio = (east - west) / ((north - south) * mapAspect)   # map width / height on the ground
        def stationList(lons, lats, names, modelLons, modelLats):
            """[(lon, lat, name, [model points])]; a type without station positions uses its model points."""
            aligned = len(modelLons) == len(lons) and len(lons) > 0
            if len(lons) == 0:
                lons, lats, aligned = modelLons, modelLats, False
            return [(lon, lat, name, [(modelLons[i], modelLats[i])] if aligned else [])
                    for i, (lon, lat, name) in enumerate(zip(lons, lats, names))]

        def sameSite(a, b):
            """A wind station and a tide gauge at one site: the same name, or within about 1 km."""
            if str(a[2]).strip().lower() == str(b[2]).strip().lower():
                return True
            return math.hypot((a[0] - b[0]) * math.cos(math.radians(a[1])), a[1] - b[1]) < 0.01

        wind = stationList(self.obsLongitudes, self.obsLatitudes, self.obsLabels, self.windLongitudes, self.windLatitudes) if self.windExists else []
        tide, nest = [], []
        if(self.waterExists):
            # NOAA tide gauges and NEST sensors apart, each with its station and model points
            for wanted, target in ((False, tide), (True, nest)):
                picked = [i for i in range(len(self.tideLabels)) if ((i < len(self.tideSources) and self.tideSources[i] == "NEST") == wanted)]
                if picked and len(self.waterLongitudes) >= max(picked) + 1:
                    target.extend(stationList([self.tideLongitudes[i] for i in picked], [self.tideLatitudes[i] for i in picked],
                                              [self.tideLabels[i] for i in picked],
                                              [self.waterLongitudes[i] for i in picked], [self.waterLatitudes[i] for i in picked]))
                elif picked:
                    target.extend(stationList([self.tideLongitudes[i] for i in picked], [self.tideLatitudes[i] for i in picked],
                                              [self.tideLabels[i] for i in picked], [], []))
        # A site with a wind station and a tide gauge is one marker (green); wind only red, tide gauge only blue
        both, windOnly, tideOnly = [], [], list(tide)
        for station in wind:
            match = next((gauge for gauge in tideOnly if sameSite(station, gauge)), None)
            if match is None:
                windOnly.append(station)
            else:
                tideOnly.remove(match)
                both.append((match[0], match[1], match[2], station[3] + match[3]))
        # (type, marker, color, [(lon, lat, name, [model points])])
        groups = [("Wind and tide gauge", "o", "C2", both),
                  ("Wind only" if tide else "Wind", "o", "C3", windOnly),
                  ("Tide gauge only" if wind else "NOAA tide gauge", "o", "C0", tideOnly),
                  ("NEST water-level sensor", "s", "C1", nest)]
        if(self.wavesExists):
            groups.append(("Waves", "s", "C4", stationList(self.buoyLongitudes, self.buoyLatitudes, self.buoyLabels, self.waveLongitudes, self.waveLatitudes)))
        if(self.rainExists):
            groups.append(("Rain", "^", "C9", stationList(self.gaugeLongitudes, self.gaugeLatitudes, self.gaugeLabels, self.rainLongitudes, self.rainLatitudes)))
        if(self.meshExists):
            groups.append(("Assets", "D", "C6", stationList(self.assetLongitudes, self.assetLatitudes, self.assetLabels, self.elevationLongitudes, self.elevationLatitudes)))
        if(self.velocityExists):
            groups.append(("Velocity", "v", "C5", stationList([], [], self.velocityLabels, self.velocityLongitudes, self.velocityLatitudes)))
        groups = [g for g in groups if len(g[3]) > 0]
        if not groups:
            return
        mapWidth = 9.5
        fig, (ax, listAx) = plt.subplots(1, 2, figsize=(mapWidth + 4.5, mapWidth / aspectRatio + 0.8), layout="constrained",
                                         width_ratios=[mapWidth, 4.5])
        # the background images are stored south-up, so the extent is given as the map graphs give it
        ax.imshow(img, extent=self.backgroundAxis, aspect=mapAspect)
        ax.set_xlim(west, east)
        ax.set_ylim(south, north)
        ax.set_xlabel("Longitude", fontsize=15)
        ax.set_ylabel("Latitude", fontsize=15)
        ax.tick_params(labelsize=13)
        fig.richampBannerDrawn = True   # the banner is the subtitle here, not a band above the map
        fig.suptitle("Station locations", fontsize=16, fontweight="bold")
        subtitle = bannerSubtitle(self.stormBanner)
        if subtitle:
            ax.set_title(subtitle, fontsize=11.5, color="0.25")
        listAx.axis("off")
        number = 0
        lines = []   # (text, color, bold)
        modelDrawn = False
        for typeName, marker, color, stations in groups:
            for lon, lat, name, modelPoints in stations:
                for modelLon, modelLat in modelPoints:
                    ax.plot([lon, modelLon], [lat, modelLat], color="0.2", linewidth=0.6, zorder=3)
                    ax.scatter([modelLon], [modelLat], marker="x", s=28, color="0.2", linewidths=0.9, zorder=4,
                               label=None if modelDrawn else "point the model is read at")
                    modelDrawn = True
            ax.scatter([st[0] for st in stations], [st[1] for st in stations], marker=marker, s=190, color=color,
                       edgecolors="white", linewidths=1.0, zorder=5, label=typeName)
            lines.append((typeName, color, True))
            for lon, lat, name, _ in stations:
                number += 1
                ax.text(lon, lat, str(number), ha="center", va="center", fontsize=6.5, color="white", fontweight="bold", zorder=6)
                lines.append((f"{number:>2}  {name}", "0.15", False))
        ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.08), ncol=2, fontsize=14, frameon=False,
                  markerscale=1.25, handletextpad=0.5, columnspacing=2.2)
        # the list beside the map, in two columns when it is long
        columns = 2 if len(lines) > 34 else 1
        perColumn = -(-len(lines) // columns)
        fontSize = 12 if perColumn <= 26 else 9
        lineHeight = min(0.034, 0.96 / max(perColumn, 1))
        for column in range(columns):
            for row, (label, color, bold) in enumerate(lines[column * perColumn:(column + 1) * perColumn]):
                listAx.text(0.02 + column * 0.5, 0.98 - row * lineHeight, label, transform=listAx.transAxes, ha="left", va="top",
                            fontsize=fontSize, color=color, fontweight="bold" if bold else "normal", family="monospace" if not bold else None)
        # Most important town names (vector basemap only), kept clear of the station numbers
        basemap.label(ax, self.backgroundAxis, fontsize=9, zorder=7)
        # The map keeps its true ground scale, so it can be shorter than the slot the layout gives it;
        # shrink the figure height to the map so there is no empty band above and below it.
        fitFigureToMap(fig, ax)
        fig.savefig(graph_directory + 'closest_points.png', dpi=MAP_DPI, facecolor="white", bbox_inches="tight", pad_inches=0.1)
        plt.close()

    def obsLabelFor(self, index):
        """Legend name of station index's observed water series."""
        return self.tideObsLabels[index] if index < len(self.tideObsLabels) else self.obsWaterLabel

    def generateSplitWaterGraph(self, index, graph_directory, statisticsCsvRows):
        """The STOFS-only station graph: the water surface (WATER against the observed levels)
        above the tide alone (TIDEWATER against the NOAA tide predictions), each pair with
        its own statistics. Saved under the same name as the single-panel water graph."""
        lineWidth = 2.0
        stationName = self.tideLabels[index]
        stationId = self.tideIds[index] if index < len(self.tideIds) else ""
        haveObserved = self.tideExists and index < len(self.tideDatapointsTimes)
        havePredicted = self.tideExists and index < len(self.tideDatapointsPredictionTimes) and len(self.tideDatapointsPredictionTimes[index]) > 0
        # (y label, model label, color, style, model times, model values, reference label, reference times, reference values)
        pairs = [
            ("Water Level (m)", self.waterLabel, "C0", "-", self.waterTimes, self.datapointsWaters[index], self.obsLabelFor(index),
             self.tideDatapointsTimes[index] if haveObserved else [], self.tideDatapointsWaters[index] if haveObserved else []),
            ("Tide Level (m)", self.tidewaterLabel, "C4", "-.", self.tidewaterTimes, self.datapointsTidewaters[index], "NOAA Predicted Tide",
             self.tideDatapointsPredictionTimes[index] if havePredicted else [], self.tideDatapointsPredictionWaters[index] if havePredicted else []),
        ]
        statistics = [waterStatistics(times, values, referenceTimes, referenceValues) if len(referenceTimes) > 1 else None
                      for _, _, _, _, times, values, _, referenceTimes, referenceValues in pairs]
        statisticsRows = sum(stats is not None for stats in statistics)
        heights = [4.2, 4.2]
        if statisticsRows:
            heights.append(0.3 * statisticsRows + 0.85)
        fig, axes = plt.subplots(len(heights), 1, figsize=(11, sum(heights) + 0.4), layout="constrained", height_ratios=heights)
        fig.richampBannerDrawn = True
        title = self.titlePrefix + stationName
        if stationId:
            title += " \u2014 Station " + stationId
        fig.suptitle(title, fontsize=15, fontweight="bold")
        subtitle = bannerSubtitle(self.stormBanner, self.waterTimes[0], self.waterTimes[-1])
        for panel, (ax, (yLabel, label, color, style, times, values, referenceLabel, referenceTimes, referenceValues)) in enumerate(zip(axes[:2], pairs)):
            ax.plot(times, values, label=label, color=color, linestyle=style, linewidth=lineWidth)
            if len(referenceTimes) > 0:
                ax.plot(referenceTimes, referenceValues, label=referenceLabel, color="C1", linestyle="--", linewidth=lineWidth)
            if panel == 0 and subtitle:
                ax.set_title(subtitle, fontsize=11, color="0.25")
            ax.set_ylabel(yLabel, fontsize=12)
            ax.tick_params(labelsize=10)
            ax.margins(x=0)
            # Headroom above the highest crest so the legend sits clear of the data
            low, high = ax.get_ylim()
            ax.set_ylim(low, high + 0.15 * (high - low))
            ax.xaxis.set_major_locator(mdates.DayLocator(tz=timezone.utc))
            ax.xaxis.set_major_formatter(plt.FuncFormatter(
                lambda value, position: (lambda d: f"{d:%b} {d.day}")(mdates.num2date(value, tz=timezone.utc))))
            plt.setp(ax.get_xticklabels(), rotation=30, ha="right")
            ax.grid(True, which="major", color="0.88", linewidth=0.6)
            ax.set_axisbelow(True)
            ax.set_facecolor("white")
            ax.legend(loc="best", fontsize=10, frameon=True, framealpha=0.9, edgecolor="0.8",
                      ncol=2, handlelength=2.6, borderpad=0.4, columnspacing=1.2)
        axes[1].set_xlim(axes[0].get_xlim())
        axes[0].tick_params(labelbottom=False)
        if statisticsRows:
            tableRows = []
            for (yLabel, label, color, style, times, values, referenceLabel, referenceTimes, referenceValues), stats in zip(pairs, statistics):
                if stats is not None:
                    tableRows.append((label, color, stats))
                    statisticsCsvRows.append([stationName, stationId, label + " vs " + referenceLabel, stats["n"], stats["bias"],
                                              stats["mae"], stats["rmse"], stats["r"]])
            references = [referenceLabel + (" (water)" if panel == 0 else " (tide)")
                          for panel, (stats, (_, _, _, _, _, _, referenceLabel, _, _)) in enumerate(zip(statistics, pairs)) if stats is not None]
            drawStatisticsTable(axes[2], tableRows, self.obsWaterLabel, title="Full-period statistics vs " + " and ".join(references))
        fig.savefig(graph_directory + stationName + '_water.png', dpi=200, facecolor="white", bbox_inches='tight', pad_inches=0.05)
        plt.close()

    def extrapolateWindToTenMeterHeight(self, windVelocity, altitude):
        return windVelocity
    #     WIND_PROFILE_EXPONENT = 0.11
    #     return windVelocity * ((10.0/altitude)**WIND_PROFILE_EXPONENT)
    
    def styleMapAxes(self, ax, title, timestamp=None):
        """One look for every map: bold 14 pt title with the run's prefix and, on a frame,
        the time below the map as YYYY-MM-DD HH:MM UTC in 10 pt."""
        ax.set_title(self.titlePrefix + title, fontsize=14, fontweight="bold")
        if timestamp is not None:
            ax.set_xlabel(self.mapTimeText(timestamp), fontsize=10)

    def mapTimeText(self, timestamp):
        return datetime.fromtimestamp(int(timestamp), timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    def writeMapMovie(self, graph_directory, name, times, drawFirstFrame, videoTitle):
        """Map movie made the way writeWaterVideo makes the water movie: one figure, fixed parts drawn once.

        drawFirstFrame(0) builds the complete figure for the first time step and returns
        (fig, ax, update); update(index) only swaps the field data. Each frame is one render
        taken straight from memory, cropped like a tight savefig, and passed to writeVideo
        (.mp4 with ffmpeg, else .avi). No frame PNGs are written.
        """
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        fig, ax, update = drawFirstFrame(0)
        fig.set_dpi(MAP_DPI)
        canvas = FigureCanvasAgg(fig)
        convertFigureUnits(fig)
        if _bannerLines:
            stampFigureBanner(fig, _bannerLines)
        canvas.draw()
        # crop box of a tight save (0.1 in pad), padded to a multiple of 16 px for video players
        figureWidth, figureHeight = canvas.get_width_height()
        tight = fig.get_tightbbox(canvas.get_renderer()).padded(0.1)
        left = max(0, int(math.floor(tight.x0 * MAP_DPI)))
        right = min(figureWidth, int(math.ceil(tight.x1 * MAP_DPI)))
        top = max(0, figureHeight - int(math.ceil(tight.y1 * MAP_DPI)))
        bottom = min(figureHeight, figureHeight - int(math.floor(tight.y0 * MAP_DPI)))
        width = -(-(right - left) // 16) * 16
        height = -(-(bottom - top) // 16) * 16

        def makeFrames():
            for index in range(len(times)):
                if(index % 10 == 0 or index == len(times) - 1):   # frames print nothing else
                    print("%s map frame %d/%d" % (name, index + 1, len(times)), flush=True)
                update(index)
                ax.xaxis.label.set_text(self.mapTimeText(times[index]))
                canvas.draw()
                image = np.asarray(canvas.buffer_rgba())[top:bottom, left:right, :3]
                frame = np.full((height, width, 3), 255, dtype=np.uint8)
                frame[:image.shape[0], :image.shape[1]] = image
                yield frame

        writeVideo(graph_directory + name, makeFrames, width, height, MAP_VIDEO_FPS, title=videoTitle)
        plt.close(fig)
        gc.collect()

    def drawWaterSwath(self, outputFile, swathWaters, rasterizer, plotAxis, img, aspectRatio,
                       cmapName="Blues", vminSwath=0, vmax=3, colorbarLabel="Max Water Elevation (m)",
                       matlabColorbar=False):
        """Max water level over the run on the background map, saved as outputFile.

        matlabColorbar=True draws the colour bar the way MATLAB's plot_max_inundation.m did:
        one continuous bar as tall as the map, with round tick values.
        """
        levels = 100
        levelBoundariesSwath = np.linspace(vminSwath, vmax, levels + 1)
        # Swath is always >= 0 (max over the run), so a one-hue sequential
        # ramp reads better than a diverging one with nothing below center.
        swathCmap = plt.get_cmap(cmapName)
        assetColor = "#eb6834"       # orange
        buoyColor = "#1baf7a"        # aqua
        datapointColor = "#4a3aa7"   # violet

        print(len(swathWaters), len(self.mapWaterMaskedTriangles))
        # Size the figure to the map's shape (aspectRatio is the true ground scale) so it has no empty margins
        west, east, south, north = plotAxis
        mapWidthOverHeight = (east - west) / ((north - south) * aspectRatio)
        fig, ax = plt.subplots(figsize=(9 * mapWidthOverHeight + 1.6, 9), dpi=MAP_DPI)
        plt.imshow(img, alpha=0.5, extent=self.backgroundAxis, aspect=aspectRatio, zorder=2)
        basemap.label(plt.gca(), self.backgroundAxis)   # most important town names (vector basemap only)
        # A node that never got wet keeps the -99999 fill in the max, so it stays blank
        swathImage = rasterizer.imshow(ax, swathWaters, cmap=swathCmap, vmin=vminSwath, vmax=vmax, aspect=aspectRatio, zorder=1)
        ax.scatter(self.waterLongitudes, self.waterLatitudes, label="Datapoints", color=datapointColor, edgecolors="white", linewidths=0.5, s=30, zorder=3)
        if(self.buoyExists):
                ax.scatter(self.buoyLongitudes, self.buoyLatitudes, label="Buoy", zorder=3, color=buoyColor, edgecolors="white", linewidths=0.5, s=30)
        if(self.meshExists):
            ax.scatter(self.assetLongitudes, self.assetLatitudes, label="Assets", zorder=4, alpha=0.85, marker="o", s=35, color=assetColor, edgecolors="white", linewidths=0.5)

        plt.axis(plotAxis)
        self.styleMapAxes(ax, "Water Swath")
        ax.legend(loc="upper right", framealpha=0.9, fontsize=8)
        if(matlabColorbar):
            # Place the bar against the map as drawn (the fixed aspect narrows the axes box)
            fig.canvas.draw()
            mapBox = ax.get_position()
            colorbarAx = fig.add_axes([mapBox.x1 + 0.02, mapBox.y0, 0.03, mapBox.height])
            colorbar = fig.colorbar(swathImage, cax=colorbarAx)
            roundColorbarTicks(colorbar)
            colorbar.set_label(colorbarLabel)
        else:
            roundColorbarTicks(plt.colorbar(
                ScalarMappable(norm=mcolors.Normalize(vmin=vminSwath, vmax=vmax), cmap=swathCmap),
                boundaries=levelBoundariesSwath,
                values=(levelBoundariesSwath[:-1] + levelBoundariesSwath[1:]) / 2,
                label=colorbarLabel,
                ax=plt.gca()
            ), mapAx=ax)
        plt.savefig(outputFile, bbox_inches="tight")
        print("Wrote " + outputFile, flush=True)
        plt.close()

    def writeWaterVideo(self, graph_directory, rasterizer, plotAxis, img):
        """Draw the water-surface elevation frames into one fixed 16:9 figure and save the video.

        Only presentation lives here: the field is the rasterizer's linear
        interpolation of the ADCIRC node values, dry nodes stay blank, and every
        frame shares one color normalization. Static artists (axes, colorbar,
        coastline, stations) are drawn once; each frame only swaps the field
        data, the timestamp and any runup lines.
        """
        from matplotlib.backends.backend_agg import FigureCanvasAgg
        from matplotlib.ticker import MaxNLocator, FuncFormatter
        from matplotlib import patheffects

        fontSizes = WATER_VIDEO_FONT_SIZES
        west, east, south, north = WATER_VIDEO_EXTENT or plotAxis
        if WATER_VIDEO_EXTENT:
            rasterizer = MeshRasterizer(self.mapWaterPointsLongitudes, self.mapWaterPointsLatitudes,
                                        self.mapWaterTriangles, self.mapWaterMaskedTriangles, [west, east, south, north])

        vmin, vmax = WATER_VIDEO_VMIN, WATER_VIDEO_VMAX
        if vmin is None or vmax is None:
            # One range for the whole run (never per frame): the wet extremes over
            # every frame, rounded outward to WATER_VIDEO_AUTO_ROUND, at least one step each side of 0
            step = WATER_VIDEO_AUTO_ROUND
            low, high = np.inf, -np.inf
            for frameWaters in self.mapWaters:
                wet = np.asarray(frameWaters)
                wet = wet[wet != MeshRasterizer.DRY]
                if wet.size:
                    low, high = min(low, float(wet.min())), max(high, float(wet.max()))
            if not np.isfinite(low):
                low, high = -step, step
            if vmin is None:
                vmin = min(-step, math.floor(low / step) * step)
            if vmax is None:
                vmax = max(step, math.ceil(high / step) * step)
            print("Water video color range", vmin, "to", vmax, "m (run extremes", low, "to", high, ")", flush=True)
        cmap = plt.get_cmap(WATER_VIDEO_CMAP)
        if WATER_VIDEO_CMAP_TRIM > 0:
            # Drop the near-white middle of the diverging map so small set-up or
            # set-down is still clearly colored; 0 m is the sharp blue/red boundary
            half = 128
            cmap = mcolors.ListedColormap(np.vstack([cmap(np.linspace(0, 0.5 - WATER_VIDEO_CMAP_TRIM, half)),
                                                     cmap(np.linspace(0.5 + WATER_VIDEO_CMAP_TRIM, 1, half))]))
        if vmin < 0 < vmax:
            norm = mcolors.TwoSlopeNorm(vmin=vmin, vcenter=0, vmax=vmax)
        else:
            norm = mcolors.Normalize(vmin=vmin, vmax=vmax)
        levelBoundaries = np.linspace(vmin, vmax, 101)
        tickStep = WATER_VIDEO_TICK_STEP
        if tickStep is None:
            span = vmax - vmin
            tickStep = 0.1 if span <= 1 else 0.25 if span <= 2 else 0.5 if span <= 5 else 1.0
        # Ticks on whole multiples of the step (so 0 is always one when it is in range)
        ticks = np.arange(math.ceil(vmin / tickStep - 1e-9), math.floor(vmax / tickStep + 1e-9) + 1) * tickStep
        label = "Water-Surface Elevation (m" + (" " + WATER_VIDEO_DATUM if WATER_VIDEO_DATUM else "") + ")"

        # True geographic shape: a degree of longitude is cos(latitude) as long as
        # a degree of latitude, so the map is drawn taller than it is wide here.
        lonScale = math.cos(math.radians((south + north) / 2))
        mapAspect = (north - south) / ((east - west) * lonScale)   # on-screen height / width

        # Layout in inches, left to right: lat ticks | map | colorbar | colorbar label.
        # The map takes the full frame height and the title/timestamp sit inside
        # it, so with WATER_VIDEO_WIDTH_PX = None the frame is only as wide as needed.
        dpi = WATER_VIDEO_DPI
        figH = WATER_VIDEO_HEIGHT_PX / dpi
        marginTop, marginBottom, marginLeft = 0.2, 0.45, 0.65
        cbarGap, cbarW, cbarLabelW = 0.18, 0.24, 1.25
        marginRight = cbarGap + cbarW + cbarLabelW
        mapH = figH - marginTop - marginBottom
        mapW = mapH / mapAspect
        if WATER_VIDEO_WIDTH_PX:
            figW = WATER_VIDEO_WIDTH_PX / dpi
            if mapW > figW - marginLeft - marginRight:   # a wide extent is limited by width instead
                mapW = figW - marginLeft - marginRight
                mapH = mapW * mapAspect
        else:
            # Rounded up to a multiple of 16 pixels; KMPlayer garbles MJPEG at some odd widths
            figW = math.ceil((marginLeft + mapW + marginRight) * dpi / 16) * 16 / dpi
        mapLeft = marginLeft + (figW - marginLeft - mapW - marginRight) / 2
        mapBottom = marginBottom + (figH - marginTop - marginBottom - mapH) / 2

        with plt.rc_context({"font.family": WATER_VIDEO_FONT}):
            fig = Figure(figsize=(figW, figH), dpi=dpi, facecolor="white")
            canvas = FigureCanvasAgg(fig)
            ax = fig.add_axes([mapLeft / figW, mapBottom / figH, mapW / figW, mapH / figH])
            ax.set_facecolor(WATER_VIDEO_LAND_COLOR)

            streetMap = None
            if WATER_VIDEO_STREET_BASEMAP:
                # Gray land / white water map drawn from the vector basemap (basemap.py); row 0 is the north edge
                streetMap = basemap.crop(self.backgroundAxis, height=int(round(mapH * dpi)))
                if streetMap is not None:
                    bgWest, bgEast, bgNorth, bgSouth = self.backgroundAxis
                    ax.imshow(streetMap * WATER_VIDEO_STREET_SHADE, extent=(bgWest, bgEast, bgSouth, bgNorth),
                              origin="upper", cmap="gray", vmin=0, vmax=1, interpolation="antialiased", zorder=0)
                else:
                    print("The vector basemap (maps/vector/) does not cover this region; no gray map", flush=True)
            if streetMap is None and WATER_VIDEO_BASEMAP and img is not None:
                # Desaturated and lightened toward white so it gives context without competing
                photo = np.asarray(img, dtype=np.float32)[..., :3]
                if photo.max() > 1.0:
                    photo = photo / 255.0
                photo = 0.5 * photo + 0.5 * photo.mean(axis=2, keepdims=True)
                photo = 1.0 - WATER_VIDEO_BASEMAP_ALPHA * (1.0 - photo)
                ax.imshow(photo, extent=self.backgroundAxis, zorder=0)

            field = rasterizer.imshow(ax, self.mapWaters[0], cmap=cmap, norm=norm,
                                      alpha=WATER_VIDEO_FIELD_ALPHA, zorder=1)

            if WATER_VIDEO_COASTLINE:
                # Outline of the nodes that stay wet in every frame (the normal water
                # body); flooding shows as color beyond it. Drawn once, never changes.
                alwaysWet = np.ones(len(self.mapWaters[0]), dtype=bool)
                for frameWaters in self.mapWaters:
                    alwaysWet &= np.asarray(frameWaters) != MeshRasterizer.DRY
                wetFraction = rasterizer.values(alwaysWet.astype(np.float32))
                rWest, rEast, rSouth, rNorth = rasterizer.extent
                gridX = rWest + (np.arange(rasterizer.width) + 0.5) * (rEast - rWest) / rasterizer.width
                gridY = rSouth + (np.arange(rasterizer.height) + 0.5) * (rNorth - rSouth) / rasterizer.height
                if np.isfinite(wetFraction).any() and np.nanmax(wetFraction) > 0.5 > np.nanmin(wetFraction):
                    ax.contour(gridX, gridY, wetFraction, levels=[0.5], colors=WATER_VIDEO_COASTLINE_COLOR,
                               linewidths=0.6, zorder=2)

            bordersFile = os.path.join(os.path.dirname(os.path.abspath(__file__)), WATER_VIDEO_STATE_BORDERS)
            if WATER_VIDEO_STATE_BORDERS and os.path.exists(bordersFile):
                # Dashed state borders over a white underlay, drawn once
                with open(bordersFile) as file:
                    borders = json.load(file)
                # Only maps inside the area the file was made for; outside it the
                # borders are incomplete and show as stray pieces
                boxWest, boxSouth, boxEast, boxNorth = borders.get("box", [-180, -90, 180, 90])
                insideBox = boxWest <= west and east <= boxEast and boxSouth <= south and north <= boxNorth
                for line in (borders["lines"] if insideBox else []):
                    line = np.asarray(line)
                    if (line[:, 0].max() < west or line[:, 0].min() > east
                            or line[:, 1].max() < south or line[:, 1].min() > north):
                        continue
                    ax.plot(line[:, 0], line[:, 1], color="white", linewidth=2.6, alpha=0.8, zorder=2.5)
                    ax.plot(line[:, 0], line[:, 1], color="#333333", linewidth=1.2, dashes=(5, 2.5), zorder=2.6)

            if(self.meshExists):
                ax.scatter(self.assetLongitudes, self.assetLatitudes, label="Assets", zorder=3, marker="o", s=30,
                           color="#eb6834", edgecolors="white", linewidths=0.6)
            if(self.obsExists):
                ax.scatter(self.tideLongitudes, self.tideLatitudes, label="Observation stations", zorder=3, marker="o",
                           s=30, color="#256abf", edgecolors="white", linewidths=0.6)
                for tideIndex in range(len(self.tideLabels)):
                    ax.annotate(self.tideLabels[tideIndex], (self.tideLongitudes[tideIndex], self.tideLatitudes[tideIndex]),
                                xytext=(4, 3), textcoords="offset points", fontsize=fontSizes["station"], color="#222222",
                                zorder=4)

            ax.set_xlim(west, east)
            ax.set_ylim(south, north)
            ax.set_aspect(1 / lonScale, adjustable="box", anchor="C")
            # About 5-7 round ticks per side whatever the extent (1, 2 or 5 x 10^n
            # degrees), with just enough decimals to tell them apart
            for axis, span in ((ax.xaxis, east - west), (ax.yaxis, north - south)):
                axis.set_major_locator(MaxNLocator(nbins=6, steps=[1, 2, 5, 10]))
                decimals = max(1, -math.floor(math.log10(span / 6)))
                axis.set_major_formatter(FuncFormatter(
                    lambda value, position, decimals=decimals: f"{value:.{decimals}f}".replace("-", "−")))
            ax.tick_params(labelsize=fontSizes["ticks"], colors="#444444", length=3, width=0.6)
            for spine in ax.spines.values():
                spine.set_linewidth(0.6)
                spine.set_color("#666666")

            # Colorbar the height of the map, just to its right, fixed for every frame
            cax = fig.add_axes([(mapLeft + mapW + cbarGap) / figW, mapBottom / figH, cbarW / figW, mapH / figH])
            colorbar = fig.colorbar(ScalarMappable(norm=norm, cmap=cmap), cax=cax, boundaries=levelBoundaries,
                                    values=(levelBoundaries[:-1] + levelBoundaries[1:]) / 2, ticks=ticks)
            colorbar.ax.yaxis.set_major_formatter(
                FuncFormatter(lambda value, position: "0" if abs(value) < 1e-9
                              else f"{value:.2f}".rstrip("0").rstrip(".").replace("-", "−")))
            colorbar.ax.tick_params(labelsize=fontSizes["cbar_ticks"], colors="#333333", length=3, width=0.6)
            colorbar.outline.set_linewidth(0.6)
            colorbar.set_label(label, fontsize=fontSizes["cbar_label"], color="#222222", labelpad=10)
            convertFigureUnits(fig)   # the video is not saved with savefig, so convert here

            # White halo keeps labels readable over both land and the colored field
            halo = [patheffects.withStroke(linewidth=3, foreground="white")]

            # Reference places, drawn once: inside the vector basemap the most important town names
            # (basemap.label, by population); elsewhere the hand-made list below
            if basemap.covers(self.backgroundAxis):
                basemap.label(ax, self.backgroundAxis, fontsize=fontSizes["city"], zorder=5)
                places = []
            else:
                places = WATER_VIDEO_PLACES if east - west <= WATER_VIDEO_PLACES_MAX_DEGREES else []
            for name, lon, lat, kind, align in places:
                if not (west <= lon <= east and south <= lat <= north):
                    continue
                if kind == "city":
                    ax.plot(lon, lat, "o", markersize=3.5, color="#222222", markeredgecolor="white",
                            markeredgewidth=0.6, zorder=4)
                    offset = {"left": 5, "right": -5}.get(align, 0)
                    ax.annotate(name, (lon, lat), xytext=(offset, 0), textcoords="offset points", ha=align,
                                va="center", fontsize=fontSizes["city"], color="#222222", path_effects=halo, zorder=5,
                                clip_on=True)
                elif kind == "water":
                    ax.text(lon, lat, name, ha=align, va="center", fontsize=fontSizes["water"], style="italic",
                            color="#2b4a6b", path_effects=halo, zorder=5, clip_on=True)
                else:
                    ax.text(lon, lat, name, ha=align, va="center", fontsize=fontSizes["region"], color="#666666",
                            path_effects=halo, zorder=5, clip_on=True)

            if streetMap is not None and WATER_VIDEO_STREET_CREDIT and basemap.credit(self.backgroundAxis):
                # Source credit, small in the lower-right corner of the map
                ax.annotate(basemap.credit(self.backgroundAxis), (1, 0), xycoords="axes fraction", xytext=(-4, 3),
                            textcoords="offset points", ha="right", va="bottom", fontsize=6, color="#333333",
                            path_effects=halo, zorder=6)

            barKm = WATER_VIDEO_SCALE_BAR_KM
            barLabel = f"{barKm:g} km" if barKm else ""
            if barKm is None:
                # Largest round length up to a fifth of the map width, in m/km or ft/mi
                mapKm = (east - west) * 111.32 * lonScale
                if imperial():
                    lengths = [(feet * 0.0003048, f"{feet} ft") for feet in (20, 50, 100, 200, 500, 1000, 2000)]
                    lengths += [(miles * 1.609344, f"{miles} mi") for miles in (1, 2, 5, 10, 20, 50, 100, 200, 500)]
                else:
                    lengths = [(meters / 1000, f"{meters} m") for meters in (5, 10, 20, 50, 100, 200, 500)]
                    lengths += [(km, f"{km} km") for km in (1, 2, 5, 10, 20, 50, 100, 200, 500, 1000)]
                fitting = [length for length in lengths if length[0] <= mapKm / 5] or lengths[:1]
                barKm, barLabel = fitting[-1]
            if barKm:
                # Scale bar in the lower-left corner; length uses the map's mid-latitude
                barDegrees = barKm / (111.32 * lonScale)
                barX = west + 0.05 * (east - west)
                barY = south + 0.04 * (north - south)
                ax.plot([barX, barX + barDegrees], [barY, barY], color="#222222", linewidth=2.5,
                        solid_capstyle="butt", path_effects=halo, zorder=5)
                ax.annotate(barLabel, (barX + barDegrees / 2, barY), xytext=(0, 5),
                            textcoords="offset points", ha="center", va="bottom", fontsize=fontSizes["scale"],
                            color="#222222", path_effects=halo, zorder=5)

            # Title, the one timestamp and optional annotations, stacked in the
            # upper-left corner of the map on a dimmed white box so they read
            # over the street map; the red timestamp is what changes each frame
            from matplotlib.patches import FancyBboxPatch
            from matplotlib.transforms import Bbox
            headerEffects = [] if WATER_VIDEO_HEADER_BOX_ALPHA > 0 else halo
            headerTexts = []
            cursor = -12
            if WATER_VIDEO_TITLE:
                headerTexts.append(ax.annotate(self.titlePrefix + WATER_VIDEO_TITLE, (0, 1), xycoords="axes fraction",
                                               xytext=(14, cursor), textcoords="offset points", ha="left", va="top",
                                               fontsize=fontSizes["title"], color="#222222",
                                               path_effects=headerEffects, zorder=7))
                cursor -= fontSizes["title"] * 1.45
            # Starts on the first time so the box below is measured with real text
            timeText = ax.annotate(datetime.fromtimestamp(self.mapWaterTimes[0], timezone.utc).strftime(WATER_VIDEO_TIME_FORMAT),
                                   (0, 1), xycoords="axes fraction", xytext=(14, cursor), textcoords="offset points",
                                   ha="left", va="top", fontsize=fontSizes["time"], color=WATER_VIDEO_TIME_COLOR,
                                   path_effects=headerEffects, zorder=7)
            headerTexts.append(timeText)
            cursor -= fontSizes["time"] * 1.35
            for annotation in WATER_VIDEO_ANNOTATIONS:
                headerTexts.append(ax.annotate(annotation, (0, 1), xycoords="axes fraction", xytext=(14, cursor),
                                               textcoords="offset points", ha="left", va="top",
                                               fontsize=fontSizes["annotation"], color="#333333",
                                               path_effects=headerEffects, zorder=7))
                cursor -= fontSizes["annotation"] * 1.5
            if WATER_VIDEO_HEADER_BOX_ALPHA > 0:
                # Box around the measured text (the time format has a fixed width), drawn once
                canvas.draw()
                renderer = canvas.get_renderer()
                textBox = Bbox.union([text.get_window_extent(renderer) for text in headerTexts]).padded(10)
                (boxX0, boxY0), (boxX1, boxY1) = ax.transAxes.inverted().transform(
                    [[textBox.x0, textBox.y0], [textBox.x1 + 6, textBox.y1]])
                ax.add_patch(FancyBboxPatch((boxX0, boxY0), boxX1 - boxX0, boxY1 - boxY0,
                                            boxstyle="round,pad=0,rounding_size=0.012", transform=ax.transAxes,
                                            facecolor="white", alpha=WATER_VIDEO_HEADER_BOX_ALPHA,
                                            edgecolor="#9a9a9a", linewidth=0.7, zorder=6))
            if(self.meshExists or self.obsExists):
                ax.legend(loc="lower right", framealpha=0.85, edgecolor="none", fontsize=fontSizes["legend"],
                          handletextpad=0.4)

            frameCount = len(self.mapWaterTimes)
            # Exact even pixel size for the encoder: Agg truncates figsize * dpi, so
            # a 9.12 in figure can render 911 px wide; frames are padded/cropped to this.
            frameWidth = int(round(figW * dpi / 2)) * 2
            frameHeight = int(round(figH * dpi / 2)) * 2

            def makeFrames():
                for index in range(frameCount):
                    field.set_data(rasterizer.values(self.mapWaters[index]))
                    timeText.set_text(datetime.fromtimestamp(self.mapWaterTimes[index], timezone.utc)
                                      .strftime(WATER_VIDEO_TIME_FORMAT))
                    # Runup lines change every frame; remember what they add so it can be removed after drawing
                    frameArtists = []
                    if(self.runupExists):
                        before = set(ax.get_children())
                        for runupIndex, runupLabel in enumerate(self.runupLabels):
                            self.plotExtendedLines(ax, runupIndex, index, runupLabel)
                        frameArtists = [artist for artist in ax.get_children() if artist not in before]
                    canvas.draw()
                    rendered = np.asarray(canvas.buffer_rgba())[:frameHeight, :frameWidth, :3]
                    frame = np.full((frameHeight, frameWidth, 3), 255, dtype=np.uint8)
                    frame[:rendered.shape[0], :rendered.shape[1]] = rendered
                    for artist in frameArtists:
                        artist.remove()
                    if(index % 50 == 0):
                        print("  water map frame", index, "of", frameCount, flush=True)
                    yield frame

            writeVideo(graph_directory + "water", makeFrames, frameWidth, frameHeight, WATER_VIDEO_FPS)

    def plotExtendedLines(self, ax, runupIndex, index, runupLabel):
        # Get coordinates for waterline (two points)
        waterline_lon1 = float(self.datapointsWaterlineLongitudes[runupIndex][index][0])
        waterline_lat1 = float(self.datapointsWaterlineLatitudes[runupIndex][index][0])
        waterline_lon2 = float(self.datapointsWaterlineLongitudes[runupIndex][index][1])
        waterline_lat2 = float(self.datapointsWaterlineLatitudes[runupIndex][index][1])
    
        # Get coordinates for runup line (two points)
        runup_lon1 = float(self.datapointsRunupLongitudes[runupIndex][index][0])
        runup_lat1 = float(self.datapointsRunupLatitudes[runupIndex][index][0])
        runup_lon2 = float(self.datapointsRunupLongitudes[runupIndex][index][1])
        runup_lat2 = float(self.datapointsRunupLatitudes[runupIndex][index][1])
    
        # Initialize geodesic calculator
        geod = Geodesic.WGS84
    
        # Calculate waterline properties
        water_g = geod.Inverse(waterline_lat1, waterline_lon1, waterline_lat2, waterline_lon2)
        water_length = water_g['s12']
        water_azi1 = water_g['azi1']  # Forward azimuth from point 1
        water_azi2 = water_g['azi2']  # Forward azimuth from point 2
    
        # Calculate runup line properties
        runup_g = geod.Inverse(runup_lat1, runup_lon1, runup_lat2, runup_lon2)
        runup_length = runup_g['s12']
        runup_azi1 = runup_g['azi1']
        runup_azi2 = runup_g['azi2']
    
        # Calculate extension distance (10x original length)
        water_ext_dist = water_length * 10
        runup_ext_dist = runup_length * 10
    
        # Extend waterline - backward from point 1
        water_back = geod.Direct(waterline_lat1, waterline_lon1, water_azi1 + 180, water_ext_dist)
        water_extend_back_lon = water_back['lon2']
        water_extend_back_lat = water_back['lat2']
    
        # Extend waterline - forward from point 2
        water_forward = geod.Direct(waterline_lat2, waterline_lon2, water_azi2, water_ext_dist)
        water_extend_forward_lon = water_forward['lon2']
        water_extend_forward_lat = water_forward['lat2']
    
        # Extend runup - backward from point 1
        runup_back = geod.Direct(runup_lat1, runup_lon1, runup_azi1 + 180, runup_ext_dist)
        runup_extend_back_lon = runup_back['lon2']
        runup_extend_back_lat = runup_back['lat2']
    
        # Extend runup - forward from point 2
        runup_forward = geod.Direct(runup_lat2, runup_lon2, runup_azi2, runup_ext_dist)
        runup_extend_forward_lon = runup_forward['lon2']
        runup_extend_forward_lat = runup_forward['lat2']
    
        # Create lists for plotting
        waterline_lons = [water_extend_back_lon, waterline_lon1, waterline_lon2, water_extend_forward_lon]
        waterline_lats = [water_extend_back_lat, waterline_lat1, waterline_lat2, water_extend_forward_lat]
        runup_lons = [runup_extend_back_lon, runup_lon1, runup_lon2, runup_extend_forward_lon]
        runup_lats = [runup_extend_back_lat, runup_lat1, runup_lat2, runup_extend_forward_lat]
    
        # Plot the extended lines
        ax.plot(waterline_lons, waterline_lats,
                label=runupLabel, zorder=3, alpha=0.7,
                marker=".", color="green")
        ax.plot(runup_lons, runup_lats,
                label=runupLabel, zorder=3, alpha=0.7,
                marker=".", color="red")
                
    def findMatchingIndices(self, string_array, match_string):
        return [i for i, s in enumerate(string_array) if match_string in s]

    # Usage example:
    # plot_extended_lines(self, ax, runupIndex, index, runupLabel)

    def __init__(self, dataToGraph={}, STATIONS_FILE="", backgroundMap="", backgroundAxis=[], titlePrefix="", stormBanner="", obsWaterLabel="NOAA Observed",
                 waterLabel="ADCIRC", tidewaterLabel="ADCIRC Tide Only", plotPredictions=False, plotSurge=False, stofsNote=None,
                 windFigure=False):
        print("Initializing grapher", flush=True)
        self.obsExists = False
        self.gaugeExists = False
        self.tideExists = False
        self.buoyExists = False
        self.assetExists = False
        self.windExists = False
        self.wavesExists = False
        self.rainExists = False
        self.waterExists = False
        self.stillwaterExists = False
        self.tidewaterExists = False
        self.stofsExists = False
        self.etaExists = False
        self.meshExists = False
        self.runupExists = False
        self.velocityExists = False

        self.windStartDate = None
        self.waveStartDate = None
        self.rainStartDate = None
        self.waterStartDate = None
        self.etaStartDate = None
        self.runupStartDate = None
        self.velocityStartDate = None
        
        self.windType = ""
        
        self.backgroundMap = backgroundMap
        self.backgroundAxis = backgroundAxis
        
        self.titlePrefix=titlePrefix
        self.stormBanner=stormBanner
        self.obsWaterLabel=obsWaterLabel
        # Legend names of the WATER and TIDEWATER series (the STOFS-only graphs rename them)
        # and whether the NOAA tide predictions are drawn beside the observed levels
        self.waterLabel=waterLabel
        self.tidewaterLabel=tidewaterLabel
        self.plotPredictions=plotPredictions
        # Surge panel under the station water graphs: each model minus the NOAA predicted tide
        self.plotSurge=plotSurge
        # Added to the water graph caption when STOFS was asked for but could not be downloaded
        self.stofsNote=stofsNote
        # --windFigureExists: one combined wind figure per station (speed, direction, barbs, wind rose)
        self.windFigure=windFigure
        installFigureBanner(stormBanner)
        
        if("OBS" in dataToGraph):
            self.obsExists = True
        if("GAUGE" in dataToGraph):
            self.gaugeExists = True
        if("TIDE" in dataToGraph):
            self.tideExists = True
        if("POST" in dataToGraph or "GFS" in dataToGraph or "FORT" in dataToGraph):
            self.windExists = True
        if("SWH" in dataToGraph or "MWD" in dataToGraph or "MWP" in dataToGraph or "PWP" in dataToGraph or "RAD" in dataToGraph):
            self.wavesExists = True
        if("BUOY" in dataToGraph):
            self.buoyExists = True
        if("RAIN" in dataToGraph):
            self.rainExists = True
        if("WATER" in dataToGraph):
            self.waterExists = True
        if("STILLWATER" in dataToGraph):
            self.stillwaterExists = True
        if("TIDEWATER" in dataToGraph):
            self.tidewaterExists = True
        if("STOFS" in dataToGraph):
            self.stofsExists = True
        if("ETA" in dataToGraph):
            self.etaExists = True
        if("MESH" in dataToGraph):
            self.meshExists = True
        if("ASSET" in dataToGraph):
            self.assetExists = True
        if("RUNUP" in dataToGraph):
            self.runupExists = True
        if("VELOCITY" in dataToGraph):
            self.velocityExists = True
        with open(STATIONS_FILE) as outfile:
            self.obsMetadata = json.load(outfile)
            
                
#         There are 3 possible perturbations. 
#          Graphing wave data on wave mesh, and also trying to graph GFS data
#           Graphing wave data on wave mesh, and also graphing POST data
#          Graphing wave data on wave mesh, and also graphing GFS/POST data and graphing OBS
#          3 sets of lat, long, labels, and times are needed, assuming that each datatype,
#           even if multiple files are contained, are internally consistent with respect to the timedelta of the data,
#         i.e. even if wave data is comprised of 5 files, the same datapointsTimes array can  be used to
#          graph the 5 timeseries, saving some space as well.

#          On second thought, the assumption that each data type will be internally consistent
#           with timedeltas does not hold for observational data, as some stations may have more data
#           than others. the obsDatapointsTimes will be structurally different from the forecsated
#           wind and waves because the observational will have timestamps for each station's wind data
#           while the forecasted data will have one master timestamp array for all the nodes being examined.

#          UPDATE: Added another perturbation by adding rain data
        
        obsLabelsInitialized = False
        self.obsLongitudes = []
        self.obsLatitudes = []
        self.obsLabels = []
        
        self.obsDatapointsTimes = []
        self.obsDatapointsDirections = []
        self.obsDatapointsSpeeds = []
        self.obsDatapointsHeights = []
        
        gaugeLabelsInitialized = False
        self.gaugeLongitudes = []
        self.gaugeLatitudes = []
        self.gaugeLabels = []
        
        self.gaugeDatapointsTimes = []
        self.gaugeDatapointsRains = []
        
        tideLabelsInitialized = False
        self.tideLongitudes = []
        self.tideLatitudes = []
        self.tideLabels = []
        self.tideIds = []
        self.tideSources = []   # "NEST" for a Brown NEST sensor, otherwise a NOAA gauge
        
        self.tideDatapointsTimes = []
        self.tideDatapointsWaters = []
    
        self.tideObsLabels = []   # per station; a station's TIDE entry may carry its own "label"
        self.tideDatapointsPredictionTimes = []
        self.tideDatapointsPredictionWaters = []
        
        self.windLongitudes = []
        self.windLatitudes = []
        self.windLabels = []
        self.windTimes = []
        
        self.maxWind = 20
        self.mapWindPoints = []
        self.mapWindPointsLatitudes = []
        self.mapWindPointsLongitudes = []
        self.mapWindTimes = []
        self.mapWindTriangles = []
        self.mapWindMaskedTriangles = []
        self.mapSpeeds = []
        self.mapDirections = []
        
        self.datapointsDirections = []
        self.datapointsSpeeds = []
        # for the --windFigureExists figure: direction the wind comes FROM (meteorological), u, v, NOAA id
        self.windFromDirections = []
        self.windU = []
        self.windV = []
        self.windIds = []
        
        self.waterLongitudes = []
        self.waterLatitudes = []
        self.waterLabels = []
        self.waterTimes = []
        
        self.maxWater = 5
        self.mapWaterPoints = []
        self.mapWaterTimes = []
        self.mapWaterPointsLatitudes = []
        self.mapWaterPointsLongitudes = []
        self.mapWaterTriangles = []
        self.mapWaterMaskedTriangles = []
        self.mapWaters = []
        self.mapWaterMax = None   # max water per node of the cropped mesh, for the swath maps

        self.datapointsWaters = []
        
        self.stillwaterTimes = []
        self.datapointsStillwaters = []
        # NOAA STOFS-2D-Global (times, waters) per water station; empty where STOFS has no point
        self.stofsDatapoints = []

        self.tidewaterTimes = []
        self.datapointsTidewaters = []

        self.velocityLongitudes = []
        self.velocityLatitudes = []
        self.velocityLabels = []
        self.velocityStationNames = []
        self.velocityTimes = []

        self.maxVelocity = 2
        self.mapVelocityPoints = []
        self.mapVelocityTimes = []
        self.mapVelocityPointsLatitudes = []
        self.mapVelocityPointsLongitudes = []
        self.mapVelocityTriangles = []
        self.mapVelocityMaskedTriangles = []
        self.mapVelocitySpeeds = []
        self.mapVelocityDirections = []

        self.datapointsVelocitySpeeds = []
        self.datapointsVelocityDirections = []

        self.etaLongitudes = []
        self.etaLatitudes = []
        self.etaLabels = []
        self.etaTimes = []
        
        self.maxEta = 5
        self.mapEtaPoints = []
        self.mapEtaTimes = []
        self.mapEtaPointsLatitudes = []
        self.mapEtaPointsLongitudes = []
        self.mapEta = []
        
        self.datapointsEta = []
        
        self.rainLongitudes = []
        self.rainLatitudes = []
        self.rainLabels = []
        self.rainTimes = []
        
        self.maxRain = 15
        self.mapRainPoints = []
        self.mapRainTimes = []
        self.mapRainPointsLatitudes = []
        self.mapRainPointsLongitudes = []
        self.mapRains = []
        
        self.datapointsRains = []
        
        self.waveLongitudes = []
        self.waveLatitudes = []
        self.waveLabels = []
        self.waveTimes = []
        
        self.datapointsSWH = []
        self.datapointsMWD = []
        self.datapointsMWP = []
        self.datapointsPWP = []
        self.datapointsRADMag = []
        self.datapointsRADDir = []
        
        buoyLabelsInitialized = False
        self.buoyLongitudes = []
        self.buoyLatitudes = []
        self.buoyLabels = []
        
        self.buoyDatapointsTimes = []
        self.buoyDatapointsSWH = []
        self.buoyDatapointsMWD = []
        self.buoyDatapointsMWP = []
        self.buoyDatapointsPWP = []
        
        self.maxSWH = 3
        self.mapWavePoints = []
        self.mapWavePointsLatitude = []
        self.mapWavePointsLongitude = []
        self.mapWaveTriangles = []
        self.mapWaveMaskedTriangles = []
        self.mapWaveTimes = []
        self.mapSWH = []
        
        
       
        self.elevationLongitudes = []
        self.elevationLatitudes = []
        self.elevationLabels = []
        
        self.datapointsElevation = []
        
        assetLabelsInitialized = False
        self.assetLongitudes = []
        self.assetLatitudes = []
        self.assetLabels = []
        
        self.assetDatapointsElevation = []
        
        self.maxElevation = 10
        self.mapElevationPoints = []
        self.mapElevationPointsLatitudes = []
        self.mapElevationPointsLongitudes = []
        self.mapElevationTriangles = []
        self.mapElevationMaskedTriangles = []
        self.mapElevation = []
        
        self.maxRunup = 1
        self.runupLongitudes = []
        self.runupLatitudes = []
        self.runupLabels = []
        self.runupSurfDistance = []
        self.runupOffshoreDistance = []
        self.runupAverageSlope = []
        
        self.runupTimes = []
        self.datapointsRunup = []
        self.datapointsRunupHolmanHigh = []
        self.datapointsRunupHolmanMid = []
        self.datapointsRunupHolmanLow = []
        self.datapointsSetupHolmanHigh = []
        self.datapointsSetupHolmanMid = []
        self.datapointsSetupHolmanLow = []
        self.datapointsSwashHolmanHigh = []
        self.datapointsSwashHolmanMid = []
        self.datapointsSwashHolmanLow = []
        self.datapointsSwashHolmanIncident = []
        self.datapointsSwashHolmanInfragravity = []
        self.datapointsSetupStockdon = []
        self.datapointsSetupStockdonLow = []
        self.datapointsSwashStockdonIncident = []
        self.datapointsSwashStockdonInfragravity = []
        self.datapointsSwashStockdonLow = []
        self.datapointsRunupStockdon = []
        self.datapointsRunupStockdonNoSetup = []
        self.datapointsRunupStockdonLow = []
        self.datapointsSetupAdcirc = []
        self.datapointsRunupAdcirc = []
        
        self.datapointsWavelength = []
        self.datapointsIribarren = []
        self.datapointsSteepness = []
        self.datapointsWaterlineLongitudes = []
        self.datapointsWaterlineLatitudes = []
        self.datapointsRunupLongitudes = []
        self.datapointsRunupLatitudes = []
        self.runupAverageSlopes = []
        
        self.datapointsDuneHeights = []
    

#        So loading obs, wind, and waves should be able to cover and set all available data

        windType = ""
        if("OBS" in dataToGraph):
            with open(dataToGraph["OBS"]) as outfile:
                obsDataset = json.load(outfile)
        if("POST" in dataToGraph):  
            self.windType = "POST"
            with open(dataToGraph["POST"]) as outfile:
                windDataset = json.load(outfile)
        if("GFS" in dataToGraph):
            self.windType = "GFS"
            with open(dataToGraph["GFS"]) as outfile:
                windDataset = json.load(outfile)
        if("FORT" in dataToGraph):
            self.windType = "FORT"
            with open(dataToGraph["FORT"]) as outfile:
                windDataset = loadMapArrays(json.load(outfile))   # --maps keeps the mesh wind in .npy files
        if("GAUGE" in dataToGraph):
            with open(dataToGraph["GAUGE"]) as outfile:
                gaugeDataset = json.load(outfile)
        if("TIDE" in dataToGraph):
            with open(dataToGraph["TIDE"]) as outfile:
                tideDataset = json.load(outfile)
        if("BUOY" in dataToGraph):
            with open(dataToGraph["BUOY"]) as outfile:
                buoyDataset = json.load(outfile)
        if("ASSET" in dataToGraph):
            with open(dataToGraph["ASSET"]) as outfile:
                assetDataset = json.load(outfile)
        if("ETA" in dataToGraph):
            with open(dataToGraph["ETA"]) as outfile:
                etaDataset = json.load(outfile)

                  
        if(self.windExists):
            windTimestampsInitialized = False
            for stationKey in windDataset.keys():
                if(stationKey == "map_data"):
                    self.mapWindPoints = windDataset["map_data"]["map_points"]
                    self.mapWindPointsLatitudes = windDataset["map_data"]["map_pointsLatitudes"]
                    self.mapWindPointsLongitudes = windDataset["map_data"]["map_pointsLongitude"]
                    self.mapWindTimes = windDataset["map_data"]["map_times"]
                    if(self.windType == "FORT"):
                        self.mapWindTriangles = windDataset["map_data"]["map_triangles"]
                        self.mapWindMaskedTriangles = windDataset["map_data"]["map_maskedTriangles"]
                        # (time, node) wind components of the cropped ADCIRC mesh; speed for every node at once
                        mapWindsX = np.asarray(windDataset["map_data"]["map_windsX"], dtype=np.float32)
                        mapWindsY = np.asarray(windDataset["map_data"]["map_windsY"], dtype=np.float32)
                        self.mapSpeeds = np.hypot(mapWindsX, mapWindsY)
                        self.mapDirections = np.mod(np.degrees(np.arctan2(-mapWindsY, mapWindsX)), 360)
                        if(self.mapSpeeds.size):
                            self.maxWind = max(self.maxWind, float(np.nanmax(self.mapSpeeds)))
                    elif(self.windType == "GFS"):
                        mapWindsX = windDataset["map_data"]["map_windsX"]
                        mapWindsY = windDataset["map_data"]["map_windsY"]
                        for index in range(len(self.mapWindTimes)):
                            mapSpeed = []
                            mapDirection = []
                            for latitudeIndex in range(len(mapWindsX[index])):
                                lineSpeed = []
                                lineDirection = []
                                for longitudeIndex in range(len(mapWindsX[index][latitudeIndex])):
                                    pointSpeed = self.vectorSpeed(mapWindsX[index][latitudeIndex][longitudeIndex], mapWindsY[index][latitudeIndex][longitudeIndex])
                                    pointDirection = self.vectorDirection(mapWindsX[index][latitudeIndex][longitudeIndex], mapWindsY[index][latitudeIndex][longitudeIndex])
                                    if(pointSpeed > self.maxWind):
                                        self.maxWind = pointSpeed
                                    lineSpeed.append(pointSpeed)
                                    lineDirection.append(pointDirection)
                                mapSpeed.append(lineSpeed)
                                mapDirection.append(lineDirection)
                            self.mapSpeeds.append(mapSpeed)
                            self.mapDirections.append(mapDirection)
                    elif(self.windType == "POST"):
                        self.mapSpeeds = windDataset["map_data"]["map_speeds"]
                        self.mapDirections = windDataset["map_data"]["map_directions"]
                        for index in range(len(self.mapWindTimes)):
                            for latitudeIndex in range(len(self.mapSpeeds[index])):
                                for longitudeIndex in range(len(self.mapSpeeds[index][latitudeIndex])):
                                    pointSpeed = self.mapSpeeds[index][latitudeIndex][longitudeIndex]
                                    if(pointSpeed > self.maxWind):
                                        self.maxWind = pointSpeed
                else:
                    nodeIndex = windDataset[stationKey]["nodeIndex"]
                    if(not self.obsExists or (stationKey in obsDataset.keys())):
                        self.windLabels.append(nodeIndex)
                        self.windLatitudes.append(windDataset[stationKey]["latitude"])
                        self.windLongitudes.append(windDataset[stationKey]["longitude"])
                    
                        if(not obsLabelsInitialized):
                            self.obsLabels.append(self.obsMetadata["NOS"][stationKey]["name"])
                            self.obsLatitudes.append(float(self.obsMetadata["NOS"][stationKey]["latitude"]))
                            self.obsLongitudes.append(float(self.obsMetadata["NOS"][stationKey]["longitude"]))
                    
                        datapointDirections = []
                        datapointSpeeds = []
                        fromDirections = []
                        windsU = []
                        windsV = []
                        for index in range(len(windDataset[stationKey]["times"])):
                            if(self.windStartDate == None):
                                self.windStartDate = datetime.fromtimestamp(int(windDataset[stationKey]["times"][index]), timezone.utc)
                            if(not windTimestampsInitialized):
                                self.windTimes.append(self.unixTimeToDeltaHours(windDataset[stationKey]["times"][index], self.windStartDate))
                            if(self.windType == "GFS" or self.windType == "FORT"):
                                windX = windDataset[stationKey]["windsX"][index]
                                windY = windDataset[stationKey]["windsY"][index]
                                windSpeed = self.vectorSpeed(windX, windY)
                                # u east, v north -> the direction the wind comes from (meteorological)
                                windDirection = (270 - math.degrees(math.atan2(windY, windX))) % 360
                                fromDirection = windDirection
                                windU, windV = windX, windY
                            elif(self.windType == "POST"):
                                windSpeed = windDataset[stationKey]["speeds"][index]
                                windDirection = windDataset[stationKey]["directions"][index]
                                # the RICHAMP wind file stores the direction the wind comes from
                                fromDirection = windDirection % 360
                                windU = -windSpeed * math.sin(math.radians(windDirection))
                                windV = -windSpeed * math.cos(math.radians(windDirection))
                            datapointDirections.append(windDirection)
                            datapointSpeeds.append(windSpeed)
                            fromDirections.append(fromDirection)
                            windsU.append(windU)
                            windsV.append(windV)
                        windTimestampsInitialized = True
                        self.datapointsDirections.append(datapointDirections)
                        self.datapointsSpeeds.append(datapointSpeeds)
                        self.windFromDirections.append(fromDirections)
                        self.windU.append(windsU)
                        self.windV.append(windsV)
                        self.windIds.append(self.obsMetadata["NOS"][stationKey].get("id", stationKey))
                        if(self.obsExists):
                            obsTimes = []
                            obsSpeeds = []
                            obsDirections = []
    #                         Height is not station altitude, it is sea surface height
                            obsHeights = []
                            for index in range(len(obsDataset[stationKey]["times"])):
                                obsTimes.append(self.unixTimeToDeltaHours(obsDataset[stationKey]["times"][index], self.windStartDate))
                                obsSpeed = obsDataset[stationKey]["speeds"][index]
                                obsDirection = obsDataset[stationKey]["directions"][index]
                                obsHeight = obsDataset[stationKey]["heights"][index]
                                obsSpeeds.append(obsSpeed)
                                obsDirections.append(obsDirection)
                                obsHeights.append(obsHeight)
                            self.obsDatapointsTimes.append(obsTimes)
                            self.obsDatapointsSpeeds.append(obsSpeeds)
                            self.obsDatapointsDirections.append(obsDataset[stationKey]["directions"])
                            self.obsDatapointsHeights.append(obsHeights)
            obsLabelsInitialized = True

        if(self.velocityExists):
            with open(dataToGraph["VELOCITY"]) as outfile:
                velocityDataset = json.load(outfile)

            velocityTimestampsInitialized = False
            for stationKey in velocityDataset.keys():
                if(stationKey == "map_data"):
                    self.mapVelocityPoints = velocityDataset["map_data"]["map_points"]
                    self.mapVelocityPointsLatitudes = velocityDataset["map_data"]["map_pointsLatitudes"]
                    self.mapVelocityPointsLongitudes = velocityDataset["map_data"]["map_pointsLongitude"]
                    self.mapVelocityTimes = velocityDataset["map_data"]["map_times"]
                    self.mapVelocityTriangles = velocityDataset["map_data"]["map_triangles"]
                    self.mapVelocityMaskedTriangles = velocityDataset["map_data"]["map_maskedTriangles"]
                    mapVelocitiesX = velocityDataset["map_data"]["map_velocitiesX"]
                    mapVelocitiesY = velocityDataset["map_data"]["map_velocitiesY"]
                    for index in range(len(self.mapVelocityTimes)):
                        lineSpeed = []
                        lineDirection = []
                        for nodeIndex in range(len(mapVelocitiesX[index])):
                            velocityX = mapVelocitiesX[index][nodeIndex]
                            velocityY = mapVelocitiesY[index][nodeIndex]
                            # ADCIRC writes -99999.0 for dry/wetting-drying nodes.
                            # Squaring that into a speed would produce a bogus
                            # ~141000 m/s magnitude, so keep it as the sentinel
                            # instead -- the map-rendering code already masks
                            # out triangles whose speed equals -99999.0.
                            if(velocityX == -99999.0 or velocityY == -99999.0):
                                pointSpeed = -99999.0
                                pointDirection = -99999.0
                            else:
                                pointSpeed = self.vectorSpeed(velocityX, velocityY)
                                pointDirection = self.vectorDirection(velocityX, velocityY)
                                if(pointSpeed > self.maxVelocity):
                                    self.maxVelocity = pointSpeed
                            lineSpeed.append(pointSpeed)
                            lineDirection.append(pointDirection)
                        self.mapVelocitySpeeds.append(lineSpeed)
                        self.mapVelocityDirections.append(lineDirection)
                else:
                    nodeIndex = velocityDataset[stationKey]["nodeIndex"]
                    self.velocityLabels.append(nodeIndex)
                    self.velocityLatitudes.append(velocityDataset[stationKey]["latitude"])
                    self.velocityLongitudes.append(velocityDataset[stationKey]["longitude"])
                    self.velocityStationNames.append(self.obsMetadata["NOS"][stationKey]["name"])

                    datapointSpeeds = []
                    datapointDirections = []
                    for index in range(len(velocityDataset[stationKey]["times"])):
                        if(self.velocityStartDate == None):
                            self.velocityStartDate = datetime.fromtimestamp(int(velocityDataset[stationKey]["times"][index]), timezone.utc)
                        if(not velocityTimestampsInitialized):
                            self.velocityTimes.append(self.unixTimeToDeltaHours(velocityDataset[stationKey]["times"][index], self.velocityStartDate))
                        velocityX = velocityDataset[stationKey]["velocitiesX"][index]
                        velocityY = velocityDataset[stationKey]["velocitiesY"][index]
                        datapointSpeeds.append(self.vectorSpeed(velocityX, velocityY))
                        datapointDirections.append(self.vectorDirection(velocityX, velocityY))
                    velocityTimestampsInitialized = True
                    self.datapointsVelocitySpeeds.append(datapointSpeeds)
                    self.datapointsVelocityDirections.append(datapointDirections)

        if(self.rainExists):
            with open(dataToGraph["RAIN"]) as outfile:
                rainDataset = json.load(outfile)
                
            rainTimestampsInitialized = False
            for stationKey in rainDataset.keys():
                if(stationKey == "map_data"):
                    self.mapRainTimes = rainDataset["map_data"]["map_times"]
                    self.mapRainPoints = rainDataset["map_data"]["map_points"]
                    self.mapRainPointsLatitudes = rainDataset["map_data"]["map_pointsLatitudes"]
                    self.mapRainPointsLongitudes = rainDataset["map_data"]["map_pointsLongitude"]
                    self.mapRains = rainDataset["map_data"]["map_rain"]
                    for index in range(len(self.mapRainTimes)):
                        for latitudeIndex in range(len(self.mapRains[index])):
                            for longitudeIndex in range(len(self.mapRains[index][latitudeIndex])):
                                pointRain = self.mapRains[index][latitudeIndex][longitudeIndex]
                                if(pointRain > self.maxRain):
                                    self.maxRain = pointRain
                else:
                    nodeIndex = rainDataset[stationKey]["nodeIndex"]
                    if(not self.gaugeExists or (stationKey in gaugeDataset.keys())):
                        self.rainLabels.append(nodeIndex)
                        self.rainLatitudes.append(rainDataset[stationKey]["latitude"])
                        self.rainLongitudes.append(rainDataset[stationKey]["longitude"])
                    
                        if(not gaugeLabelsInitialized):
                            self.gaugeLabels.append(self.obsMetadata["USGS"][stationKey]["name"])
                            self.gaugeLatitudes.append(float(self.obsMetadata["USGS"][stationKey]["latitude"]))
                            self.gaugeLongitudes.append(float(self.obsMetadata["USGS"][stationKey]["longitude"]))
    
                        datapointRains = []
                        for index in range(len(rainDataset[stationKey]["times"])):
                            if(self.rainStartDate == None):
                                self.rainStartDate = datetime.fromtimestamp(int(rainDataset[stationKey]["times"][index]), timezone.utc)
                            if(not rainTimestampsInitialized):
                                self.rainTimes.append(self.unixTimeToDeltaHours(rainDataset[stationKey]["times"][index], self.rainStartDate))
                            datapointRains.append(rainDataset[stationKey]["rain"][index])
                        rainTimestampsInitialized = True
                        self.datapointsRains.append(datapointRains)
                        
                        if(self.gaugeExists):
                            gaugeTimes = []
                            gaugeRains = []
        #                         Height is not station altitude, it is sea surface height
                            for index in range(len(gaugeDataset[stationKey]["times"])):
                                gaugeTimes.append(self.unixTimeToDeltaHours(gaugeDataset[stationKey]["times"][index], self.rainStartDate))
                                gaugeRain = gaugeDataset[stationKey]["rain"][index]
                                gaugeRains.append(gaugeRain)
                            self.gaugeDatapointsTimes.append(gaugeTimes)
                            self.gaugeDatapointsRains.append(gaugeRains)
            gaugeLabelsInitialized = True
            
            
  
        if(self.meshExists):
            with open(dataToGraph["MESH"]) as outfile:
                meshDataset = json.load(outfile)
                
            for stationKey in meshDataset.keys():
                if(stationKey == "map_data"):
                    self.mapElevationTriangles = meshDataset["map_data"]["map_triangles"]
                    self.mapElevationMaskedTriangles = meshDataset["map_data"]["map_maskedTriangles"]
                    self.mapElevationPoints = meshDataset["map_data"]["map_points"]
                    self.mapElevationPointsLatitudes = meshDataset["map_data"]["map_pointsLatitudes"]
                    self.mapElevationPointsLongitudes = meshDataset["map_data"]["map_pointsLongitude"]
                    self.mapElevation = meshDataset["map_data"]["map_elevation"]
                    for nodeIndex in range(len(self.mapElevation)):
                        pointElevation = self.mapElevation[nodeIndex]
                        if(pointElevation > self.maxElevation):
                            self.maxElevation = pointElevation
                else:
                    nodeIndex = meshDataset[stationKey]["nodeIndex"]
                    if(not self.meshExists or (stationKey in meshDataset.keys())):
                        self.elevationLabels.append(nodeIndex)
                        self.elevationLatitudes.append(meshDataset[stationKey]["latitude"])
                        self.elevationLongitudes.append(meshDataset[stationKey]["longitude"])
                
                        if(not assetLabelsInitialized):
                            self.assetLabels.append(self.obsMetadata["ASSET"][stationKey]["name"])
                            self.assetLatitudes.append(float(self.obsMetadata["ASSET"][stationKey]["latitude"]))
                            self.assetLongitudes.append(float(self.obsMetadata["ASSET"][stationKey]["longitude"]))

                        elevation = meshDataset[stationKey]["elevation"]
                        self.datapointsElevation.append(elevation)
                    
                        if(self.assetExists):
                            assetElevation = assetDataset[stationKey]["elevation"]
                            self.assetDatapointsElevation.append(assetElevation)
            assetLabelsInitialized = True
            
        if(self.waterExists):
            with open(dataToGraph["WATER"]) as outfile:
                waterDataset = loadMapArrays(json.load(outfile))
                
            if(self.stillwaterExists):
                with open(dataToGraph["STILLWATER"]) as outfile:
                    stillwaterDataset = json.load(outfile)

            if(self.stofsExists):
                with open(dataToGraph["STOFS"]) as outfile:
                    stofsDataset = json.load(outfile)
                    
            if(self.tidewaterExists):
                with open(dataToGraph["TIDEWATER"]) as outfile:
                    tidewaterDataset = json.load(outfile)
                
            waterTimestampsInitialized = False
            stillwaterTimestampsInitialized = False
            tidewaterTimestampsInitialized = False
            for stationKey in waterDataset.keys():
                if(stationKey == "map_data"):
                    self.mapWaterTriangles = waterDataset["map_data"]["map_triangles"]
                    self.mapWaterMaskedTriangles = waterDataset["map_data"]["map_maskedTriangles"]
                    self.mapWaterTimes = waterDataset["map_data"]["map_times"]
                    self.mapWaterPoints = waterDataset["map_data"]["map_points"]
                    self.mapWaterPointsLatitudes = waterDataset["map_data"]["map_pointsLatitudes"]
                    self.mapWaterPointsLongitudes = waterDataset["map_data"]["map_pointsLongitude"]
                    self.mapWaters = np.asarray(waterDataset["map_data"].get("map_water", []))
                    if(self.mapWaters.size):
                        self.maxWater = max(self.maxWater, float(self.mapWaters.max()))
                        self.mapWaterMax = np.max(self.mapWaters, axis=0)   # --maps: every timestep is there
                    elif("map_water_max" in waterDataset["map_data"]):
                        self.mapWaterMax = np.asarray(waterDataset["map_data"]["map_water_max"])
                else:
                    nodeIndex = waterDataset[stationKey]["nodeIndex"]
                    if(not self.tideExists or (stationKey in tideDataset.keys())):
                        self.waterLabels.append(nodeIndex)
                        self.waterLatitudes.append(waterDataset[stationKey]["latitude"])
                        self.waterLongitudes.append(waterDataset[stationKey]["longitude"])
                    
                        if(not tideLabelsInitialized):
                            self.tideLabels.append(self.obsMetadata["NOS"][stationKey]["name"])
                            self.tideIds.append(self.obsMetadata["NOS"][stationKey].get("id", ""))
                            self.tideSources.append(self.obsMetadata["NOS"][stationKey].get("source", ""))
                            self.tideLatitudes.append(float(self.obsMetadata["NOS"][stationKey]["latitude"]))
                            self.tideLongitudes.append(float(self.obsMetadata["NOS"][stationKey]["longitude"]))

                        datapointWaters = []
                        for index in range(len(waterDataset[stationKey]["times"])):
                            if(self.waterStartDate == None):
                                self.waterStartDate = datetime.fromtimestamp(int(waterDataset[stationKey]["times"][index]), timezone.utc)
                            if(not waterTimestampsInitialized):
                                self.waterTimes.append(self.unixTimeToDeltaHours(waterDataset[stationKey]["times"][index], self.waterStartDate))
                            datapointWaters.append(waterDataset[stationKey]["water"][index])
                        waterTimestampsInitialized = True
                        if(self.CONVERT_TO_WATER_DEPTH and stationKey in meshDataset.keys()):
                            stationElevation = meshDataset[stationKey]["elevation"]
                            datapointWaters = np.array(datapointWaters) + (stationElevation * -1)
                        self.datapointsWaters.append(datapointWaters)
                        if(self.stofsExists):
                            stofsStation = stofsDataset.get(stationKey, {"times": [], "water": []})
                            self.stofsDatapoints.append(([self.unixTimeToDeltaHours(time, self.waterStartDate) for time in stofsStation["times"]],
                                                         stofsStation["water"]))
                        if(self.stillwaterExists):
                            datapointStillwaters = []
                            for index in range(len(stillwaterDataset[stationKey]["times"])):
                                if(not stillwaterTimestampsInitialized):
                                    self.stillwaterTimes.append(self.unixTimeToDeltaHours(stillwaterDataset[stationKey]["times"][index], self.waterStartDate))
                                datapointStillwaters.append(stillwaterDataset[stationKey]["water"][index])
                            stillwaterTimestampsInitialized = True
                            self.datapointsStillwaters.append(datapointStillwaters)
                        if(self.tidewaterExists):
                            datapointTidewaters = []
                            for index in range(len(tidewaterDataset[stationKey]["times"])):
                                if(not tidewaterTimestampsInitialized):
                                    self.tidewaterTimes.append(self.unixTimeToDeltaHours(tidewaterDataset[stationKey]["times"][index], self.waterStartDate))
                                datapointTidewaters.append(tidewaterDataset[stationKey]["water"][index])
                            tidewaterTimestampsInitialized = True
                            if(self.CONVERT_TO_WATER_DEPTH and stationKey in meshDataset.keys()):
                                stationElevation = meshDataset[stationKey]["elevation"]
                                datapointTidewaters = np.array(datapointTidewaters) + (stationElevation * -1)
                            self.datapointsTidewaters.append(datapointTidewaters)
                        if(self.tideExists):
                            tideTimes = []
                            tideWaters = []
                #                         Height is not station altitude, it is sea surface height
                            for index in range(len(tideDataset[stationKey]["times"])):
                                tideTimes.append(self.unixTimeToDeltaHours(tideDataset[stationKey]["times"][index], self.waterStartDate))
                                tideWater = tideDataset[stationKey]["water"][index]
                                tideWaters.append(tideWater)
                            self.tideDatapointsTimes.append(tideTimes)
                            self.tideDatapointsWaters.append(tideWaters)
                            self.tideObsLabels.append(tideDataset[stationKey].get("label", self.obsWaterLabel))
                            tidePredictionTimes = []
                            tidePredictionWaters = []
                #                         Height is not station altitude, it is sea surface height
                            for index in range(len(tideDataset[stationKey]["prediction_times"])):
                                tidePredictionTimes.append(self.unixTimeToDeltaHours(tideDataset[stationKey]["prediction_times"][index], self.waterStartDate))
                                tidePredictionWater = tideDataset[stationKey]["prediction_water"][index]
                                tidePredictionWaters.append(tidePredictionWater)
                            self.tideDatapointsPredictionTimes.append(tidePredictionTimes)
                            self.tideDatapointsPredictionWaters.append(tidePredictionWaters)
            tideLabelsInitialized = True
                      
                      
        
        if(self.etaExists):
            with open(dataToGraph["ETA"]) as outfile:
                etaDataset = json.load(outfile)
                
            etaTimestampsInitialized = False
            for stationKey in etaDataset.keys():
                if(stationKey == "map_data"):
                    self.mapEtaTimes = etaDataset["map_data"]["map_times"]
                    self.mapEtaPoints = etaDataset["map_data"]["map_points"]
                    self.mapEtaPointsLatitudes = etaDataset["map_data"]["map_pointsLatitudes"]
                    self.mapEtaPointsLongitudes = etaDataset["map_data"]["map_pointsLongitude"]
                    self.mapEta = etaDataset["map_data"]["map_eta"]
                    for index in range(len(self.mapEtaTimes)):
                        for latitudeIndex in range(len(self.mapEta[index])):
                            for longitudeIndex in range(len(self.mapEta[index][latitudeIndex])):
                                pointEta = self.mapEta[index][latitudeIndex][longitudeIndex]
                                if(pointEta > self.maxEta):
                                    self.maxEta = pointEta
                else:
                    nodeIndex = etaDataset[stationKey]["nodeIndex"]
                    if(not self.etaExists or (stationKey in etaDataset.keys())):
                        self.etaLabels.append(nodeIndex)
                        self.etaLatitudes.append(etaDataset[stationKey]["latitude"])
                        self.etaLongitudes.append(etaDataset[stationKey]["longitude"])
                    
                        if(not tideLabelsInitialized):
                            self.tideLabels.append(self.obsMetadata["NOS"][stationKey]["name"])
                            self.tideIds.append(self.obsMetadata["NOS"][stationKey].get("id", ""))
                            self.tideSources.append(self.obsMetadata["NOS"][stationKey].get("source", ""))
                            self.tideLatitudes.append(float(self.obsMetadata["NOS"][stationKey]["latitude"]))
                            self.tideLongitudes.append(float(self.obsMetadata["NOS"][stationKey]["longitude"]))
    
                        datapointEta = []
                        for index in range(len(etaDataset[stationKey]["times"])):
                            if(self.etaStartDate == None):
                                self.etaStartDate = datetime.fromtimestamp(int(etaDataset[stationKey]["times"][index]), timezone.utc)
                            if(not etaTimestampsInitialized):
                                self.etaTimes.append(self.unixTimeToDeltaHours(etaDataset[stationKey]["times"][index], self.etaStartDate))
                            datapointEta.append(etaDataset[stationKey]["eta"][index])
                        etaTimestampsInitialized = True
                        self.datapointsEta.append(datapointEta)
                        if(self.tideExists):
                            tideTimes = []
                            tideWaters = []
                #                         Height is not station altitude, it is sea surface height
                            for index in range(len(tideDataset[stationKey]["times"])):
                                tideTimes.append(self.unixTimeToDeltaHours(tideDataset[stationKey]["times"][index], self.waterStartDate))
                                tideWater = tideDataset[stationKey]["water"][index]
                                tideWaters.append(tideWater)
                            self.tideDatapointsTimes.append(tideTimes)
                            self.tideDatapointsWaters.append(tideWaters)
                            self.tideObsLabels.append(tideDataset[stationKey].get("label", self.obsWaterLabel))
                            tidePredictionTimes = []
                            tidePredictionWaters = []
                #                         Height is not station altitude, it is sea surface height
                            for index in range(len(tideDataset[stationKey]["prediction_times"])):
                                tidePredictionTimes.append(self.unixTimeToDeltaHours(tideDataset[stationKey]["prediction_times"][index], self.waterStartDate))
                                tidePredictionWater = tideDataset[stationKey]["prediction_water"][index]
                                tidePredictionWaters.append(tidePredictionWater)
                            self.tideDatapointsPredictionTimes.append(tidePredictionTimes)
                            self.tideDatapointsPredictionWaters.append(tidePredictionWaters)
            tideLabelsInitialized = True                      
  
        if(self.wavesExists):
            swhExists = False
            mwdExists = False
            mwpExists = False
            pwpExists = False
            radExists = False
            iteratorDataset = None
            if("SWH" in dataToGraph):
                swhExists = True
                with open(dataToGraph["SWH"]) as outfile:
                    swhDataset = json.load(outfile)
                    if(iteratorDataset == None):
                        iteratorDataset = swhDataset
            if("MWD" in dataToGraph):
                mwdExists = True
                with open(dataToGraph["MWD"]) as outfile:
                    mwdDataset = json.load(outfile)
                    if(iteratorDataset == None):
                        iteratorDataset = mwdDataset
            if("MWP" in dataToGraph):
                mwpExists = True
                with open(dataToGraph["MWP"]) as outfile:
                    mwpDataset = json.load(outfile)
                    if(iteratorDataset == None):
                        iteratorDataset = mwpDataset
            if("PWP" in dataToGraph):
                pwpExists = True
                with open(dataToGraph["PWP"]) as outfile:
                    pwpDataset = json.load(outfile)
                    if(iteratorDataset == None):
                        iteratorDataset = pwpDataset
            if("RAD" in dataToGraph):
                radExists = True
                with open(dataToGraph["RAD"]) as outfile:
                    radDataset = json.load(outfile)
                    if(iteratorDataset == None):
                        iteratorDataset = radDataset
            
            waveTimestampsInitialized = False
            for stationKey in iteratorDataset.keys():
                if(stationKey == "map_data"):
                    self.mapWaveTriangles = swhDataset["map_data"]["map_triangles"]
                    self.mapWaveMaskedTriangles = swhDataset["map_data"]["map_maskedTriangles"]
                    self.mapWaveTimes = swhDataset["map_data"]["map_times"]
                    self.mapWavePoints = swhDataset["map_data"]["map_points"]
                    self.mapWavePointsLatitudes = swhDataset["map_data"]["map_pointsLatitudes"]
                    self.mapWavePointsLongitudes = swhDataset["map_data"]["map_pointsLongitude"]
                    self.mapSWH = swhDataset["map_data"]["map_swh"]
                    for index in range(len(self.mapWaveTimes)):
                        for nodeIndex in range(len(self.mapSWH[index])):
                            pointSWH = self.mapSWH[index][nodeIndex]
                            if(pointSWH > self.maxSWH):
                                self.maxSWH = pointSWH
                else:
                    nodeIndex = iteratorDataset[stationKey]["nodeIndex"]
                    if(not self.buoyExists or (stationKey in buoyDataset.keys())):
                        self.waveLabels.append(nodeIndex)
                        self.waveLatitudes.append(iteratorDataset[stationKey]["latitude"])
                        self.waveLongitudes.append(iteratorDataset[stationKey]["longitude"])
                        if(not buoyLabelsInitialized):
                            self.buoyLabels.append(self.obsMetadata["NDBC"][stationKey]["name"])
                            self.buoyLatitudes.append(float(self.obsMetadata["NDBC"][stationKey]["latitude"]))
                            self.buoyLongitudes.append(float(self.obsMetadata["NDBC"][stationKey]["longitude"]))

                        datapointSWH = []
                        datapointMWD = []
                        datapointMWP = []
                        datapointPWP = []
                        datapointRADMag = []
                        datapointRADDir = []
                        for index in range(len(iteratorDataset[stationKey]["times"])):
                            if(self.waveStartDate == None):
                                self.waveStartDate = datetime.fromtimestamp(int(iteratorDataset[stationKey]["times"][index]), timezone.utc)
                            if(not waveTimestampsInitialized):
                                self.waveTimes.append(self.unixTimeToDeltaHours(iteratorDataset[stationKey]["times"][index], self.waveStartDate))
                            if(swhExists):
                                datapointSWH.append(swhDataset[stationKey]["swh"][index])
                            if(mwdExists):
                                datapointMWD.append(mwdDataset[stationKey]["mwd"][index])
                            if(mwpExists):
                                datapointMWP.append(mwpDataset[stationKey]["mwp"][index])
                            if(pwpExists):
                                datapointPWP.append(pwpDataset[stationKey]["pwp"][index])
                            if(radExists):
                                radX = radDataset[stationKey]["radstressX"][index]
                                radY = radDataset[stationKey]["radstressY"][index]
                                radMag = self.vectorSpeed(radX, radY)
                                radDir = self.vectorDirection(radX, radY)
                                datapointRADMag.append(radMag)
                                datapointRADDir.append(radDir)
                        waveTimestampsInitialized = True
                        self.datapointsSWH.append(datapointSWH)
                        self.datapointsMWD.append(datapointMWD)
                        self.datapointsMWP.append(datapointMWP)
                        self.datapointsPWP.append(datapointPWP)
                        self.datapointsRADMag.append(datapointRADMag)
                        self.datapointsRADDir.append(datapointRADDir) 
                        if(self.buoyExists):
                            buoyTimes = []
                            buoySWH = []
                            buoyMWD = []
                            buoyMWP = []
                            buoyPWP = []
                #                         Height is not station altitude, it is sea surface height
                            for index in range(len(buoyDataset[stationKey]["times"])):
                                buoyTimes.append(self.unixTimeToDeltaHours(buoyDataset[stationKey]["times"][index], self.waveStartDate))
                                buoySWH.append(buoyDataset[stationKey]["swh"][index])
                                buoyMWD.append(buoyDataset[stationKey]["mwd"][index])
                                buoyMWP.append(buoyDataset[stationKey]["mwp"][index])
                                buoyPWP.append(buoyDataset[stationKey]["pwp"][index])
                            self.buoyDatapointsTimes.append(buoyTimes)
                            self.buoyDatapointsSWH.append(buoySWH)
                            self.buoyDatapointsMWD.append(buoyMWD)
                            self.buoyDatapointsMWP.append(buoyMWP)
                            self.buoyDatapointsPWP.append(buoyPWP)
   
            buoyLabelsInitialized = True     
            
        if(self.runupExists):
            with open(dataToGraph["RUNUP"]) as outfile:
                runupDataset = json.load(outfile)
                
            runupTimestampsInitialized = False
            for stationKey in runupDataset.keys():
                nodeIndex = runupDataset[stationKey]["nodeIndex"]
                self.runupLabels.append(nodeIndex)
                self.runupLatitudes.append(runupDataset[stationKey]["latitude"])
                self.runupLongitudes.append(runupDataset[stationKey]["longitude"])
                self.runupSurfDistance.append(str(round(runupDataset[stationKey]["surfDistance"], 2)))
                self.runupOffshoreDistance.append(str(round(runupDataset[stationKey]["offshoreDistance"], 2)))
                self.runupAverageSlope.append(str(round(runupDataset[stationKey]["averageSlope"], 5)))
                datapointRunup = []
                datapointWavelength = []
                datapointIribarren = []
                datapointSteepness = []
                tangentLatitudes = []
                tangentLongitudes = []
                runupLatitudes = []
                runupLongitudes = []
                datapointAverageSlopes = []
                datapointHolmanHigh = []
                datapointHolmanMid = []
                datapointHolmanLow = []
                datapointHolmanHighSetup = []
                datapointHolmanMidSetup = []
                datapointHolmanLowSetup = []
                datapointHolmanHighSwash = []
                datapointHolmanMidSwash = []
                datapointHolmanLowSwash = []
                datapointHolmanSwashIncident = []
                datapointHolmanSwashInfragravity = []
                datapointStockdonSetup = []
                datapointStockdonSetupLow = []
                datapointStockdonSwashIncident = []
                datapointStockdonSwashInfragravity = []
                datapointStockdonSwashLow = []
                datapointStockdonRunup = []
                datapointStockdonRunupNoSetup = []
                datapointStockdonRunupLow = []
                datapointAdcircSetup = []
                datapointAdcircRunup = []
                datapointDuneHeights = []
                
                for index in range(len(runupDataset[stationKey]["times"])):
                    if(self.runupStartDate == None):
                        self.runupStartDate = datetime.fromtimestamp(int(runupDataset[stationKey]["times"][index]), timezone.utc)
                    if(not runupTimestampsInitialized):
                        self.runupTimes.append(self.unixTimeToDeltaHours(runupDataset[stationKey]["times"][index], self.runupStartDate))
                    datapointRunup.append(runupDataset[stationKey]["runup"][index])
                    datapointWavelength.append(runupDataset[stationKey]["wavelength"][index])
                    datapointIribarren.append(runupDataset[stationKey]["iribarren"][index])
                    datapointSteepness.append(runupDataset[stationKey]["steepness"][index])
                    waterlineKey = runupDataset[stationKey]["waterlineKeys"][index]
                    if("d" in stationKey):
                        generalStationKey = stationKey[0:stationKey.index("d")]
                    elif(len(stationKey) == 3):
                        generalStationKey = stationKey[0:-1]
                    else:
                        generalStationKey = stationKey
                    waterlineLatitude = float(self.obsMetadata["NORMAL"][generalStationKey][waterlineKey]["latitude"])
                    waterlineLongitude = float(self.obsMetadata["NORMAL"][generalStationKey][waterlineKey]["longitude"])
                    waterlineTangentLatitude = float(self.obsMetadata["TANGENT"][generalStationKey][waterlineKey]["latitude"])
                    waterlineTangentLongitude = float(self.obsMetadata["TANGENT"][generalStationKey][waterlineKey]["longitude"])
                    tangentLatitude = [waterlineLatitude, waterlineTangentLatitude]
                    tangentLongitude = [waterlineLongitude, waterlineTangentLongitude]
                    tangentLatitudes.append(tangentLatitude)
                    tangentLongitudes.append(tangentLongitude)
                    runupLatitudes.append([runupDataset[stationKey]["runupWaterlineLatitudes"][index], runupDataset[stationKey]["runupTangentLatitudes"][index]])
                    runupLongitudes.append([runupDataset[stationKey]["runupWaterlineLongitudes"][index], runupDataset[stationKey]["runupTangentLongitudes"][index]])
                    datapointAverageSlopes.append(runupDataset[stationKey]["averageSlopes"][index])
                    datapointHolmanHigh.append(runupDataset[stationKey]["runupHolmanHigh"][index])
                    datapointHolmanMid.append(runupDataset[stationKey]["runupHolmanMid"][index])
                    datapointHolmanLow.append(runupDataset[stationKey]["runupHolmanLow"][index])
                    datapointHolmanHighSetup.append(runupDataset[stationKey]["setupHolmanHigh"][index])
                    datapointHolmanMidSetup.append(runupDataset[stationKey]["setupHolmanMid"][index])
                    datapointHolmanLowSetup.append(runupDataset[stationKey]["setupHolmanLow"][index])
                    datapointHolmanHighSwash.append(runupDataset[stationKey]["swashHolmanHigh"][index])
                    datapointHolmanMidSwash.append(runupDataset[stationKey]["swashHolmanMid"][index])
                    datapointHolmanLowSwash.append(runupDataset[stationKey]["swashHolmanLow"][index])
                    datapointHolmanSwashIncident.append(runupDataset[stationKey]["swashHolmanIncident"][index])
                    datapointHolmanSwashInfragravity.append(runupDataset[stationKey]["swashHolmanInfragravity"][index])
                    datapointStockdonSetup.append(runupDataset[stationKey]["setupStockdon"][index])
                    datapointStockdonSetupLow.append(runupDataset[stationKey]["setupStockdonLow"][index])
                    datapointStockdonSwashIncident.append(runupDataset[stationKey]["swashStockdonIncident"][index])
                    datapointStockdonSwashInfragravity.append(runupDataset[stationKey]["swashStockdonInfragravity"][index])
                    datapointStockdonSwashLow.append(runupDataset[stationKey]["swashStockdonLow"][index])
                    datapointStockdonRunup.append(runupDataset[stationKey]["runupStockdon"][index])
                    datapointStockdonRunupNoSetup.append(runupDataset[stationKey]["runupStockdonNoSetup"][index])
                    datapointStockdonRunupLow.append(runupDataset[stationKey]["runupStockdonLow"][index])
                    datapointAdcircSetup.append(runupDataset[stationKey]["setupAdcirc"][index])
                    datapointAdcircRunup.append(runupDataset[stationKey]["runupAdcirc"][index])
                    datapointDuneHeights.append(runupDataset[stationKey]["duneHeights"][index])
                    
                runupTimestampsInitialized = True
                self.datapointsRunup.append(datapointRunup)    
                self.datapointsWavelength.append(datapointWavelength)
                self.datapointsIribarren.append(datapointIribarren)
                self.datapointsSteepness.append(datapointSteepness)   
                self.datapointsWaterlineLatitudes.append(tangentLatitudes)
                self.datapointsWaterlineLongitudes.append(tangentLongitudes)   
                self.datapointsRunupLatitudes.append(runupLatitudes)
                self.datapointsRunupLongitudes.append(runupLongitudes)
                self.runupAverageSlopes.append(datapointAverageSlopes)
                self.datapointsRunupHolmanHigh.append(datapointHolmanHigh)
                self.datapointsRunupHolmanMid.append(datapointHolmanMid)
                self.datapointsRunupHolmanLow.append(datapointHolmanLow)
                self.datapointsSetupHolmanHigh.append(datapointHolmanHighSetup)
                self.datapointsSetupHolmanMid.append(datapointHolmanMidSetup)
                self.datapointsSetupHolmanLow.append(datapointHolmanLowSetup)
                self.datapointsSwashHolmanHigh.append(datapointHolmanHighSwash)
                self.datapointsSwashHolmanMid.append(datapointHolmanMidSwash)
                self.datapointsSwashHolmanLow.append(datapointHolmanLowSwash)
                self.datapointsSwashHolmanIncident.append(datapointHolmanSwashIncident)
                self.datapointsSwashHolmanInfragravity.append(datapointHolmanSwashInfragravity)
                self.datapointsSetupStockdon.append(datapointStockdonSetup)
                self.datapointsSetupStockdonLow.append(datapointStockdonSetupLow)
                self.datapointsSwashStockdonIncident.append(datapointStockdonSwashIncident)
                self.datapointsSwashStockdonInfragravity.append(datapointStockdonSwashInfragravity)
                self.datapointsSwashStockdonLow.append(datapointStockdonSwashLow)
                self.datapointsRunupStockdon.append(datapointStockdonRunup)
                self.datapointsRunupStockdonNoSetup.append(datapointStockdonRunupNoSetup)
                self.datapointsRunupStockdonLow.append(datapointStockdonRunupLow)
                self.datapointsSetupAdcirc.append(datapointAdcircSetup)
                self.datapointsRunupAdcirc.append(datapointAdcircRunup)
                self.datapointsDuneHeights.append(datapointDuneHeights)
                

    def generateGraphs(self):
        graph_directory = "graphs/"
        
        numberOfWindDatapoints = 0
        numberOfRainDatapoints = 0
        numberOfWaterDatapoints = 0
        numberOfEtaDatapoints = 0
        numberOfWaveDatapoints = 0
        numberOfElevationDatapoints = 0
        numberOfRunupDatapoints = 0
        numberOfVelocityDatapoints = 0
#         TODO: Currently, when graphing multiple products with obs on, OBS_STATIONS must contain the same number of station
#           entries for each type of product
        if(self.windExists):
            numberOfWindDatapoints = len(self.windLabels)
        if(self.wavesExists):
            numberOfWaveDatapoints = len(self.waveLabels)
        if(self.rainExists):
            numberOfRainDatapoints = len(self.rainLabels)
        if(self.waterExists):
            numberOfWaterDatapoints = len(self.waterLabels)
        if(self.meshExists):
            numberOfElevationDatapoints = len(self.elevationLabels)
        if(self.etaExists):
            numberOfEtaDatapoints = len(self.etaLabels)
        if(self.buoyExists):
            numberOfWaveDatapoints = len(self.buoyDatapointsTimes)
        if(self.tideExists):
            numberOfWaterDatapoints = len(self.tideDatapointsTimes)
        if(self.gaugeExists):
            numberOfRainDatapoints = len(self.gaugeDatapointsTimes)
        if(self.assetExists):
            numberOfElevationDatapoints = len(self.assetDatapointsElevation)
        if(self.obsExists):
            numberOfWindDatapoints = len(self.obsDatapointsTimes)
        if(self.runupExists):
            numberOfRunupDatapoints = len(self.runupLabels)
        if(self.velocityExists):
            numberOfVelocityDatapoints = len(self.velocityLabels)
        print("numberOfDatapoints Wind, Rain, Water, Wave, Eta, Elevation, Runup, Velocity", numberOfWindDatapoints, numberOfRainDatapoints, numberOfWaterDatapoints, numberOfWaveDatapoints, numberOfEtaDatapoints, numberOfElevationDatapoints, numberOfRunupDatapoints, numberOfVelocityDatapoints, flush=True)
        print("maxWind", self.maxWind, "maxRain", self.maxRain, "maxWave", self.maxSWH, "maxWater", self.maxWater, "maxEta", self.maxEta, "maxElevation", self.maxElevation, "maxRunup", self.maxRunup, "maxVelocity", self.maxVelocity, flush=True)
        self.drawStationMap(graph_directory)
        
        img = self.backgroundImage()
        plotAxis = [self.backgroundAxis[0], self.backgroundAxis[1], self.backgroundAxis[3], self.backgroundAxis[2]]
        # True ground scale for every map: a degree of longitude is cos(latitude) of a degree of latitude
        aspectRatio = groundAspect(self.backgroundAxis[3], self.backgroundAxis[2])
        # Figure shaped like the map (9 in tall, plus room for the colour bar) so a tall
        # true-scale map does not sit small in a wide default canvas
        mapFigureSize = (9 * (plotAxis[1] - plotAxis[0]) / ((plotAxis[3] - plotAxis[2]) * aspectRatio) + 1.6, 9)
#         img = mpimg.imread('subsetFlipped.png')
#         img = mpimg.imread('NorthAtlanticBasin3.png')
        if(len(self.mapWindTimes) > 0):
            vmin = 0
#             vmax = math.ceil(self.maxWind)
            vmax = 50
            levels = 100
            levelBoundaries = np.linspace(vmin, vmax, levels + 1)
            if(self.windType == "FORT"):
                # the mesh is turned into a pixel grid once; each frame is then a gather, as for the water maps
                print("Rasterizing wind mesh for the map frames", flush=True)
                windRasterizer = MeshRasterizer(self.mapWindPointsLongitudes, self.mapWindPointsLatitudes,
                                                self.mapWindTriangles, self.mapWindMaskedTriangles, plotAxis)
            def drawWindFrame(index):
                fig, ax = plt.subplots(figsize=mapFigureSize)
#                 plt.figure(figsize=(6, 6))
    #             print(self.endWindPointsLongitudes)
    #             print(self.endWindPointsLatitudes)
    #             print(self.endSpeeds)
                plt.imshow(img, alpha=0.5, extent=self.backgroundAxis, aspect=aspectRatio, zorder=2)
                basemap.label(plt.gca(), self.backgroundAxis)   # most important town names (vector basemap only)
#                 plt.imshow(img, alpha=0.5, extent=[-76.59179620444773, -63.41595750651321, 46.70943547053439, 36.92061410517965], zorder=2)
                if(self.windType == "FORT"):
#                     plt.scatter(self.mapWindPointsLongitudes, self.mapWindPointsLatitudes, c=self.mapSpeeds[index], alpha=0.5, label="Forecast", marker=".")
                    contourset = windRasterizer.imshow(ax, self.mapSpeeds[index], cmap="jet", vmin=vmin, vmax=vmax, aspect=aspectRatio, zorder=1)
                elif(self.windType == "POST"):
#                     plt.scatter(self.mapWindPointsLongitudes, self.mapWindPointsLatitudes, c=self.mapSpeeds[index], alpha=0.3, label="Forecast", marker=".", s=100)
#                     contourset = ax.tricontourf(self.mapWindPointsLongitudes, self.mapWindPointsLatitudes, self.mapSpeeds[index], levelBoundaries, alpha=0.5, vmin=vmin, vmax=vmax)
                    contourset = ax.pcolormesh(self.mapWindPointsLongitudes, self.mapWindPointsLatitudes, self.mapSpeeds[index], shading='gouraud', cmap="jet", vmin=vmin, vmax=vmax, zorder=1)
                elif(self.windType == "GFS"):
#                     plt.scatter(self.mapWindPointsLongitudes, self.mapWindPointsLatitudes, c=self.mapSpeeds[index], alpha=0.3, label="Forecast", marker=".", s=3600)
#                     contourset = ax.tricontourf(self.mapWindPointsLongitudes, self.mapWindPointsLatitudes, self.mapSpeeds[index], levelBoundaries, alpha=0.5, vmin=vmin, vmax=vmax)
#                     print(len(self.mapWindPointsLongitudes), len(self.mapWindPointsLatitudes), len(self.mapSpeeds[index]))
                    contourset = ax.pcolormesh(self.mapWindPointsLongitudes, self.mapWindPointsLatitudes, self.mapSpeeds[index], shading='gouraud', cmap="jet", vmin=vmin, vmax=vmax, zorder=1)
                plt.axis(plotAxis)
#                 plt.axis([-76.59179620444773, -63.41595750651321, 36.92061410517965, 46.70943547053439])
                self.styleMapAxes(plt.gca(), "Wind Speed", self.mapWindTimes[index])
#                 plt.xlabel(datetime.fromtimestamp(timestamp, timezone.utc))
    #             graphs up to 10 m/s, ~20 knots
                roundColorbarTicks(plt.colorbar(
                    ScalarMappable(norm=contourset.norm, cmap=contourset.cmap),
                    ticks=range(vmin, vmax+5, 5),
                    boundaries=levelBoundaries,
                    values=(levelBoundaries[:-1] + levelBoundaries[1:]) / 2,
                    label="Meters/Second",
                    ax=plt.gca()
                ), mapAx=ax)

                def update(index):
                    if(self.windType == "FORT"):
                        contourset.set_data(windRasterizer.values(self.mapSpeeds[index]))
                    else:   # GFS / POST regular grid (gouraud pcolormesh)
                        contourset.set_array(np.asarray(self.mapSpeeds[index]))
                return fig, ax, update
            self.writeMapMovie(graph_directory, "wind", self.mapWindTimes, drawWindFrame, "Wind speed")
            mapSpeedsNoNan = np.nan_to_num(self.mapSpeeds)
            swathWind = np.max(mapSpeedsNoNan, axis=0)
            fig, ax = plt.subplots(figsize=mapFigureSize)
            plt.imshow(img, alpha=0.5, extent=self.backgroundAxis, aspect=aspectRatio, zorder=2)
            basemap.label(plt.gca(), self.backgroundAxis)   # most important town names (vector basemap only)
            if(self.windType == "FORT"):
                contourset = windRasterizer.imshow(ax, swathWind, cmap="jet", vmin=vmin, vmax=vmax, aspect=aspectRatio, zorder=1)
            else:
                contourset = ax.pcolormesh(self.mapWindPointsLongitudes, self.mapWindPointsLatitudes, swathWind, shading='gouraud', cmap="jet", vmin=vmin, vmax=vmax, zorder=1)
            plt.axis(plotAxis)
            self.styleMapAxes(plt.gca(), "Wind Swath")
#             plt.xlabel(datetime.fromtimestamp(int(self.mapWindTimes[index]), timezone.utc))
#             graphs up to 10 m/s, ~20 knots
            roundColorbarTicks(plt.colorbar(
                ScalarMappable(norm=contourset.norm, cmap=contourset.cmap),
                ticks=range(vmin, vmax+5, 5),
                boundaries=levelBoundaries,
                values=(levelBoundaries[:-1] + levelBoundaries[1:]) / 2,
                label="Meters/Second",
                ax=plt.gca()
            ), mapAx=ax)
            plt.savefig(graph_directory + 'map_wind_swath.png', bbox_inches="tight", dpi=MAP_DPI)
            plt.close()
            gc.collect()
        if(len(self.mapRainTimes) > 0):
            vmin = 0
            vmax = math.ceil(self.maxRain)
            vmax = 25
            vmax = 5
            vmaxAccumulation = 500
#             vmaxAccumulation = 10
            levels = 100
            levelBoundaries = np.linspace(vmin, vmax, levels + 1)
            levelBoundariesAccumulation = np.linspace(vmin, vmaxAccumulation, levels + 1)
            def drawRainFrame(index):
                fig, ax = plt.subplots(figsize=mapFigureSize)
    #             print(self.endWavePointsLongitudes)
    #             print(self.endWavePointsLatitudes)
    #             print(self.endSWH)
                plt.imshow(img, extent=self.backgroundAxis, alpha=0.6, aspect=aspectRatio, zorder=2)
                basemap.label(plt.gca(), self.backgroundAxis)   # most important town names (vector basemap only)
#                 contourset = ax.tricontourf(self.mapRainPointsLongitudes, self.mapRainPointsLatitudes, self.mapRains[index], levelBoundaries, alpha=0.5, vmin=vmin, vmax=vmax)
                contourset = ax.pcolormesh(self.mapRainPointsLongitudes, self.mapRainPointsLatitudes, self.mapRains[index], shading='gouraud', cmap="jet", vmin=vmin, vmax=vmax, zorder=1)
                plt.axis(plotAxis)
                self.styleMapAxes(plt.gca(), "Rain", self.mapRainTimes[index])
    #             plt.gca().invert_yaxis()
                roundColorbarTicks(plt.colorbar(
                    ScalarMappable(norm=contourset.norm, cmap=contourset.cmap),
                    ticks=range(vmin, vmax+5, 5),
                    boundaries=levelBoundaries,
                    values=(levelBoundaries[:-1] + levelBoundaries[1:]) / 2,
                    label="Millimeters/Hour",
                    ax=plt.gca()
                ), mapAx=ax)

                def update(index):
                    contourset.set_array(np.asarray(self.mapRains[index]))
                return fig, ax, update
            self.writeMapMovie(graph_directory, "rain", self.mapRainTimes, drawRainFrame, "Rain rate")
            mapRainsNoNan = np.nan_to_num(self.mapRains)
            accumulatedRain = np.sum(mapRainsNoNan, axis=0)
            fig, ax = plt.subplots(figsize=mapFigureSize)
            plt.imshow(img, alpha=0.5, extent=self.backgroundAxis, aspect=aspectRatio, zorder=2)
            basemap.label(plt.gca(), self.backgroundAxis)   # most important town names (vector basemap only)
            contourset = ax.pcolormesh(self.mapRainPointsLongitudes, self.mapRainPointsLatitudes, accumulatedRain, shading='gouraud', cmap="jet", vmin=vmin, vmax=vmaxAccumulation, zorder=1)
            plt.axis(plotAxis)
            self.styleMapAxes(plt.gca(), "Rain Accumulation")
#             plt.xlabel(datetime.fromtimestamp(int(self.mapWindTimes[index]), timezone.utc))
#             graphs up to 10 m/s, ~20 knots
            roundColorbarTicks(plt.colorbar(
                ScalarMappable(norm=contourset.norm, cmap=contourset.cmap),
#                 Increase vmax by factor of length of time to fit accumulation
                ticks=range(vmin, vmaxAccumulation+5, 50),
                boundaries=levelBoundariesAccumulation,
                values=(levelBoundariesAccumulation[:-1] + levelBoundariesAccumulation[1:]) / 2,
                label="Millimeters",
                ax=plt.gca()
            ), mapAx=ax)
            plt.savefig(graph_directory + 'map_rain_accumulation.png', bbox_inches="tight", dpi=MAP_DPI)
            plt.close()
            gc.collect()
        if(len(self.mapElevation) > 0):
            vmin = -30
            vmax = 10
#             vmax = math.ceil(self.maxElevation)
            levels = 100
            levelBoundaries = np.linspace(vmin, vmax, levels + 1)
            # waveTriangulation = Triangulation(self.mapWavePointsLongitudes, self.mapWavePointsLatitudes, triangles=self.mapWaveTriangles, mask=self.mapWaveMaskedTriangles)
#             print("triangle len", self.mapElevationTriangles)
            elevationTriangulation = Triangulation(self.mapElevationPointsLongitudes, self.mapElevationPointsLatitudes, triangles=self.mapElevationTriangles, mask=self.mapElevationMaskedTriangles)
            fig, ax = plt.subplots(figsize=(9,9))
            plt.imshow(img, alpha=0.5, extent=self.backgroundAxis, aspect=aspectRatio, zorder=2)
            basemap.label(plt.gca(), self.backgroundAxis)   # most important town names (vector basemap only)
            contourset = ax.tripcolor(elevationTriangulation, self.mapElevation, shading='gouraud', cmap="jet", vmin=vmin, vmax=vmax, zorder=1)
#             ax.scatter(self.mapElevationPointsLongitudes, self.mapElevationPointsLatitudes, label="Nodes", alpha=0.1, marker=".", s=1, zorder=4, color="purple")
#             if(self.assetExists):
#                 ax.scatter(self.assetLongitudes, self.assetLatitudes, label="Assets", zorder=3, alpha=0.7, marker=".", s=40, color="black")
            ax.scatter(self.assetLongitudes, self.assetLatitudes, label="Assets", zorder=3, alpha=0.7, marker=".", s=40, color="black")

#             Below line graphs mesh points
#             ax.scatter(self.mapElevationPointsLongitudes, self.mapElevationPointsLatitudes, label="Nodes", zorder=3, alpha=0.7, marker=".", s=1, color="black")
#           Below line graphs ASSET points without the need for observational asset data to have been generated
#             ax.scatter(self.elevationLongitudes, self.elevationLatitudes, label="Data Locations", zorder=3, alpha=0.7, marker=".", s=40, color="black")
#             for index in range(len(self.datapointsElevation)):
#                 ax.annotate(str(round(self.datapointsElevation[index], 2)), (self.elevationLongitudes[index], self.elevationLatitudes[index]))
            plt.axis(plotAxis)
            self.styleMapAxes(plt.gca(), "Elevation Map")
#             plt.title("Map Elevation - " + "surf distance: " + self.runupSurfDistance[index] + " offshore distance: " + self.runupOffshoreDistance[index] + " slope: " + self.runupAverageSlope[index])
#             ax.legend(loc="upper right")
#             plt.xlabel(datetime.fromtimestamp(int(self.mapWindTimes[index]), timezone.utc))
#             graphs up to 10 m/s, ~20 knots
            roundColorbarTicks(plt.colorbar(
                ScalarMappable(norm=contourset.norm, cmap=contourset.cmap),
                ticks=range(vmin, vmax+5, 10),
                boundaries=levelBoundaries,
                values=(levelBoundaries[:-1] + levelBoundaries[1:]) / 2,
                label="Meters",
                ax=plt.gca()
            ), mapAx=ax)        
            plt.savefig(graph_directory + 'map_elevation.png', dpi=MAP_DPI)
            plt.close()
            gc.collect()
        if(len(self.mapEtaTimes) > 0):
            vmin = -1
            vmax = math.ceil(self.maxEta)
#             vmax = 20
            levels = 100
            levelBoundaries = np.linspace(vmin, vmax, levels + 1)
            def drawEtaFrame(index):
                fig, ax = plt.subplots()
    #             print(self.endWavePointsLongitudes)
    #             print(self.endWavePointsLatitudes)
    #             print(self.endSWH)
                plt.imshow(img, extent=self.backgroundAxis, alpha=0.6, aspect=aspectRatio, zorder=2)
                basemap.label(plt.gca(), self.backgroundAxis)   # most important town names (vector basemap only)
                contourset = ax.pcolormesh(self.mapEtaPointsLongitudes, self.mapEtaPointsLatitudes, self.mapEta[index], shading='gouraud', cmap="jet", vmin=vmin, vmax=vmax, zorder=1)
#               Todo: Fix triangulation errors
#                 contourset = ax.tripcolor(self.mapWaterPointsLongitudes, self.mapWaterPointsLatitudes, self.mapWaters[index], shading='gouraud', cmap="jet", vmin=vmin, vmax=vmax, zorder=1)
                plt.axis(plotAxis)
                self.styleMapAxes(plt.gca(), "Eta Elevation", self.mapEtaTimes[index])
    #             plt.gca().invert_yaxis()
                roundColorbarTicks(plt.colorbar(
                    ScalarMappable(norm=contourset.norm, cmap=contourset.cmap),
                    ticks=range(vmin, vmax+5, 2),
                    boundaries=levelBoundaries,
                    values=(levelBoundaries[:-1] + levelBoundaries[1:]) / 2,
                    label="Meters",
                    ax=plt.gca()
                ), mapAx=ax)

                def update(index):
                    contourset.set_array(np.asarray(self.mapEta[index]))
                return fig, ax, update
            self.writeMapMovie(graph_directory, "eta", self.mapEtaTimes, drawEtaFrame, "Eta elevation")
            mapEtaNoNan = np.nan_to_num(self.mapEta)
            swathEta = np.max(self.mapEta, axis=0)
            fig, ax = plt.subplots()
            plt.imshow(img, alpha=0.5, extent=self.backgroundAxis, aspect=aspectRatio, zorder=2)
            basemap.label(plt.gca(), self.backgroundAxis)   # most important town names (vector basemap only)
            contourset = ax.pcolormesh(self.mapEtaPointsLongitudes, self.mapEtaPointsLatitudes, swathEta, shading='gouraud', cmap="jet", vmin=vmin, vmax=vmax, zorder=1)
            plt.axis(plotAxis)
            self.styleMapAxes(plt.gca(), "Eta Swath")
#             plt.xlabel(datetime.fromtimestamp(int(self.mapWindTimes[index]), timezone.utc))
#             graphs up to 10 m/s, ~20 knots
            roundColorbarTicks(plt.colorbar(
                ScalarMappable(norm=contourset.norm, cmap=contourset.cmap),
                ticks=range(vmin, vmax+5, 2),
                boundaries=levelBoundaries,
                values=(levelBoundaries[:-1] + levelBoundaries[1:]) / 2,
                label="Meters",
                ax=plt.gca()
            ), mapAx=ax)
            plt.savefig(graph_directory + 'map_eta_swath.png', dpi=MAP_DPI)
            plt.close()
            gc.collect()
        if(len(self.mapWaterTimes) > 0):
            vmin = -1
#             vmax = math.ceil(self.maxWater)
            vmax = 3
#             vmax = 20
            levels = 100
            levelBoundaries = np.linspace(vmin, vmax, levels + 1)

            # Diverging colormap centered on the datum (0 m) instead of the
            # rainbow "jet" map, which has no perceptual ordering for magnitude.
            waterCmap = plt.get_cmap("RdBu_r")
            waterNorm = mcolors.TwoSlopeNorm(vmin=vmin, vcenter=0, vmax=vmax)

            # The mesh is turned into a pixel grid once and every frame reuses one
            # figure, so a frame costs one numpy gather and a redraw instead of a
            # tripcolor of ~1M triangles plus a fresh figure.
            print("Rasterizing water mesh for the map frames", flush=True)
            rasterizer = MeshRasterizer(self.mapWaterPointsLongitudes, self.mapWaterPointsLatitudes,
                                        self.mapWaterTriangles, self.mapWaterMaskedTriangles, plotAxis)
            self.writeWaterVideo(graph_directory, rasterizer, plotAxis, img)
            gc.collect()
        # Max water over the run. RICHAMP_max_inundation.png is drawn on every water run
        # (the dashboard picks it up); map_water_swath.png, the same figure, only with --maps.
        if(self.mapWaterMax is not None):
            if(len(self.mapWaterTimes) == 0):
                print("Rasterizing water mesh for the max water map", flush=True)
                rasterizer = MeshRasterizer(self.mapWaterPointsLongitudes, self.mapWaterPointsLatitudes,
                                            self.mapWaterTriangles, self.mapWaterMaskedTriangles, plotAxis)
            if(len(self.mapWaterTimes) > 0):
                self.drawWaterSwath(graph_directory + "map_water_swath.png", self.mapWaterMax, rasterizer, plotAxis, img, aspectRatio)
            # RICHAMP_max_inundation.png keeps the colour bar of the old MATLAB plot_max_inundation.m:
            # turbo, from the lowest to the highest max water level of the nodes inside the map
            west, east, south, north = plotAxis
            longitudes = np.asarray(self.mapWaterPointsLongitudes)
            latitudes = np.asarray(self.mapWaterPointsLatitudes)
            waterMax = np.asarray(self.mapWaterMax, dtype=np.float64)
            inMap = ((longitudes >= west) & (longitudes <= east) & (latitudes >= south) & (latitudes <= north)
                     & (waterMax != MeshRasterizer.DRY) & np.isfinite(waterMax))
            if(inMap.any()):
                inundationMin = float(waterMax[inMap].min())
                inundationMax = float(waterMax[inMap].max())
                if(inundationMax <= inundationMin):   # flat field (e.g. a zero placeholder run)
                    inundationMax = inundationMin + 0.01
                self.drawWaterSwath(graph_directory + "RICHAMP_max_inundation.png", self.mapWaterMax, rasterizer, plotAxis, img,
                                    aspectRatio, cmapName="turbo", vminSwath=inundationMin, vmax=inundationMax,
                                    colorbarLabel="SSH [m]", matlabColorbar=True)
            else:
                print("No wet node inside the map; RICHAMP_max_inundation.png not drawn", flush=True)
            del rasterizer
            gc.collect()
        if(len(self.mapVelocityTimes) > 0):
            vmin = 0
            vmax = math.ceil(self.maxVelocity)
            levels = 100
            levelBoundaries = np.linspace(vmin, vmax, levels + 1)

            # Speed is always >= 0, so a one-hue sequential ramp reads better
            # than a diverging colormap.
            velocityCmap = plt.get_cmap("viridis")
            datapointColor = "#4a3aa7"   # violet

            # Same picture as tripcolor(shading="gouraud") with dry triangles masked, but the mesh is
            # turned into a pixel grid once and a frame is a gather (MeshRasterizer, as for water)
            print("Rasterizing velocity mesh for the map frames", flush=True)
            velocityRasterizer = MeshRasterizer(self.mapVelocityPointsLongitudes, self.mapVelocityPointsLatitudes,
                                                self.mapVelocityTriangles, self.mapVelocityMaskedTriangles, plotAxis)

            def drawVelocityFrame(index):
                fig, ax = plt.subplots(figsize=(9,9), dpi=MAP_DPI)
                plt.imshow(img, extent=self.backgroundAxis, alpha=0.6, aspect=aspectRatio, zorder=2)
                basemap.label(plt.gca(), self.backgroundAxis)   # most important town names (vector basemap only)
                field = velocityRasterizer.imshow(ax, self.mapVelocitySpeeds[index], cmap=velocityCmap, vmin=vmin, vmax=vmax, aspect=aspectRatio, zorder=1)
                ax.scatter(self.velocityLongitudes, self.velocityLatitudes, label="Datapoints", color=datapointColor, edgecolors="white", linewidths=0.5, s=30, zorder=3)

                plt.axis(plotAxis)
                self.styleMapAxes(ax, "Water Velocity", self.mapVelocityTimes[index])
                ax.legend(loc="upper right", framealpha=0.9, fontsize=8)
                roundColorbarTicks(plt.colorbar(
                    ScalarMappable(norm=mcolors.Normalize(vmin=vmin, vmax=vmax), cmap=velocityCmap),
                    boundaries=levelBoundaries,
                    values=(levelBoundaries[:-1] + levelBoundaries[1:]) / 2,
                    label="Velocity (m/s)",
                    ax=plt.gca()
                ), mapAx=ax)

                def update(index):
                    field.set_data(velocityRasterizer.values(self.mapVelocitySpeeds[index]))
                return fig, ax, update
            self.writeMapMovie(graph_directory, "velocity", self.mapVelocityTimes, drawVelocityFrame, "Water velocity")
            del velocityRasterizer

            swathVelocity = np.max(self.mapVelocitySpeeds, axis=0)
            swathMaskedTriangles = self.mapVelocityMaskedTriangles.copy()
            for index, triangle in enumerate(self.mapVelocityTriangles):
                for pointIndex in triangle:
                    speed = swathVelocity[pointIndex]
                    if(speed == -99999.0):
                        swathMaskedTriangles[index] = True
                        break
            velocityTriangulation = Triangulation(self.mapVelocityPointsLongitudes, self.mapVelocityPointsLatitudes, triangles=self.mapVelocityTriangles, mask=swathMaskedTriangles)
            fig, ax = plt.subplots(figsize=(9,9), dpi=MAP_DPI)
            plt.imshow(img, alpha=0.5, extent=self.backgroundAxis, aspect=aspectRatio, zorder=2)
            basemap.label(plt.gca(), self.backgroundAxis)   # most important town names (vector basemap only)
            ax.tripcolor(velocityTriangulation, swathVelocity, shading='gouraud', cmap=velocityCmap, vmin=vmin, vmax=vmax, zorder=1)
            ax.scatter(self.velocityLongitudes, self.velocityLatitudes, label="Datapoints", color=datapointColor, edgecolors="white", linewidths=0.5, s=30, zorder=3)
            plt.axis(plotAxis)
            self.styleMapAxes(ax, "Water Velocity Swath")
            ax.legend(loc="upper right", framealpha=0.9, fontsize=8)
            roundColorbarTicks(plt.colorbar(
                ScalarMappable(norm=mcolors.Normalize(vmin=vmin, vmax=vmax), cmap=velocityCmap),
                boundaries=levelBoundaries,
                values=(levelBoundaries[:-1] + levelBoundaries[1:]) / 2,
                label="Max Velocity (m/s)",
                ax=plt.gca()
            ), mapAx=ax)
            plt.savefig(graph_directory + 'map_velocity_swath.png', bbox_inches="tight")
            plt.close()
            gc.collect()
        if(len(self.mapWaveTimes) > 0):
            vmin = 0
            vmax = math.ceil(self.maxSWH)
            vmax = 5
            levels = 100
            levelBoundaries = np.linspace(vmin, vmax, levels + 1)
            # waveTriangulation = Triangulation(self.mapWavePointsLongitudes, self.mapWavePointsLatitudes, triangles=self.mapWaveTriangles, mask=self.mapWaveMaskedTriangles)
            waveTriangles = np.asarray(self.mapWaveTriangles)
            waveBaseMask = np.asarray(self.mapWaveMaskedTriangles, dtype=bool)
            waveTriangulation = Triangulation(self.mapWavePointsLongitudes, self.mapWavePointsLatitudes, triangles=waveTriangles)

            def waveMask(index):
                # triangles with a dry (-99999) corner are left out, as before, in one numpy step
                return waveBaseMask | (np.asarray(self.mapSWH[index])[waveTriangles] == -99999.0).any(axis=1)

            def drawWaveFrame(index):
                fig, ax = plt.subplots(figsize=mapFigureSize)
                waveTriangulation.set_mask(waveMask(index))
                plt.imshow(img, extent=self.backgroundAxis, aspect=aspectRatio)
                basemap.label(plt.gca(), self.backgroundAxis)   # most important town names (vector basemap only)
                contours = [ax.tricontourf(waveTriangulation, self.mapSWH[index], levelBoundaries, alpha=0.5, vmin=vmin, vmax=vmax)]
                contourset = contours[0]
                plt.axis(plotAxis)
                self.styleMapAxes(plt.gca(), "Significant Wave Height", self.mapWaveTimes[index])
    #             plt.gca().invert_yaxis()
                roundColorbarTicks(plt.colorbar(
                    ScalarMappable(norm=contourset.norm, cmap=contourset.cmap),
                    ticks=range(vmin, vmax+5, 5),
                    boundaries=levelBoundaries,
                    values=(levelBoundaries[:-1] + levelBoundaries[1:]) / 2,
                    label="Meters",
                    ax=plt.gca()
                ), mapAx=ax)                

                def update(index):
                    # filled contours cannot take new data: swap the old set for a new one
                    contours[0].remove()
                    waveTriangulation.set_mask(waveMask(index))
                    contours[0] = ax.tricontourf(waveTriangulation, self.mapSWH[index], levelBoundaries, alpha=0.5, vmin=vmin, vmax=vmax)
                return fig, ax, update
            self.writeMapMovie(graph_directory, "wave", self.mapWaveTimes, drawWaveFrame, "Significant wave height")
            swathSWH = np.max(self.mapSWH, axis=0)
            for index, triangle in enumerate(self.mapWaveTriangles):
                for pointIndex in triangle:
                    swh = swathSWH[pointIndex]
#                     Check for nan value
#                     point = (self.mapWaterPointsLongitudes[pointIndex], self.mapWaterPointsLatitudes[pointIndex])
                    if(swh == -99999.0):
#                     if(point[0] < -72.1 and point[0] > -72.15 and point[1] > 41.4 and point[1] < 41.42):
#                         print("point, water", point, water)
                        self.mapWaveMaskedTriangles[index] = True
                        break
            waveTriangulation = Triangulation(self.mapWavePointsLongitudes, self.mapWavePointsLatitudes, triangles=self.mapWaveTriangles, mask=self.mapWaveMaskedTriangles)
            fig, ax = plt.subplots(figsize=mapFigureSize)
            plt.imshow(img, alpha=0.5, extent=self.backgroundAxis, aspect=aspectRatio, zorder=2)
            basemap.label(plt.gca(), self.backgroundAxis)   # most important town names (vector basemap only)
            contourset = ax.tricontourf(waveTriangulation, swathSWH, levelBoundaries, alpha=0.5, vmin=vmin, vmax=vmax, zorder=1)
            ax.scatter(self.waveLongitudes, self.waveLatitudes, label="Datapoints")
            if(self.tideExists):
                    ax.scatter(self.tideLongitudes, self.tideLatitudes, label="Tide", zorder=3)
            plt.axis(plotAxis)
            self.styleMapAxes(plt.gca(), "Wave Significant Wave Height Swath")
#             plt.xlabel(datetime.fromtimestamp(int(self.mapWindTimes[index]), timezone.utc))
#             graphs up to 10 m/s, ~20 knots
            roundColorbarTicks(plt.colorbar(
                ScalarMappable(norm=contourset.norm, cmap=contourset.cmap),
                ticks=range(vmin, vmax+5, 5),
                boundaries=levelBoundaries,
                values=(levelBoundaries[:-1] + levelBoundaries[1:]) / 2,
                label="Meters",
                ax=plt.gca()
            ), mapAx=ax)        
            plt.savefig(graph_directory + 'map_swh_swath.png', bbox_inches="tight", dpi=MAP_DPI)
            plt.close()
            gc.collect()
        # Plot wind speed over time
        for index in range(numberOfWindDatapoints):
            if(len(self.datapointsSpeeds) > 0):
                fig, ax = plt.subplots(figsize=(16,9))
                ax.scatter(self.windTimes, self.datapointsSpeeds[index], marker=".", label="Forecast")
                if(self.obsExists):
                    ax.scatter(self.obsDatapointsTimes[index], self.obsDatapointsSpeeds[index], marker=".", label="Obs")
                ax.legend(loc="lower right")
#                 ax.set_ylim([0, 50])
                stationName = self.obsLabels[index]
                plt.title(stationName + " station wind speed", fontsize=24)
#                 plt.xlabel("Hours since " + self.windStartDate.strftime(self.DATE_FORMAT))
                plt.ylabel("wind speed (m/s)")
                plt.savefig(graph_directory + stationName + '_wind_speed.png')
                plt.close()
            if(len(self.datapointsDirections) > 0):
                fig, ax = plt.subplots(figsize=(16,9))
                ax.scatter(self.windTimes, self.datapointsDirections[index], marker=".", label="Forecast")
                if(self.obsExists):
                    ax.scatter(self.obsDatapointsTimes[index], self.obsDatapointsDirections[index], marker=".", label="Obs")
                ax.legend(loc="lower right")
#                 ax.set_ylim([0, 50])
                stationName = self.obsLabels[index]
                plt.title(stationName + " station wind directions", fontsize=24)
                plt.ylabel("wind from (degrees)")
                plt.savefig(graph_directory + stationName + '_wind_direction.png')
                plt.close()
        if(self.windFigure and self.windExists):
            self.drawWindFigures(graph_directory)
        # Plot water velocity (current speed/direction) over time
        for index in range(numberOfVelocityDatapoints):
            stationName = self.velocityStationNames[index]
            if(len(self.datapointsVelocitySpeeds) > 0):
                fig, ax = plt.subplots(figsize=(16,9))
                ax.plot(self.velocityTimes, self.datapointsVelocitySpeeds[index], label="Forecast")
                ax.legend(loc="lower right")
                plt.title(self.titlePrefix + stationName + " station current speed", fontsize=24)
                plt.ylabel("current speed (m/s)")
                plt.xticks(rotation=45, ha='right')
                plt.savefig(graph_directory + stationName + '_velocity_speed.png', bbox_inches='tight')
                plt.close()
            if(len(self.datapointsVelocityDirections) > 0):
                fig, ax = plt.subplots(figsize=(16,9))
                ax.scatter(self.velocityTimes, self.datapointsVelocityDirections[index], marker=".", label="Forecast")
                ax.legend(loc="lower right")
                plt.title(self.titlePrefix + stationName + " station current direction", fontsize=24)
                plt.ylabel("current direction (degrees)")
                plt.xticks(rotation=45, ha='right')
                plt.savefig(graph_directory + stationName + '_velocity_direction.png', bbox_inches='tight')
                plt.close()
        for index in range(numberOfRainDatapoints):
            if(len(self.datapointsRains) > 0):
                fig, ax = plt.subplots()
                ax.scatter(self.rainTimes, self.datapointsRains[index], marker=".", label="Forecast")
                if(self.gaugeExists):
                    ax.plot(self.gaugeDatapointsTimes[index], self.gaugeDatapointsRains[index], label="Gauge")
                    gaugeNoNan = np.nan_to_num(self.gaugeDatapointsRains[index])
                    accumulationGauge = rainText(np.sum(gaugeNoNan))
                    accumulationSeriesGauge = []
                    for rainIndex, gaugeRain in enumerate(gaugeNoNan):
                        if(rainIndex == 0):
                            accumulationSeriesGauge.append(gaugeRain)
                        else:
                            accumulationSeriesGauge.append(gaugeRain + accumulationSeriesGauge[rainIndex - 1])

                else:
                    accumulationGauge = "NA"
                    accumulationSeriesGauge = []
                ax.legend(loc="lower right")
                stationName = self.gaugeLabels[index]
                

                rainNoNan = np.nan_to_num(self.datapointsRains[index])
                accumulationRain = rainText(np.sum(rainNoNan))
                accumulationSeriesRain = []
                for rainIndex, rain in enumerate(rainNoNan):
                    if(rainIndex == 0):
                        accumulationSeriesRain.append(rain)
                    else:
                        accumulationSeriesRain.append(rain + accumulationSeriesRain[rainIndex - 1])
                plt.title(stationName + " rain-accumulation forecast/gauge:" + accumulationRain + "/" + accumulationGauge)
                plt.xlabel("Hours since " + self.rainStartDate.strftime(self.DATE_FORMAT))
                plt.ylabel("rain (mm/hr)")
                plt.savefig(graph_directory + stationName + '_rain.png')
                plt.close()
#                Plot accumulation series
                fig, ax = plt.subplots()
                ax.scatter(self.rainTimes, accumulationSeriesRain, marker=".", label="Forecast")
                if(self.gaugeExists):
                    ax.plot(self.gaugeDatapointsTimes[index], accumulationSeriesGauge, label="Gauge")
                ax.legend(loc="lower right")
                plt.title(stationName + " accumulated rain- forecast/gauge:" + accumulationRain + "/" + accumulationGauge)
                plt.xlabel("Hours since " + self.rainStartDate.strftime(self.DATE_FORMAT))
                plt.ylabel("rain (mm)")
                plt.savefig(graph_directory + stationName + '_rain_accumulation.png')
                plt.close()
        statisticsCsvRows = []
        surgeCsvRows = []
        waterSeriesCsvRows = []
        for index in range(numberOfWaterDatapoints):
            if(len(self.datapointsWaters) > 0):
                if(self.plotPredictions and self.tidewaterExists):
                    # STOFS-only graphs: the water surface and the tide alone as two panels
                    self.generateSplitWaterGraph(index, graph_directory, statisticsCsvRows)
                else:
                    # Publication style figure: compact layout, title and a small
                    # forcing/date subtitle in place of the global banner
                    # Model series, each with its statistics against the observations
                    modelSeries = []
                    if(self.stillwaterExists):
                        modelSeries.append(("ADCIRC Stillwater", self.stillwaterTimes, self.datapointsStillwaters[index], ":"))
                    if(self.tidewaterExists):
                        modelSeries.append((self.tidewaterLabel, self.tidewaterTimes, self.datapointsTidewaters[index], "-."))
                    modelSeries.append((self.waterLabel, self.waterTimes, self.datapointsWaters[index], "-"))
                    if(self.stofsExists and len(self.stofsDatapoints[index][0]) > 0):
                        modelSeries.append(("NOAA STOFS", self.stofsDatapoints[index][0], self.stofsDatapoints[index][1], "-"))
                    seriesStatistics = []
                    if(self.tideExists):
                        for label, times, values, style in modelSeries:
                            seriesStatistics.append(waterStatistics(times, values, self.tideDatapointsTimes[index],
                                                                    self.tideDatapointsWaters[index]))
                    statisticsRows = sum(stats is not None for stats in seriesStatistics)
                    # --surgeExists: ADCIRC and STOFS minus the NOAA predicted tide, for stations
                    # that have a prediction (NOAA gauges; not NEST)
                    hasPrediction = (self.tideExists and index < len(self.tideDatapointsPredictionTimes)
                                     and len(self.tideDatapointsPredictionTimes[index]) > 0)
                    surgeSeries = []
                    if self.plotSurge and hasPrediction:
                        for label, times, values, style in modelSeries:
                            if label in (self.waterLabel, "NOAA STOFS"):
                                residual = surgeResidual(times, values, self.tideDatapointsPredictionTimes[index],
                                                         self.tideDatapointsPredictionWaters[index])
                                if residual is not None:
                                    surgeSeries.append((label, residual[0], residual[1]))
                    panelHeights = [5.5]
                    if surgeSeries:
                        panelHeights.append(2.6)
                    if statisticsRows:
                        tableHeight = 0.3 * statisticsRows + 0.85
                        panelHeights.append(tableHeight)
                    if surgeSeries:
                        panelHeights.append(0.3 * len(surgeSeries) + 0.85)
                    fig, axes = plt.subplots(len(panelHeights), 1, figsize=(11, sum(panelHeights)), layout="constrained",
                                             height_ratios=panelHeights)
                    axes = list(np.atleast_1d(axes))
                    ax = axes.pop(0)
                    surgeAx = axes.pop(0) if surgeSeries else None
                    statisticsAx = axes.pop(0) if statisticsRows else None
                    surgeTableAx = axes.pop(0) if surgeSeries else None
                    fig.richampBannerDrawn = True
                    lineWidth = 2.0
                    seriesColors = []
                    for label, times, values, style in modelSeries:
                        # ADCIRC keeps C0 and the observations C1; the variants get their own colors
                        color = {"NOAA STOFS": "C3", "ADCIRC Stillwater": "C2", self.tidewaterLabel: "C4", self.waterLabel: "C0"}[label]
                        line, = ax.plot(times, values, label=label, color=color, linestyle=style, linewidth=lineWidth)
                        seriesColors.append(line.get_color())
                    if(self.tideExists):
                        ax.plot(self.tideDatapointsTimes[index], self.tideDatapointsWaters[index], label=self.obsLabelFor(index), color="C1", linestyle="--", linewidth=lineWidth)
                        if((self.plotPredictions or surgeSeries) and hasPrediction):
                            ax.plot(self.tideDatapointsPredictionTimes[index], self.tideDatapointsPredictionWaters[index], label="NOAA Predicted Tide", color="0.45", linestyle=":", linewidth=lineWidth)
                    stationName = self.tideLabels[index]
                    stationId = self.tideIds[index] if index < len(self.tideIds) else ""
                    # the same series as on this graph, for water_timeseries.csv
                    plotted = [(label, times, values) for label, times, values, style in modelSeries]
                    if(self.tideExists):
                        plotted.append((self.obsLabelFor(index), self.tideDatapointsTimes[index], self.tideDatapointsWaters[index]))
                        if((self.plotPredictions or surgeSeries) and hasPrediction):
                            plotted.append(("NOAA Predicted Tide", self.tideDatapointsPredictionTimes[index],
                                            self.tideDatapointsPredictionWaters[index]))
                    for label, times, values in plotted:
                        for t, value in zip(times, values):
                            waterSeriesCsvRows.append([stationName, stationId, label, t, value])
                    maxElevation = str(round(max(self.datapointsWaters[index]), 2))

                    title = self.titlePrefix + stationName
                    if stationId:
                        title += " — Station " + stationId
                    fig.suptitle(title, fontsize=15, fontweight="bold")
                    subtitle = bannerSubtitle(self.stormBanner, self.waterTimes[0], self.waterTimes[-1])
                    if self.stofsNote:
                        subtitle = (subtitle + "\n" if subtitle else "") + self.stofsNote
                    if subtitle:
                        ax.set_title(subtitle, fontsize=11, color="0.25")

                    ax.set_ylabel("Water Level (m)", fontsize=12)
                    ax.tick_params(labelsize=10)
                    ax.margins(x=0)
                    # Headroom above the highest crest so the legend sits clear of the data
                    low, high = ax.get_ylim()
                    ax.set_ylim(low, high + 0.15 * (high - low))
                    drawFloodBands(ax, stationId)   # --floodBands: NWS flood categories, m NAVD88
                    ax.xaxis.set_major_locator(mdates.DayLocator(tz=timezone.utc))
                    ax.xaxis.set_major_formatter(plt.FuncFormatter(
                        lambda value, position: (lambda d: f"{d:%b} {d.day}")(mdates.num2date(value, tz=timezone.utc))))
                    plt.setp(ax.get_xticklabels(), rotation=30, ha="right")
                    ax.grid(True, which="major", color="0.88", linewidth=0.6)
                    ax.set_axisbelow(True)
                    ax.set_facecolor("white")
                    ax.legend(loc="best", fontsize=10, frameon=True, framealpha=0.9, edgecolor="0.8",
                              ncol=2, handlelength=2.6, borderpad=0.4, columnspacing=1.2)
                    if surgeSeries:
                        # The surge panel shares the time axis; the dates go under it instead
                        timeLimits = ax.get_xlim()
                        surgeAx.sharex(ax)
                        ax.tick_params(labelbottom=False)
                        surgeAx.axhline(0.0, color="0.55", linewidth=0.8)
                        surgeRows = []
                        for label, times, residual in surgeSeries:
                            color = "C3" if label == "NOAA STOFS" else "C0"
                            name = "STOFS" if label == "NOAA STOFS" else label
                            surgeAx.plot(times, residual, color=color, linewidth=lineWidth, label=name + " − NOAA tide")
                            peakIndex = int(np.nanargmax(residual))
                            surgeAx.plot(times[peakIndex], residual[peakIndex], "o", color=color, markersize=7,
                                         markeredgecolor="white", zorder=5)
                            surgeRows.append((label, color, float(residual[peakIndex]), times[peakIndex]))
                            surgeCsvRows.append([stationName, stationId, label, float(residual[peakIndex]),
                                                 times[peakIndex]])
                        surgeAx.set_ylabel("Surge (m)", fontsize=12)
                        surgeAx.tick_params(labelsize=10)
                        surgeAx.xaxis.set_major_locator(mdates.DayLocator(tz=timezone.utc))
                        surgeAx.xaxis.set_major_formatter(plt.FuncFormatter(
                            lambda value, position: (lambda d: f"{d:%b} {d.day}")(mdates.num2date(value, tz=timezone.utc))))
                        plt.setp(surgeAx.get_xticklabels(), rotation=30, ha="right")
                        surgeAx.grid(True, which="major", color="0.88", linewidth=0.6)
                        surgeAx.set_axisbelow(True)
                        surgeAx.legend(loc="best", fontsize=10, frameon=True, framealpha=0.9, edgecolor="0.8", ncol=2)
                        surgeAx.set_xlim(timeLimits)  # no padding: the same span as the panel above
                        drawSurgeTable(surgeTableAx, surgeRows)
                    if statisticsRows:
                        tableRows = []
                        for (label, times, values, style), color, stats in zip(modelSeries, seriesColors, seriesStatistics):
                            if stats is not None:
                                tableRows.append((label, color, stats))
                                statisticsCsvRows.append([stationName, stationId, label, stats["n"], stats["bias"],
                                                          stats["mae"], stats["rmse"], stats["r"]])
                        drawStatisticsTable(statisticsAx, tableRows, self.obsLabelFor(index))
                    fig.savefig(graph_directory + stationName + '_water.png', dpi=200, facecolor="white", bbox_inches='tight', pad_inches=0.05)
                    plt.close()
                # (the separate "<station>_station_water.png" graph of the observed water level alone was
                #  removed: the observations are already on the <station>_water.png graph)
        if statisticsCsvRows:
            # The same numbers as the tables under the station plots, all stations in one file
            import csv
            with open(graph_directory + "water_statistics.csv", "w", newline="") as statisticsFile:
                writer = csv.writer(statisticsFile)
                unit, factor = ("ft", FEET_PER_METER) if imperial() else ("m", 1.0)
                writer.writerow(["station", "station_id", "model", "n", "bias_" + unit, "mae_" + unit, "rmse_" + unit, "r"])
                for row in statisticsCsvRows:
                    writer.writerow(row[:4] + [f"{value * factor:.4f}" for value in row[4:7]] + [f"{row[7]:.4f}"])
        if surgeCsvRows:
            # The highest surge of each model at each station, as in the tables under the plots
            import csv
            with open(graph_directory + "surge_peaks.csv", "w", newline="") as surgeFile:
                writer = csv.writer(surgeFile)
                unit, factor = ("ft", FEET_PER_METER) if imperial() else ("m", 1.0)
                writer.writerow(["station", "station_id", "model", "highest_surge_" + unit, "time_utc"])
                for station, stationId, label, peak, peakTime in surgeCsvRows:
                    writer.writerow([station, stationId, label, f"{peak * factor:.4f}", f"{peakTime:%Y-%m-%d %H:%M}"])
        if waterSeriesCsvRows:
            # The water levels drawn on each <station>_water.png (model runs, STOFS, observed, predicted
            # tide), one row per value, all stations in one file
            import csv
            def timeText(t):
                if hasattr(t, "strftime"):
                    return t.strftime("%Y-%m-%d %H:%M:%S")
                return str(np.datetime_as_string(np.datetime64(t, "s"))).replace("T", " ")
            with open(graph_directory + "water_timeseries.csv", "w", newline="") as seriesFile:
                writer = csv.writer(seriesFile)
                unit, factor = ("ft", FEET_PER_METER) if imperial() else ("m", 1.0)
                writer.writerow(["station", "station_id", "series", "time_utc", "water_level_" + unit])
                for station, stationId, label, t, value in waterSeriesCsvRows:
                    value = float(value)
                    writer.writerow([station, stationId, label, timeText(t),
                                     f"{value * factor:.4f}" if np.isfinite(value) else ""])
#         No loop because no timeseries
        if(len(self.datapointsElevation) > 0):
            fig, ax = plt.subplots(figsize=(16,13))
#             print(len(self.assetLabels), len(self.datapointsElevation))
            ax.scatter(self.assetLabels, self.datapointsElevation, label="Mesh")
            if(self.assetExists):
                ax.scatter(self.assetLabels, self.assetDatapointsElevation, label="Asset")
#                     ax.plot(self.tideDatapointsPredictionTimes[index], self.tideDatapointsPredictionWaters[index], label="Prediction")
            ax.legend(loc="upper left")
            plt.title("Asset Elevation vs. Mesh Elevation", fontsize=18)
            plt.xlabel("asset name")
            plt.xticks(fontsize=8, rotation=45, ha='right')
            plt.yticks(fontsize=14)
            plt.ylabel("elevation (meters)", fontsize=14)
            plt.savefig(graph_directory + "elevation.png")
            plt.close()
        for index in range(numberOfEtaDatapoints):
            if(len(self.datapointsEta) > 0):
                fig, ax = plt.subplots(figsize=(16,9))
                ax.plot(self.etaTimes, self.datapointsEta[index], label="Forecast")
                if(self.tideExists):
                    ax.plot(self.tideDatapointsTimes[index], self.tideDatapointsWaters[index], label="Station")
                    ax.plot(self.tideDatapointsPredictionTimes[index], self.tideDatapointsPredictionWaters[index], label="Prediction")
                ax.legend(loc="upper left")
                stationName = self.tideLabels[index]
                plt.title(stationName + " station eta elevation")
                plt.xlabel("Hours since " + self.etaStartDate.strftime(self.DATE_FORMAT))
                plt.ylabel("eta (meters)")
                plt.savefig(graph_directory + stationName + '_eta.png')
                plt.close()
        for index in range(numberOfWaveDatapoints):
            if(self.wavesExists):
                if(len(self.datapointsSWH[index]) > 0):
                    fig, ax = plt.subplots(figsize=(16,9))
                    ax.scatter(self.waveTimes, self.datapointsSWH[index], marker=".", label=r"$H_s$")
                    if(self.buoyExists):
                        ax.scatter(self.buoyDatapointsTimes[index], self.buoyDatapointsSWH[index], label="Obs")
                    ax.legend(loc="lower right")
                    stationName = self.buoyLabels[index]
                    plt.title(stationName + " significant wave height", fontsize=24)
#                     plt.xlabel("Hours since " + self.waveStartDate.strftime(self.DATE_FORMAT))
                    ax.format_xdata = mdates.DateFormatter('%d')
                    plt.ylabel("SWH (meters)")
                    plt.savefig(graph_directory + stationName + '_wave_swh.png')
                    plt.close()
                if(len(self.datapointsMWD[index]) > 0):
                    fig, ax = plt.subplots()
                    ax.scatter(self.waveTimes, self.datapointsMWD[index], marker=".", label="Forecast")
                    if(self.buoyExists):
                        ax.scatter(self.buoyDatapointsTimes[index], self.buoyDatapointsMWD[index], label="Buoy")
                    ax.legend(loc="lower right")
                    stationName = self.buoyLabels[index]
                    plt.title(stationName + " station mean wave direction", fontsize=24)
#                     plt.xlabel("Hours since " + self.waveStartDate.strftime(self.DATE_FORMAT))
                    ax.format_xdata = mdates.DateFormatter('%d')
                    plt.ylabel("MWD (degrees)")
                    plt.savefig(graph_directory + stationName + '_wave_mwd.png')
                    plt.close()
                if(len(self.datapointsMWP[index]) > 0):
                    fig, ax = plt.subplots()
                    ax.scatter(self.waveTimes, self.datapointsMWP[index], marker=".", label="Forecast")
                    if(self.buoyExists):
                        ax.scatter(self.buoyDatapointsTimes[index], self.buoyDatapointsMWP[index], label="Buoy")
                    ax.legend(loc="lower right")
                    stationName = self.buoyLabels[index]
                    plt.title(stationName + " station mean wave period", fontsize=24)
#                     plt.xlabel("Hours since " + self.waveStartDate.strftime(self.DATE_FORMAT))
                    ax.format_xdata = mdates.DateFormatter('%d')
                    plt.ylabel("MWP (seconds)")
                    plt.savefig(graph_directory + stationName + '_wave_mwp.png')
                    plt.close()
                if(len(self.datapointsPWP[index]) > 0):
                    fig, ax = plt.subplots(figsize=(16,9))
                    ax.scatter(self.waveTimes, self.datapointsPWP[index], marker=".", label=r"$T_p$")
                    if(self.buoyExists):
                        ax.scatter(self.buoyDatapointsTimes[index], self.buoyDatapointsPWP[index], label="Obs")
                    ax.legend(loc="lower right")
                    stationName = self.buoyLabels[index]
                    plt.title(stationName + " peak wave period", fontsize=24)
#                     plt.xlabel("Hours since " + self.waveStartDate.strftime(self.DATE_FORMAT))
                    ax.format_xdata = mdates.DateFormatter('%d')
                    plt.ylabel("PWP (seconds)")
                    plt.savefig(graph_directory + stationName + '_wave_pwp.png')
                    plt.close()
                if(len(self.datapointsRADMag[index]) > 0):
                    fig, ax = plt.subplots()
                    ax.scatter(self.waveTimes, self.datapointsRADMag[index], marker=".", label="Forecast")
                    ax.legend(loc="lower right")
                    stationName = self.buoyLabels[index]
                    plt.title(stationName + " station radiation stress magnitude", fontsize=24)
                    plt.xlabel("Hours since " + self.waveStartDate.strftime(self.DATE_FORMAT))
                    plt.ylabel("Rad Stress Magitude (1/m^2s^2)")
                    plt.savefig(graph_directory + stationName + '_wave_radstress_mag.png')
                    plt.close()
                if(len(self.datapointsRADDir[index]) > 0):
                    fig, ax = plt.subplots()
                    ax.scatter(self.waveTimes, self.datapointsRADDir[index], marker=".", label="Forecast")
                    ax.legend(loc="lower right")
                    stationName = self.buoyLabels[index]
                    plt.title(stationName + " station radiation stress direction", fontsize=24)
                    plt.xlabel("Hours since " + self.waveStartDate.strftime(self.DATE_FORMAT))
                    plt.ylabel("Rad stress direction (degrees)")
                    plt.savefig(graph_directory + stationName + '_wave_radstress_dir.png')
                    plt.close()
                    
# Graph wave parameters on the same graph for comparison
#     swh graph
        if self.wavesExists:
            fig_swh, ax_swh = plt.subplots(figsize=(12, 8))
            for index in range(numberOfWaveDatapoints):
                if len(self.datapointsSWH[index]) > 0:
                    if(not np.isnan(np.min(self.datapointsSWH[index]))):
                        ax_swh.scatter(self.waveTimes, self.datapointsSWH[index], 
                                       marker=".", label=f"Forecast {self.buoyLabels[index]}")
                        if self.buoyExists:
                            ax_swh.scatter(self.buoyDatapointsTimes[index], self.buoyDatapointsSWH[index], 
                                           label=f"Buoy {self.buoyLabels[index]}")
    
            ax_swh.legend(loc="lower right", ncol=2, bbox_to_anchor=(1, 0))
            ax_swh.set_title("Significant Wave Height Across All Stations")
            ax_swh.format_xdata = mdates.DateFormatter('%d')
            ax_swh.set_ylabel("SWH (meters)")
            ax_swh.set_xlabel("Date")
            plt.tight_layout()
            plt.savefig(graph_directory + 'all_stations_wave_swh.png')
            plt.close(fig_swh)
        # MWP Graph
        if self.wavesExists and any(len(values) > 0 for values in self.datapointsMWP):   # only with --wavemwp
            fig_mwp, ax_mwp = plt.subplots(figsize=(12, 8))
            for index in range(numberOfWaveDatapoints):
                if len(self.datapointsMWP[index]) > 0:
                    if(not np.isnan(np.min(self.datapointsMWP[index]))):
                        ax_mwp.scatter(self.waveTimes, self.datapointsMWP[index], 
                                       marker=".", label=f"Forecast {self.buoyLabels[index]}")
                        if self.buoyExists:
                            ax_mwp.scatter(self.buoyDatapointsTimes[index], self.buoyDatapointsMWP[index], 
                                           label=f"Buoy {self.buoyLabels[index]}")
    
            ax_mwp.legend(loc="lower right", ncol=2, bbox_to_anchor=(1, 0))
            ax_mwp.set_title("Mean Wave Period Across All Stations")
            ax_mwp.format_xdata = mdates.DateFormatter('%d')
            ax_mwp.set_ylabel("MWP (seconds)")
            ax_mwp.set_xlabel("Date")
            plt.tight_layout()
            plt.savefig(graph_directory + 'all_stations_wave_mwp.png')
            plt.close(fig_mwp)

        # PWP Graph
        if self.wavesExists and any(len(values) > 0 for values in self.datapointsPWP):   # only with --wavepwp
            fig_pwp, ax_pwp = plt.subplots(figsize=(12, 8))
            for index in range(numberOfWaveDatapoints):
                if len(self.datapointsPWP[index]) > 0:
                    if(not np.isnan(np.min(self.datapointsPWP[index]))):
                        ax_pwp.scatter(self.waveTimes, self.datapointsPWP[index], 
                                       marker=".", label=f"Forecast {self.buoyLabels[index]}")
                        if self.buoyExists:
                            ax_pwp.scatter(self.buoyDatapointsTimes[index], self.buoyDatapointsPWP[index], 
                                           label=f"Buoy {self.buoyLabels[index]}")
    
            ax_pwp.legend(loc="lower right", ncol=2, bbox_to_anchor=(1, 0))
            ax_pwp.set_title("Peak Wave Period Across All Stations")
            ax_pwp.format_xdata = mdates.DateFormatter('%d')
            ax_pwp.set_ylabel("PWP (seconds)")
            ax_pwp.set_xlabel("Date")
            plt.tight_layout()
            plt.savefig(graph_directory + 'all_stations_wave_pwp.png')
            plt.close(fig_pwp)
            
#           Plot mwp and pwp together
        if self.wavesExists and any(len(values) > 0 for values in self.datapointsMWP + self.datapointsPWP):
            fig, ax = plt.subplots(figsize=(12, 8))
    
            for index in range(numberOfWaveDatapoints):
                if len(self.datapointsMWP[index]) > 0 and not np.isnan(np.min(self.datapointsMWP[index])):
                    ax.scatter(self.waveTimes, self.datapointsMWP[index], 
                               marker=".", color='b', label=f"MWP Forecast {self.buoyLabels[index]}")
                    if self.buoyExists:
                        ax.scatter(self.buoyDatapointsTimes[index], self.buoyDatapointsMWP[index], 
                                   marker="x", color='b', label=f"MWP Buoy {self.buoyLabels[index]}")

                if len(self.datapointsPWP[index]) > 0 and not np.isnan(np.min(self.datapointsPWP[index])):
                    ax.scatter(self.waveTimes, self.datapointsPWP[index], 
                               marker=".", color='r', label=f"PWP Forecast {self.buoyLabels[index]}")
                    if self.buoyExists:
                        ax.scatter(self.buoyDatapointsTimes[index], self.buoyDatapointsPWP[index], 
                                   marker="x", color='r', label=f"PWP Buoy {self.buoyLabels[index]}")

            ax.legend(loc="upper left", ncol=2, bbox_to_anchor=(1, 1))
            ax.set_title("MWP and PWP Across All Stations")
            ax.format_xdata = mdates.DateFormatter('%d')
            ax.set_ylabel("Wave Period (seconds)")
            ax.set_xlabel("Date")
    
            fig.tight_layout()
            fig.savefig(graph_directory + 'all_stations_wave_mwp_pwp.png')
            plt.close(fig)
            
#         Graph water values on top of each other
        # (the all_stations_water.png graph of every station on one axis was removed; the values are in
        #  water_timeseries.csv)

        
#         Graph values generated by GetRunup step
        if(len(self.datapointsRunup) > 0):
            for index in range(numberOfRunupDatapoints):
            
                fig, ax = plt.subplots(figsize=(16,9))
#                 ax.plot(self.runupTimes, self.datapointsRunup[index], label="runup")
                ax.plot(self.runupTimes, self.datapointsRunup[index], label="Stockdon Runup Distance")
#                 ax.plot(self.runupTimes, self.datapointsRunupStockdonNoSetup[index], label="Stockdon No Setup 1.1(S/2)")
#                 ax.plot(self.runupTimes, self.datapointsRunupStockdonLow[index], label="Stockdon Low")

                ax.legend(loc="upper left")
                ax.format_xdata = mdates.DateFormatter('%d')
                plt.xticks(fontsize=12)
                plt.yticks(fontsize=12)
                stationName = self.runupLabels[index]
                maxRunupDistance = lengthText(max(self.datapointsRunup[index]))
                plt.title(self.titlePrefix + stationName + " station runup distance max: " + maxRunupDistance, fontsize=18)
#                 plt.xlabel("Start: " + self.waterStartDate.strftime(self.DATE_FORMAT), fontsize=14)
                plt.ylabel("runup distance along shore (meters)", fontsize=14)
                plt.savefig(graph_directory + stationName + '_runup_distance.png')
                plt.close()
#             Iterate through runup times to graph a map of the waterline
            
                fig, ax = plt.subplots(figsize=(16,9))
#                 ax.plot(self.runupTimes, self.datapointsRunup[index], label="runup")
#                 ax.plot(self.runupTimes, self.datapointsRunupHolmanHigh[index], label="1.1(setup + S)")
                ax.plot(self.runupTimes, self.datapointsRunupHolmanMid[index], label="1.1([setup + storm surge] + S/2) + [SWL]")
#                 ax.plot(self.runupTimes, self.datapointsRunupHolmanHigh[index], label="Holman High Tide ξ")
#                 ax.plot(self.runupTimes, self.datapointsRunupHolmanMid[index], label="Holman Mid Tide ξ")
#                 ax.plot(self.runupTimes, self.datapointsRunupHolmanLow[index], label="Holman Low Tide ξ")
                ax.plot(self.runupTimes, self.datapointsRunupStockdon[index], label="1.1(<η> + S/2) + [SWL]")
#                 ax.plot(self.runupTimes, self.datapointsRunupStockdonNoSetup[index], label="Stockdon Swash (S/2)")
#                 ax.plot(self.runupTimes, self.datapointsRunupStockdonLow[index], label="Stockdon Low")
#                 ax.plot(self.runupTimes, self.datapointsRunupAdcirc[index], label="[SWL + setup] + 1.1(S/2)")


                ax.legend(loc="upper left")
                ax.format_xdata = mdates.DateFormatter('%d')
                plt.xticks(fontsize=12)
                plt.yticks(fontsize=12)
                stationName = self.runupLabels[index]
                maxRunup = lengthText(max(self.datapointsRunupHolmanMid[index])) + ", " + lengthText(max(self.datapointsRunupStockdon[index]))
                plt.title(self.titlePrefix + stationName + " station runup (adcirc, stockdon): " + maxRunup, fontsize=18)
#                 plt.xlabel("Start: " + self.waterStartDate.strftime(self.DATE_FORMAT), fontsize=14)
                plt.ylabel("runup (meters)", fontsize=14)
                plt.savefig(graph_directory + stationName + '_runup.png')
                plt.close()
            
#               graph deepwater wave height
                fig, ax = plt.subplots(figsize=(16,9))

                ax.plot(self.runupTimes, self.datapointsRunupHolmanLow[index], label="Deepwater SWH")
#                 ax.plot(self.runupTimes, self.datapointsRunupStockdonNoSetup[index], label="Stockdon Swash (S/2)")
#                 ax.plot(self.runupTimes, self.datapointsRunupStockdonLow[index], label="Stockdon Low")
#                 ax.plot(self.runupTimes, self.datapointsRunupAdcirc[index], label="[SWL + setup] + 1.1(S/2)")


                ax.legend(loc="upper left")
                ax.format_xdata = mdates.DateFormatter('%d')
                plt.xticks(fontsize=12)
                plt.yticks(fontsize=12)
                stationName = self.runupLabels[index]
                maxSwh = lengthText(max(self.datapointsRunupHolmanLow[index]))
                plt.title(self.titlePrefix + stationName + " station deepwater SWH max: " + maxSwh, fontsize=18)
#                 plt.xlabel("Start: " + self.waterStartDate.strftime(self.DATE_FORMAT), fontsize=14)
                plt.ylabel("Deepwater SWH (meters)", fontsize=14)
                plt.savefig(graph_directory + stationName + '_deepwater_swh.png')
                plt.close()
                
#                 Graph setup
                fig, ax = plt.subplots(figsize=(16,9))
#                 ax.plot(self.runupTimes, self.datapointsRunup[index], label="runup")
#                 ax.plot(self.runupTimes, self.datapointsSetupHolmanHigh[index], label="Holman High Tide ξ")
#                 ax.plot(self.runupTimes, self.datapointsSetupHolmanMid[index], label="Holman Mid Tide ξ")
#                 ax.plot(self.runupTimes, self.datapointsSetupHolmanLow[index], label="Holman Low Tide ξ")
                ax.plot(self.runupTimes, self.datapointsSetupStockdon[index], label=r"Stockdon $\langle\eta\rangle$")
#                 ax.plot(self.runupTimes, self.datapointsSetupAdcirc[index], label="ADCIRC+SWAN setup+storm surge")
                ax.plot(self.runupTimes, self.datapointsSetupStockdonLow[index], label=r"SWAN $\eta_{setup}$")
#                 ax.plot(self.runupTimes, self.datapointsRunupHolmanHigh[index], label="ADCIRC+SWAN storm surge")


                ax.legend(loc="upper left")
                ax.format_xdata = mdates.DateFormatter('%d')
                stationName = self.runupLabels[index]
                maxSetup = lengthText(max(self.datapointsSetupStockdonLow[index])) + ", " + lengthText(max(self.datapointsSetupStockdon[index]))
                plt.title(self.titlePrefix + stationName + " station setup max (SWAN, Stockdon): " + maxSetup, fontsize=24)
#                 plt.xlabel("Start: " + self.waterStartDate.strftime(self.DATE_FORMAT), fontsize=14)
                plt.ylabel("setup (meters)")
                plt.savefig(graph_directory + stationName + '_setup.png')
                plt.close()
                
#                 Graph swash
                fig, ax = plt.subplots(figsize=(16,9))
#                 ax.plot(self.runupTimes, self.datapointsRunup[index], label="runup")
#                 ax.plot(self.runupTimes, self.datapointsSwashHolmanHigh[index], label="Holman High Tide ξ")
#                 ax.plot(self.runupTimes, self.datapointsSwashHolmanMid[index], label="Holman Mid Tide ξ")
#                 ax.plot(self.runupTimes, self.datapointsSwashHolmanLow[index], label="Holman Low Tide ξ")
                ax.plot(self.runupTimes, self.datapointsSwashStockdonIncident[index], label="Stockdon Incident βf√(HₒLₒ)")
                ax.plot(self.runupTimes, self.datapointsSwashStockdonInfragravity[index], label="Stockdon Infragravity √(HₒLₒ)")
#                 ax.plot(self.runupTimes, self.datapointsSwashStockdonLow[index], label="Stockdon Low")
                ax.legend(loc="upper left")
                ax.format_xdata = mdates.DateFormatter('%d')
                plt.xticks(fontsize=12)
                plt.yticks(fontsize=12)
                stationName = self.runupLabels[index]
                maxSwash = lengthText(max(self.datapointsSwashStockdonIncident[index])) + ", " + lengthText(max(self.datapointsSwashStockdonInfragravity[index]))
                plt.title(self.titlePrefix + stationName + " station swash max (inc, ig): " + maxSwash, fontsize=18)
#                 plt.xlabel("Start: " + self.waterStartDate.strftime(self.DATE_FORMAT), fontsize=14)
                plt.ylabel("swash (meters)", fontsize=14)
                plt.savefig(graph_directory + stationName + '_swash.png')
                plt.close()
                        
#                 Graph incident swash
                fig, ax = plt.subplots(figsize=(16,9))
#                 ax.plot(self.runupTimes, self.datapointsRunup[index], label="runup")
                ax.plot(self.runupTimes, self.datapointsSwashHolmanIncident[index], label="Holman Incident ξ")
                ax.plot(self.runupTimes, self.datapointsSwashStockdonIncident[index], label="Stockdon Incident βf√(HₒLₒ)")
#                 ax.plot(self.runupTimes, self.datapointsSwashStockdonLow[index], label="Stockdon Low")
                ax.legend(loc="upper left")
                ax.format_xdata = mdates.DateFormatter('%d')
                plt.xticks(fontsize=12)
                plt.yticks(fontsize=12)
                stationName = self.runupLabels[index]
                maxIncidentSwash = lengthText(max(self.datapointsSwashStockdonIncident[index]))
                plt.title(self.titlePrefix + stationName + " station incident (<3min) swash max: " + maxIncidentSwash, fontsize=18)
#                 plt.xlabel("Start: " + self.waterStartDate.strftime(self.DATE_FORMAT), fontsize=14)
                plt.ylabel("swash (meters)", fontsize=14)
                plt.savefig(graph_directory + stationName + '_incident_swash.png')
                plt.close()
                
#                 Graph infragravity swash
                fig, ax = plt.subplots(figsize=(16,9))
                ax.plot(self.runupTimes, self.datapointsSwashHolmanInfragravity[index], label="Holman Infragravity ξ")
                ax.plot(self.runupTimes, self.datapointsSwashStockdonInfragravity[index], label="Stockdon Infragravity √(HₒLₒ)")
#                 ax.plot(self.runupTimes, self.datapointsSwashStockdonLow[index], label="Stockdon Low")
                ax.legend(loc="upper left")
                ax.format_xdata = mdates.DateFormatter('%d')
                plt.xticks(fontsize=12)
                plt.yticks(fontsize=12)
                stationName = self.runupLabels[index]
                maxInfragravitySwash = lengthText(max(self.datapointsSwashStockdonInfragravity[index]))
                plt.title(self.titlePrefix + stationName + " station infragravity (>3 min) swash max: " + maxInfragravitySwash, fontsize=18)
#                 plt.xlabel("Start: " + self.waterStartDate.strftime(self.DATE_FORMAT), fontsize=14)
                plt.ylabel("swash (meters)", fontsize=14)
                plt.savefig(graph_directory + stationName + '_infragravity_swash.png')
                plt.close()
            
                
#                 Graph water_swash
                if(len(self.datapointsWaters) > 0 and False):
                    # Assuming self.findMatchingIndices is defined as per your earlier request
                    datapointsWaterRunupIndices = self.findMatchingIndices(self.tideLabels, self.runupLabels[index][0:9])
#                     print("Finding Water stations corresponding to runup station")
#                     print("Searching for water labels with string: ", self.runupLabels[index][0:9])
#                     print("Found indices count:", len(datapointsWaterRunupIndices))
                    for datapointsWaterRunupIndex in datapointsWaterRunupIndices:
                        
                        fig, ax = plt.subplots(figsize=(16, 9))
                        
                        # Plot the water elevation time series
                        ax.plot(self.waterTimes, self.datapointsWaters[datapointsWaterRunupIndex], label=r"$\eta$", color='blue', linewidth=2)
                        
                        # Calculate total swash: sqrt(S_incident^2 + S_infragravity^2)
                        total_swash = np.sqrt(np.array(self.datapointsSwashStockdonIncident[index])**2 + 
                                              np.array(self.datapointsSwashStockdonInfragravity[index])**2)
                        
                        # Define the upper and lower bounds for the swash area
                        lower_bound = self.datapointsWaters[datapointsWaterRunupIndex] - 0.5 * total_swash
                        upper_bound = self.datapointsWaters[datapointsWaterRunupIndex] + 0.5 * total_swash
                        
                        # Fill the area between upper and lower bounds to highlight swash extent
                        ax.fill_between(self.waterTimes, lower_bound, upper_bound, color='lightblue', alpha=0.4, label="Swash Extent")
                        
                        # Add dotted lines for maximum and minimum extents
                        ax.plot(self.waterTimes, upper_bound, '--', color='red', label="+S/2", linewidth=1.5)
                        ax.plot(self.waterTimes, lower_bound, '--', color='green', label="-S/2", linewidth=1.5)
                        
                        # Calculate the maximum elevation including the swash
                        max_water_elevation = max(self.datapointsWaters[datapointsWaterRunupIndex])
                        max_swash_upper = max(upper_bound)
                        maxElevation = lengthText(max_water_elevation) + ", " + lengthText(max_swash_upper)
                        
                        # Customize the plot
                        ax.legend(loc="upper left")
                        ax.format_xdata = mdates.DateFormatter('%d')
                        stationName = self.tideLabels[datapointsWaterRunupIndex]
#                         print("stationName of corresponding water station: ", stationName)
                        plt.title(self.titlePrefix + stationName + " station elevation max (water, swash): " + maxElevation, fontsize=18)
                        plt.xlabel("Start: " + self.waterStartDate.strftime(self.DATE_FORMAT))
                        plt.ylabel("elevation (meters)")
                        
                        # Adjust layout to prevent label cutoff
                        plt.tight_layout()
                        
                        # Save and close the plot
                        plt.savefig(graph_directory + stationName + '_water_swash.png', dpi=300)
                        plt.close()
           
       
#               Graph wavelength
                fig, ax = plt.subplots(figsize=(16,9))
                ax.plot(self.runupTimes, self.datapointsWavelength[index])
#                 ax.legend(loc="upper left")
                ax.format_xdata = mdates.DateFormatter('%d')
                plt.xticks(fontsize=12)
                plt.yticks(fontsize=12)
                stationName = self.runupLabels[index]
                maxWavelength = lengthText(max(self.datapointsWavelength[index]))
                plt.title(self.titlePrefix + stationName + " station wavelength max: " + maxWavelength, fontsize=18)
#                 plt.xlabel("Start: " + self.waterStartDate.strftime(self.DATE_FORMAT), fontsize=14)
                plt.ylabel("wavelength (meters)", fontsize=14)
                plt.savefig(graph_directory + stationName + '_wavelength.png')
                plt.close()
                
#                 Graph steepness
                fig, ax = plt.subplots(figsize=(16,9))
                ax.plot(self.runupTimes, self.datapointsSteepness[index])
#                 ax.legend(loc="upper left")
                ax.format_xdata = mdates.DateFormatter('%d')
                plt.xticks(fontsize=12)
                plt.yticks(fontsize=12)
                stationName = self.runupLabels[index]
                maxSteepness = str(round(max(self.datapointsSteepness[index]), 2))
                plt.title(self.titlePrefix + stationName + " station steepness max: " + maxSteepness, fontsize=18)
#                 plt.xlabel("Start: " + self.waterStartDate.strftime(self.DATE_FORMAT), fontsize=14)
                plt.ylabel("wave steepness (H₀/L₀)", fontsize=14)
                plt.savefig(graph_directory + stationName + '_steepness.png')
                plt.close()
                
#                 Graph iribarren number
                fig, ax = plt.subplots(figsize=(16,9))
                ax.plot(self.runupTimes, self.datapointsIribarren[index])
                ax.set_ylim([0, 2])
#                 ax.legend(loc="upper left")
                ax.format_xdata = mdates.DateFormatter('%d')
                plt.xticks(fontsize=12)
                plt.yticks(fontsize=12)
                stationName = self.runupLabels[index]
                maxIribarren = str(round(max(self.datapointsIribarren[index]), 2))
                plt.title(self.titlePrefix + stationName + " station iribarren max: " + maxIribarren, fontsize=18)
#                 plt.xlabel("Start: " + self.waterStartDate.strftime(self.DATE_FORMAT), fontsize=14)
                plt.ylabel("iribarren number", fontsize=14)
                plt.savefig(graph_directory + stationName + '_iribarren.png')
                plt.close()
                
#                 Graph average slope
                fig, ax = plt.subplots(figsize=(16,9))
                ax.plot(self.runupTimes, self.runupAverageSlopes[index])
                ax.set_ylim([0, 0.1])
#                 ax.legend(loc="upper left")
                ax.format_xdata = mdates.DateFormatter('%d')
                plt.xticks(fontsize=12)
                plt.yticks(fontsize=12)
                stationName = self.runupLabels[index]
                maxAverageSlope = str(round(max(self.runupAverageSlopes[index]), 2))
                plt.title(self.titlePrefix + stationName + " station average slope (waterline to surf) max: " + maxAverageSlope, fontsize=18)
#                 plt.xlabel("Start: " + self.waterStartDate.strftime(self.DATE_FORMAT), fontsize=14)
                plt.ylabel("average slope", fontsize=14)
                plt.savefig(graph_directory + stationName + '_slope.png')
                plt.close()


            # Combined runup plots for all transects
            fig, axes = plt.subplots(5, 1, figsize=(16, 20), sharex=True)
            for transect in range(1, 6):
                ax = axes[transect - 1]
                dune_heights = []
                unique_heights = set()
    
                for index in range(numberOfRunupDatapoints):
                    stationName = self.runupLabels[index]
                    if str(transect) in stationName[0:stationName.index(" ")]:
    #                     print("found label", self.runupLabels[index])
    #                     print("runup values", self.datapointsRunupHolmanMid[index])
                        dune_heights = self.datapointsDuneHeights[index]
                        ax.plot(self.runupTimes, self.datapointsRunupHolmanMid[index], label=stationName)
                        unique_heights.update(dune_heights)
    
                # Plot horizontal lines for each unique dune height
                for height in unique_heights:
                    if(transect >= 5):
                        ax.axhline(y=height, linestyle='--', color='red', label=f'Runup Height {height:.2f}m' if height == list(unique_heights)[0] else None)
                    else:
                        ax.axhline(y=height, linestyle='--', color='grey', label=f'Runup Height {height:.2f}m' if height == list(unique_heights)[0] else None)
    
                ax.legend(loc="upper left", fontsize=10)
                ax.format_xdata = mdates.DateFormatter('%d')
                ax.tick_params(axis='both', labelsize=12)
                ax.set_ylabel("Runup (meters)", fontsize=12)
                ax.set_title(f"{self.titlePrefix}Napatree{transect} Runup", fontsize=14)
    
            plt.tight_layout()
            plt.savefig(graph_directory + 'Napatree_all_runup.png')
            plt.close()
    
            # Combined deepwater significant wave height (H_0) plots for all transects
            fig, axes = plt.subplots(5, 1, figsize=(16, 20), sharex=True)
            for transect in range(1, 6):
                ax = axes[transect - 1]
    
                for index in range(numberOfRunupDatapoints):
                    stationName = self.runupLabels[index]
                    if str(transect) in stationName[0:stationName.index(" ")]:
                        ax.plot(self.runupTimes, self.datapointsRunupHolmanLow[index], label=stationName)
    
                ax.legend(loc="upper left", fontsize=10)
                ax.format_xdata = mdates.DateFormatter('%d')
                ax.tick_params(axis='both', labelsize=12)
                ax.set_ylabel(r"$H_0$ (meters)", fontsize=12)
                ax.set_title(f"{self.titlePrefix}Napatree{transect} Deepwater SWH", fontsize=14)
    
    #         plt.xlabel("Day", fontsize=14)
            plt.tight_layout()
            plt.savefig(graph_directory + 'Napatree_all_deepwater_swh.png')
            plt.close()
    
            # Combined significant wave height (H_s) plots for all transects
            fig, axes = plt.subplots(5, 1, figsize=(16, 20), sharex=True)
            for transect in range(1, 6):
                ax = axes[transect - 1]
    
                for index in range(numberOfRunupDatapoints):
                    stationName = self.runupLabels[index]
                    if str(transect) in stationName[0:stationName.index(" ")]:  # Match deepline indices
                        swhIndex = self.buoyLabels.index(stationName)
                        ax.plot(self.runupTimes, self.datapointsSWH[swhIndex], label=stationName)
    
                ax.legend(loc="upper left", fontsize=10)
                ax.format_xdata = mdates.DateFormatter('%d')
                ax.tick_params(axis='both', labelsize=12)
                ax.set_ylabel(r"$H_s$ (meters)", fontsize=12)
                ax.set_title(f"{self.titlePrefix}Napatree{transect} SWH", fontsize=14)
    
    #         plt.xlabel("Day", fontsize=14)
            plt.tight_layout()
            plt.savefig(graph_directory + 'Napatree_all_swh.png')
            plt.close()
    
            # Combined elevation, max SWH, and max deepwater SWH plots for all transects
            fig, axes = plt.subplots(5, 1, figsize=(16, 20), sharex=True)
            for transect in range(1, 6):
                ax = axes[transect - 1]
                ax2 = ax.twinx()  # Second y-axis for elevation
    
                deeplineDistances = []
                deeplineElevations = []
                deeplineSWH = []
                deeplineDeepwaterSWH = []
    
                for index in range(numberOfRunupDatapoints):
                    stationName = self.runupLabels[index]
                    if str(transect) in stationName[0:stationName.index(" ")]:
                        swhIndex = self.buoyLabels.index(stationName)
                        deeplineSWH.append(np.max(self.datapointsSWH[swhIndex]))
                        elevationIndex = self.assetLabels.index(stationName)
                        deeplineElevations.append(self.datapointsElevation[elevationIndex])
                        deeplineDeepwaterSWH.append(np.max(self.datapointsRunupHolmanLow[index]))
                        # Extract distance from name (e.g., "1000m" -> 1000)
                        distance_str = stationName[stationName.rindex(" ") + 1:-1]
                        deeplineDistances.append(int(distance_str))
    
                # Plot SWH and deepwater SWH on primary y-axis
                ax.plot(deeplineDistances, deeplineSWH, label="Max SWH", color='blue')
                ax.plot(deeplineDistances, deeplineDeepwaterSWH, label="Max Deepwater SWH", color='green')
                # Plot elevation on secondary y-axis
                ax2.plot(deeplineDistances, deeplineElevations, label="Elevation", color='red', linestyle="--")
    
                # Customize axes
                ax.set_ylabel("SWH (meters)", fontsize=12, color='blue')
                ax2.set_ylabel("Elevation (meters)", fontsize=12, color='red')
                ax.tick_params(axis='y', labelcolor='blue', labelsize=12)
                ax2.tick_params(axis='y', labelcolor='red', labelsize=12)
                ax.tick_params(axis='x', labelsize=12)
                ax.set_title(f"{self.titlePrefix}Napatree{transect} Deepline Metrics", fontsize=14)
    
                # Combine legends
                if(transect == 1):
                    lines1, labels1 = ax.get_legend_handles_labels()
                    lines2, labels2 = ax2.get_legend_handles_labels()
                    ax.legend(lines1 + lines2, labels1 + labels2, loc="upper right", fontsize=10)
    
            plt.xlabel("Distance (meters)", fontsize=14)
            plt.tight_layout()
            plt.savefig(graph_directory + 'Napatree_all_deepline_metrics.png')
            plt.close()

# 
# # Graph all runup
# 
#         fig, ax = plt.subplots(figsize=(16,9))
#         duneHeights = []
#         for index in range(numberOfRunupDatapoints):
# 
#             stationName = self.runupLabels[index]
#             if("1" in stationName[0:stationName.index(" ")]):
#                 duneHeights = self.datapointsDuneHeights[index]
#                 ax.plot(self.runupTimes, self.datapointsRunupHolmanMid[index], label=stationName)
# 
#         ax.plot(self.runupTimes, duneHeights, label="Dune Height")
#         ax.legend(loc="upper left")
#         ax.format_xdata = mdates.DateFormatter('%d')
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + "Napatree1 all runup: ", fontsize=18)
# #                 plt.xlabel("Start: " + self.waterStartDate.strftime(self.DATE_FORMAT), fontsize=14)
#         plt.tight_layout()
#         plt.ylabel("Runup (meters)", fontsize=14)
#         plt.savefig(graph_directory + 'Napatree1_all_runup.png')
#         plt.close()
#         
#         fig, ax = plt.subplots(figsize=(16,9))
#         duneHeights = []
#         for index in range(numberOfRunupDatapoints):
# 
#             stationName = self.runupLabels[index]
#             if("2" in stationName[0:stationName.index(" ")]):
#                 duneHeights = self.datapointsDuneHeights[index]
#                 ax.plot(self.runupTimes, self.datapointsRunupHolmanMid[index], label=stationName)
# 
#         ax.plot(self.runupTimes, duneHeights, label="Dune Height")
#         ax.legend(loc="upper left")
#         ax.format_xdata = mdates.DateFormatter('%d')
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + "Napatree2 all runup: ", fontsize=18)
# #                 plt.xlabel("Start: " + self.waterStartDate.strftime(self.DATE_FORMAT), fontsize=14)
#         plt.tight_layout()
#         plt.ylabel("Runup (meters)", fontsize=14)
#         plt.savefig(graph_directory + 'Napatree2_all_runup.png')
#         plt.close()
#         
#         fig, ax = plt.subplots(figsize=(16,9))
#         duneHeights = []
#         for index in range(numberOfRunupDatapoints):
# 
#             stationName = self.runupLabels[index]
#             if("3" in stationName[0:stationName.index(" ")]):
#                 duneHeights = self.datapointsDuneHeights[index]
#                 ax.plot(self.runupTimes, self.datapointsRunupHolmanMid[index], label=stationName)
# 
#         ax.plot(self.runupTimes, duneHeights, label="Dune Height")
#         ax.legend(loc="upper left")
#         ax.format_xdata = mdates.DateFormatter('%d')
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + "Napatree3 all runup: ", fontsize=18)
# #                 plt.xlabel("Start: " + self.waterStartDate.strftime(self.DATE_FORMAT), fontsize=14)
#         plt.tight_layout()
#         plt.ylabel("Runup (meters)", fontsize=14)
#         plt.savefig(graph_directory + 'Napatree3_all_runup.png')
#         plt.close()
#         
#         fig, ax = plt.subplots(figsize=(16,9))
#         duneHeights = []
#         for index in range(numberOfRunupDatapoints):
# 
#             stationName = self.runupLabels[index]
#             if("4" in stationName[0:stationName.index(" ")]):
#                 duneHeights = self.datapointsDuneHeights[index]
#                 ax.plot(self.runupTimes, self.datapointsRunupHolmanMid[index], label=stationName)
# 
#         ax.plot(self.runupTimes, duneHeights, label="Dune Height")
#         ax.legend(loc="upper left")
#         ax.format_xdata = mdates.DateFormatter('%d')
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + "Napatree4 all runup: ", fontsize=18)
# #                 plt.xlabel("Start: " + self.waterStartDate.strftime(self.DATE_FORMAT), fontsize=14)
#         plt.tight_layout()
#         plt.ylabel("Runup (meters)", fontsize=14)
#         plt.savefig(graph_directory + 'Napatree4_all_runup.png')
#         plt.close()
#         
#         fig, ax = plt.subplots(figsize=(16,9))
#         duneHeights = []
#         for index in range(numberOfRunupDatapoints):
# 
#             stationName = self.runupLabels[index]
#             if("5" in stationName[0:stationName.index(" ")]):
#                 duneHeights = self.datapointsDuneHeights[index]
#                 ax.plot(self.runupTimes, self.datapointsRunupHolmanMid[index], label=stationName)
# 
#         ax.plot(self.runupTimes, duneHeights, label="Dune Height")
#         ax.legend(loc="upper left")
#         ax.format_xdata = mdates.DateFormatter('%d')
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + "Napatree5 all runup: ", fontsize=18)
# #                 plt.xlabel("Start: " + self.waterStartDate.strftime(self.DATE_FORMAT), fontsize=14)
#         plt.tight_layout()
#         plt.ylabel("Runup (meters)", fontsize=14)
#         plt.savefig(graph_directory + 'Napatree5_all_runup.png')
#         plt.close()
# #         
#     #               graph all deepwater swh                
#         fig, ax = plt.subplots(figsize=(16,9))
#         for index in range(numberOfRunupDatapoints):
# 
#             stationName = self.runupLabels[index]
#             if("1" in stationName[0:stationName.index(" ")]):
#                 ax.plot(self.runupTimes, self.datapointsRunupHolmanLow[index], label=stationName)
#         #                 ax.plot(self.runupTimes, self.datapointsRunupStockdonNoSetup[index], label="Stockdon Swash (S/2)")
#         #                 ax.plot(self.runupTimes, self.datapointsRunupStockdonLow[index], label="Stockdon Low")
#         #                 ax.plot(self.runupTimes, self.datapointsRunupAdcirc[index], label="[SWL + setup] + 1.1(S/2)")
# 
# 
#         ax.legend(loc="upper left")
#         ax.format_xdata = mdates.DateFormatter('%d')
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + r"Napatree1 deepwater significant wave height $H_0$: ", fontsize=18)
# #                 plt.xlabel("Start: " + self.waterStartDate.strftime(self.DATE_FORMAT), fontsize=14)
#         plt.tight_layout()
#         plt.ylabel(r"$H_0$ (meters)", fontsize=14)
#         plt.savefig(graph_directory + 'Napatree1_all_deepwater_swh.png')
#         plt.close()
# # #         
#         fig, ax = plt.subplots(figsize=(16,9))
#         for index in range(numberOfRunupDatapoints):
#             stationName = self.runupLabels[index]
#             if("1" in stationName[0:stationName.index(" ")] and stationName[-1] == "m"):
#                 swhIndex = self.buoyLabels.index(stationName)
#                 ax.plot(self.runupTimes, self.datapointsSWH[swhIndex], label=stationName)
#                 
#         ax.legend(loc="upper left")
#         ax.format_xdata = mdates.DateFormatter('%d')
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + r"Napatree1 significant wave height $H_s$: ", fontsize=18)
# #                 plt.xlabel("Start: " + self.waterStartDate.strftime(self.DATE_FORMAT), fontsize=14)
#         plt.tight_layout()
#         plt.ylabel(r"$H_s$ (meters)", fontsize=14)
#         plt.savefig(graph_directory + 'Napatree1_all_swh.png')
#         plt.close()
# 
#         deeplineDistances = []
#         deeplineElevations = []
#         deeplineSWH = []
#         deeplineDeepwaterSWH = []
#         for index in range(numberOfRunupDatapoints):
#             stationName = self.runupLabels[index]
#             if("1" in stationName[0:stationName.index(" ")]):
#                 swhIndex = self.buoyLabels.index(stationName)
#                 deeplineSWH.append(np.max(self.datapointsSWH[swhIndex]))
#                 elevationIndex = self.assetLabels.index(stationName)
#                 deeplineElevations.append(self.datapointsElevation[elevationIndex])
#                 deeplineDeepwaterSWH.append(np.max(self.datapointsRunupHolmanLow[index]))
#                 
#                 deeplineDistances.append(int(stationName[stationName.rindex(" ") + 1:len(stationName) - 1]))
# 
# 
#         fig, ax = plt.subplots(figsize=(16,9))
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + "Napatree1 Deepline Elevation: ", fontsize=18)
#         ax.plot(deeplineDistances, deeplineElevations)
#         plt.xlabel("Distance", fontsize=14)
#         plt.ylabel("Elevation (meters)", fontsize=14)
#         plt.tight_layout()
#         plt.savefig(graph_directory + 'Napatree1_all_elevations.png')
#         plt.close()
#         
#         fig, ax = plt.subplots(figsize=(16,9))
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + "Napatree1 Deepline SWH: ", fontsize=18)
#         ax.plot(deeplineDistances, deeplineSWH)
#         plt.xlabel("Distance", fontsize=14)
#         plt.ylabel("SWH (meters)", fontsize=14)
#         plt.tight_layout()
#         plt.savefig(graph_directory + 'Napatree1_max_swh.png')
#         plt.close()
#         
#         fig, ax = plt.subplots(figsize=(16,9))
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + "Napatree1 Deepline Deepwater SWH: ", fontsize=18)
#         ax.plot(deeplineDistances, deeplineDeepwaterSWH)
#         plt.xlabel("Distance", fontsize=14)
#         plt.ylabel("Deepwater SWH (meters)", fontsize=14)
#         plt.tight_layout()
#         plt.savefig(graph_directory + 'Napatree1_max_deepwater_swh.png')
#         plt.close()

                
    #               graph all deepwater swh                
#         fig, ax = plt.subplots(figsize=(16,9))
#         for index in range(numberOfRunupDatapoints):
# 
#             stationName = self.runupLabels[index]
#             if("2" in stationName[0:stationName.index(" ")]):
#                 ax.plot(self.runupTimes, self.datapointsRunupHolmanLow[index], label=stationName)
#         #                 ax.plot(self.runupTimes, self.datapointsRunupStockdonNoSetup[index], label="Stockdon Swash (S/2)")
#         #                 ax.plot(self.runupTimes, self.datapointsRunupStockdonLow[index], label="Stockdon Low")
#         #                 ax.plot(self.runupTimes, self.datapointsRunupAdcirc[index], label="[SWL + setup] + 1.1(S/2)")
# 
# 
#         ax.legend(loc="upper left")
#         ax.format_xdata = mdates.DateFormatter('%d')
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + "Napatree2 all deepwater SWH: ", fontsize=18)
# #                 plt.xlabel("Start: " + self.waterStartDate.strftime(self.DATE_FORMAT), fontsize=14)
#         plt.tight_layout()
#         plt.ylabel("Deepwater SWH (meters)", fontsize=14)
#         plt.savefig(graph_directory + 'Napatree2_all_deepwater_swh.png')
#         plt.close()
        
#         deeplineDistances = []
#         deeplineElevations = []
#         deeplineSWH = []
#         deeplineDeepwaterSWH = []
#         for index in range(numberOfRunupDatapoints):
#             stationName = self.runupLabels[index]
#             if("2" in stationName[0:stationName.index(" ")] and stationName[-1] == "m"):
#                 swhIndex = self.buoyLabels.index(stationName)
#                 deeplineSWH.append(np.max(self.datapointsSWH[swhIndex]))
#                 elevationIndex = self.assetLabels.index(stationName)
#                 deeplineElevations.append(self.datapointsElevation[elevationIndex])
#                 deeplineDeepwaterSWH.append(np.max(self.datapointsRunupHolmanLow[index]))
#                 
#                 deeplineDistances.append(int(stationName[stationName.rindex(" ") + 1:len(stationName) - 1]))
# 
# 
#         fig, ax = plt.subplots(figsize=(16,9))
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + "Napatree2 Deepline Elevation: ", fontsize=18)
#         ax.plot(deeplineDistances, deeplineElevations)
#         plt.xlabel("Distance", fontsize=14)
#         plt.ylabel("Elevation (meters)", fontsize=14)
#         plt.tight_layout()
#         plt.savefig(graph_directory + 'Napatree2_all_elevations.png')
#         plt.close()
        
#         fig, ax = plt.subplots(figsize=(16,9))
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + "Napatree2 Deepline SWH: ", fontsize=18)
#         ax.plot(deeplineDistances, deeplineSWH)
#         plt.xlabel("Distance", fontsize=14)
#         plt.ylabel("SWH (meters)", fontsize=14)
#         plt.tight_layout()
#         plt.savefig(graph_directory + 'Napatree2_max_swh.png')
#         plt.close()
#         
#         fig, ax = plt.subplots(figsize=(16,9))
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + "Napatree2 Deepline Deepwater SWH: ", fontsize=18)
#         ax.plot(deeplineDistances, deeplineDeepwaterSWH)
#         plt.xlabel("Distance", fontsize=14)
#         plt.ylabel("Deepwater SWH (meters)", fontsize=14)
#         plt.tight_layout()
#         plt.savefig(graph_directory + 'Napatree2_max_deepwater_swh.png')
#         plt.close()

    #               graph all deepwater swh                
#         fig, ax = plt.subplots(figsize=(16,9))
#         for index in range(numberOfRunupDatapoints):
# 
#             stationName = self.runupLabels[index]
#             if("3" in stationName[0:stationName.index(" ")]):
#                 ax.plot(self.runupTimes, self.datapointsRunupHolmanLow[index], label=stationName)
#         #                 ax.plot(self.runupTimes, self.datapointsRunupStockdonNoSetup[index], label="Stockdon Swash (S/2)")
#         #                 ax.plot(self.runupTimes, self.datapointsRunupStockdonLow[index], label="Stockdon Low")
#         #                 ax.plot(self.runupTimes, self.datapointsRunupAdcirc[index], label="[SWL + setup] + 1.1(S/2)")
# 
# 
#         ax.legend(loc="upper left")
#         ax.format_xdata = mdates.DateFormatter('%d')
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + "Napatree3 all deepwater SWH: ", fontsize=18)
# #                 plt.xlabel("Start: " + self.waterStartDate.strftime(self.DATE_FORMAT), fontsize=14)
#         plt.tight_layout()
#         plt.ylabel("Deepwater SWH (meters)", fontsize=14)
#         plt.savefig(graph_directory + 'Napatree3_all_deepwater_swh.png')
#         plt.close()
#         
#         deeplineDistances = []
#         deeplineElevations = []
#         deeplineSWH = []
#         deeplineDeepwaterSWH = []
#         for index in range(numberOfRunupDatapoints):
#             stationName = self.runupLabels[index]
#             if("3" in stationName[0:stationName.index(" ")] and stationName[-1] == "m"):
#                 swhIndex = self.buoyLabels.index(stationName)
#                 deeplineSWH.append(np.max(self.datapointsSWH[swhIndex]))
#                 elevationIndex = self.assetLabels.index(stationName)
#                 deeplineElevations.append(self.datapointsElevation[elevationIndex])
#                 deeplineDeepwaterSWH.append(np.max(self.datapointsRunupHolmanLow[index]))
#                 
#                 deeplineDistances.append(int(stationName[stationName.rindex(" ") + 1:len(stationName) - 1]))
# 
# 
#         fig, ax = plt.subplots(figsize=(16,9))
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + "Napatree3 Deepline Elevation: ", fontsize=18)
#         ax.plot(deeplineDistances, deeplineElevations)
#         plt.xlabel("Distance", fontsize=14)
#         plt.ylabel("Elevation (meters)", fontsize=14)
#         plt.tight_layout()
#         plt.savefig(graph_directory + 'Napatree3_all_elevations.png')
#         plt.close()
#         
#         fig, ax = plt.subplots(figsize=(16,9))
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + "Napatree3 Deepline SWH: ", fontsize=18)
#         ax.plot(deeplineDistances, deeplineSWH)
#         plt.xlabel("Distance", fontsize=14)
#         plt.ylabel("SWH (meters)", fontsize=14)
#         plt.tight_layout()
#         plt.savefig(graph_directory + 'Napatree3_max_swh.png')
#         plt.close()
#         
#         fig, ax = plt.subplots(figsize=(16,9))
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + "Napatree3 Deepline Deepwater SWH: ", fontsize=18)
#         ax.plot(deeplineDistances, deeplineDeepwaterSWH)
#         plt.xlabel("Distance", fontsize=14)
#         plt.ylabel("Deepwater SWH (meters)", fontsize=14)
#         plt.tight_layout()
#         plt.savefig(graph_directory + 'Napatree3_max_deepwater_swh.png')
#         plt.close()


    #               graph all deepwater swh                
#         fig, ax = plt.subplots(figsize=(16,9))
#         for index in range(numberOfRunupDatapoints):
# 
#             stationName = self.runupLabels[index]
#             if("4" in stationName[0:stationName.index(" ")]):
#                 ax.plot(self.runupTimes, self.datapointsRunupHolmanLow[index], label=stationName)
#         #                 ax.plot(self.runupTimes, self.datapointsRunupStockdonNoSetup[index], label="Stockdon Swash (S/2)")
#         #                 ax.plot(self.runupTimes, self.datapointsRunupStockdonLow[index], label="Stockdon Low")
#         #                 ax.plot(self.runupTimes, self.datapointsRunupAdcirc[index], label="[SWL + setup] + 1.1(S/2)")
# 
# 
#         ax.legend(loc="upper left")
#         ax.format_xdata = mdates.DateFormatter('%d')
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + "Napatree4 all deepwater SWH: ", fontsize=18)
# #                 plt.xlabel("Start: " + self.waterStartDate.strftime(self.DATE_FORMAT), fontsize=14)
#         plt.tight_layout()
#         plt.ylabel("Deepwater SWH (meters)", fontsize=14)
#         plt.savefig(graph_directory + 'Napatree4_all_deepwater_swh.png')
#         plt.close()
        
#         deeplineDistances = []
#         deeplineElevations = []
#         deeplineSWH = []
#         deeplineDeepwaterSWH = []
#         for index in range(numberOfRunupDatapoints):
#             stationName = self.runupLabels[index]
#             if("4" in stationName[0:stationName.index(" ")] and stationName[-1] == "m"):
#                 swhIndex = self.buoyLabels.index(stationName)
#                 deeplineSWH.append(np.max(self.datapointsSWH[swhIndex]))
#                 elevationIndex = self.assetLabels.index(stationName)
#                 deeplineElevations.append(self.datapointsElevation[elevationIndex])
#                 deeplineDeepwaterSWH.append(np.max(self.datapointsRunupHolmanLow[index]))
#                 
#                 deeplineDistances.append(int(stationName[stationName.rindex(" ") + 1:len(stationName) - 1]))
# 
# 
#         fig, ax = plt.subplots(figsize=(16,9))
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + "Napatree4 Deepline Elevation: ", fontsize=18)
#         ax.plot(deeplineDistances, deeplineElevations)
#         plt.xlabel("Distance", fontsize=14)
#         plt.ylabel("Elevation (meters)", fontsize=14)
#         plt.tight_layout()
#         plt.savefig(graph_directory + 'Napatree4_all_elevations.png')
#         plt.close()
#         
#         fig, ax = plt.subplots(figsize=(16,9))
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + "Napatree4 Deepline SWH: ", fontsize=18)
#         ax.plot(deeplineDistances, deeplineSWH)
#         plt.xlabel("Distance", fontsize=14)
#         plt.ylabel("SWH (meters)", fontsize=14)
#         plt.tight_layout()
#         plt.savefig(graph_directory + 'Napatree4_max_swh.png')
#         plt.close()
#         
#         fig, ax = plt.subplots(figsize=(16,9))
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + "Napatree4 Deepline Deepwater SWH: ", fontsize=18)
#         ax.plot(deeplineDistances, deeplineDeepwaterSWH)
#         plt.xlabel("Distance", fontsize=14)
#         plt.ylabel("Deepwater SWH (meters)", fontsize=14)
#         plt.tight_layout()
#         plt.savefig(graph_directory + 'Napatree4_max_deepwater_swh.png')
#         plt.close()

    #               graph all deepwater swh                
#         fig, ax = plt.subplots(figsize=(16,9))
#         for index in range(numberOfRunupDatapoints):
# 
#             stationName = self.runupLabels[index]
#             if("5" in stationName[0:stationName.index(" ")]):
#                 ax.plot(self.runupTimes, self.datapointsRunupHolmanLow[index], label=stationName)
#         #                 ax.plot(self.runupTimes, self.datapointsRunupStockdonNoSetup[index], label="Stockdon Swash (S/2)")
#         #                 ax.plot(self.runupTimes, self.datapointsRunupStockdonLow[index], label="Stockdon Low")
#         #                 ax.plot(self.runupTimes, self.datapointsRunupAdcirc[index], label="[SWL + setup] + 1.1(S/2)")
# 
# 
#         ax.legend(loc="upper left")
#         ax.format_xdata = mdates.DateFormatter('%d')
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + "Napatree5 all deepwater SWH: ", fontsize=18)
# #                 plt.xlabel("Start: " + self.waterStartDate.strftime(self.DATE_FORMAT), fontsize=14)
#         plt.tight_layout()
#         plt.ylabel("Deepwater SWH (meters)", fontsize=14)
#         plt.savefig(graph_directory + 'Napatree5_all_deepwater_swh.png')
#         plt.close()
#         
#         deeplineDistances = []
#         deeplineElevations = []
#         deeplineSWH = []
#         deeplineDeepwaterSWH = []
#         for index in range(numberOfRunupDatapoints):
#             stationName = self.runupLabels[index]
#             if("5" in stationName[0:stationName.index(" ")] and stationName[-1] == "m"):
#                 swhIndex = self.buoyLabels.index(stationName)
#                 deeplineSWH.append(np.max(self.datapointsSWH[swhIndex]))
#                 elevationIndex = self.assetLabels.index(stationName)
#                 deeplineElevations.append(self.datapointsElevation[elevationIndex])
#                 deeplineDeepwaterSWH.append(np.max(self.datapointsRunupHolmanLow[index]))
#                 
#                 deeplineDistances.append(int(stationName[stationName.rindex(" ") + 1:len(stationName) - 1]))
# 
# 
#         fig, ax = plt.subplots(figsize=(16,9))
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + "Napatree5 Deepline Elevation: ", fontsize=18)
#         ax.plot(deeplineDistances, deeplineElevations)
#         plt.xlabel("Distance", fontsize=14)
#         plt.ylabel("Elevation (meters)", fontsize=14)
#         plt.tight_layout()
#         plt.savefig(graph_directory + 'Napatree5_all_elevations.png')
#         plt.close()
#         
#         fig, ax = plt.subplots(figsize=(16,9))
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + "Napatree5 Deepline SWH: ", fontsize=18)
#         ax.plot(deeplineDistances, deeplineSWH)
#         plt.xlabel("Distance", fontsize=14)
#         plt.ylabel("SWH (meters)", fontsize=14)
#         plt.tight_layout()
#         plt.savefig(graph_directory + 'Napatree5_max_swh.png')
#         plt.close()
#         
#         fig, ax = plt.subplots(figsize=(16,9))
#         plt.xticks(fontsize=12)
#         plt.yticks(fontsize=12)
#         plt.title(self.titlePrefix + "Napatree5 Deepline Deepwater SWH: ", fontsize=18)
#         ax.plot(deeplineDistances, deeplineDeepwaterSWH)
#         plt.xlabel("Distance", fontsize=14)
#         plt.ylabel("Deepwater SWH (meters)", fontsize=14)
#         plt.tight_layout()
#         plt.savefig(graph_directory + 'Napatree5_max_deepwater_swh.png')
#         plt.close()

                
#         if(len(self.runupTimes) > 0):
#             vmin = -1
#             vminSwath = 0
# #             vmax = math.ceil(self.maxWater)
#             vmax = 5
# #             vmax = 20
#             levels = 100
#             levelBoundaries = np.linspace(vmin, vmax, levels + 1)
#             levelBoundariesSwath = np.linspace(vminSwath, vmax, levels + 1)
# #             waterTriangulation = Triangulation(self.mapWaterPointsLongitudes, self.mapWaterPointsLatitudes, triangles=self.mapWaterTriangles, mask=self.mapWaterMaskedTriangles)
#             for index in range(len(self.runupTimes)):
#                 fig, ax = plt.subplots(figsize=(9,9))
#     #             print(self.endWavePointsLongitudes)
#     #             print(self.endWavePointsLatitudes)
#     #             print(self.endSWH)
#                 plt.imshow(img, extent=self.backgroundAxis, alpha=0.6, aspect=aspectRatio, zorder=2)
#                 
# #                 Plot points
#                 if(self.meshExists):
#                     ax.scatter(self.assetLongitudes, self.assetLatitudes, label="Assets", zorder=3, alpha=0.7, marker=".", s=40, color="black")
#                     
#                 if(self.runupExists):
#                     for runupIndex, runupLabel in enumerate(self.runupLabels):
#                         self.plotExtendedLines(ax, runupIndex, index, runupLabel)
# #                         print("datapointsWaterlineLongitudes", type(self.datapointsWaterlineLongitudes[runupIndex][index]))
# #                         ax.plot(self.datapointsWaterlineLongitudes[runupIndex][index], self.datapointsWaterlineLatitudes[runupIndex][index], label=runupLabel, zorder=3, alpha=0.7, marker=".", color="green")
# #                         ax.plot(self.datapointsRunupLongitudes[runupIndex][index], self.datapointsRunupLatitudes[runupIndex][index], label=runupLabel, zorder=3, alpha=0.7, marker=".", color="red")
# 
# #               Todo: Fix triangulation errors
# #                 contourset = ax.tripcolor(self.mapWaterPointsLongitudes, self.mapWaterPointsLatitudes, self.mapWaters[index], shading='gouraud', cmap="jet", vmin=vmin, vmax=vmax, zorder=1)
#                 plt.axis(plotAxis)
#                 plt.title(self.titlePrefix + "Runup Waterline")
#                 plt.xlabel(self.runupTimes[index])
#     #             plt.gca().invert_yaxis()
# 
#                 plt.savefig(graph_directory + 'map_runup_' + str(index) + '.png')
#                 plt.close()
#                 gc.collect()
#             with imageio.get_writer(graph_directory + 'runup.gif', mode='I') as writer:
#                 for index in range(len(self.runupTimes)):
#                     filename = "map_runup_" + str(index) + ".png"
#                     image = imageio.imread(graph_directory + filename)
#                     writer.append_data(image)
#                 for index in range(len(self.runupTimes)):
#                     filename = "map_runup_" + str(index) + ".png"
#                     os.remove(graph_directory + filename)
#             plt.close()
#             gc.collect()

