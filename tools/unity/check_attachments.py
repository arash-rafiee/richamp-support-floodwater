#!/usr/bin/env python3
"""Pick the files to attach to the "RICHAMP Check Graphs" email; print one path per line.

    python3 check_attachments.py CHECK_GRAPHS_DIR

Attached one by one (they open straight from the email, and gmail_slurm_relay.gs saves them
side by side in one Google Drive folder):
    every *_water.png (water level and surge at each station), every *_wind.png (station wind
    figure: speed, direction, barbs, wind rose), closest_points.png (station map),
    RICHAMP_max_inundation.png, surge_peaks.csv, water_statistics.csv and water_timeseries.csv
    (the water levels on the station graphs)
Everything else (e.g. the older _wind_speed and _wind_direction graphs, graph_run.log) stays only
in CHECK_GRAPHS_DIR on Unity. If the email would pass MAX_MB, the wind figures are left out first.
"""
import os
import sys

MAX_MB = 15          # whole email, before base64 (~ x1.37 on the wire); keep it small for Proofpoint
FILES = ("RICHAMP_max_inundation.png", "closest_points.png", "surge_peaks.csv", "water_statistics.csv",
         "water_timeseries.csv")


def main(graphs_dir):
    files = sorted(f for f in os.listdir(graphs_dir) if os.path.isfile(os.path.join(graphs_dir, f)))
    water = [f for f in files if f.endswith("_water.png") or (f.startswith("all_stations") and f.endswith(".png"))]
    wind = [f for f in files if f.endswith("_wind.png")]
    other = [f for f in files if f in FILES]
    picked = water + other + wind
    size = lambda names: sum(os.path.getsize(os.path.join(graphs_dir, f)) for f in names)
    if size(picked) > MAX_MB * 1e6:
        picked = water + other
        print(f"check_attachments: wind figures left out (email would pass {MAX_MB} MB)", file=sys.stderr)
    print(f"check_attachments: {len(picked)} files, {size(picked) / 1e6:.1f} MB", file=sys.stderr)
    print("\n".join(os.path.join(graphs_dir, f) for f in picked))


if __name__ == "__main__":
    if len(sys.argv) not in (2, 3):     # a second argument (old work dir) is accepted and ignored
        sys.exit(__doc__)
    main(sys.argv[1])
