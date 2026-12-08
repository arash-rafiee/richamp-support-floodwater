#!/usr/bin/env python3
"""Pick the files to attach to the "RICHAMP Check Graphs" email; print one path per line.

    python3 check_attachments.py CHECK_GRAPHS_DIR WORK_DIR

Attached one by one (so they open straight from the email):
    every *_water*.png (water level and surge at each station), all_stations*.png,
    RICHAMP_max_inundation.png, surge_peaks.csv and water_statistics.csv
Zipped together as WORK_DIR/wind_graphs.zip (gmail_slurm_relay.gs unpacks it on Google Drive):
    the other graphs (ADCIRC wind from fort.74 and the rest)
The zip is left out if the email would pass MAX_MB; everything stays in CHECK_GRAPHS_DIR on Unity.
"""
import os
import sys
import zipfile

MAX_MB = 15          # whole email, before base64 (~ x1.37 on the wire); keep it small for Proofpoint


def main(graphs_dir, work_dir):
    files = sorted(f for f in os.listdir(graphs_dir) if os.path.isfile(os.path.join(graphs_dir, f)))
    direct = [f for f in files
              if (f.endswith(".png") and ("_water" in f or f.startswith("all_stations")))
              or f in ("RICHAMP_max_inundation.png", "surge_peaks.csv", "water_statistics.csv")]
    rest = [f for f in files if f.endswith(".png") and f not in direct]
    paths = [os.path.join(graphs_dir, f) for f in direct]
    size = sum(os.path.getsize(p) for p in paths)
    if rest:
        os.makedirs(work_dir, exist_ok=True)
        zip_path = os.path.join(work_dir, "wind_graphs.zip")
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_STORED) as z:     # PNGs do not compress
            for f in rest:
                z.write(os.path.join(graphs_dir, f), f)
        if size + os.path.getsize(zip_path) <= MAX_MB * 1e6:
            paths.append(zip_path)
            size += os.path.getsize(zip_path)
        else:
            print(f"check_attachments: wind_graphs.zip left out (email would pass {MAX_MB} MB)", file=sys.stderr)
    print(f"check_attachments: {len(paths)} files, {size / 1e6:.1f} MB", file=sys.stderr)
    print("\n".join(paths))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
