#!/usr/bin/env python3
"""Print the two top-level impacts of a run for the "Forecast Complete" email (Email 3).

Line 1, peak surge: the highest ADCIRC surge (model water level minus NOAA predicted tide) at
        the NOAA tide gauges, from the check graphs' surge_peaks.csv
        e.g. "about 2.0 ft (0.61 m) at Conimicut Light, RI, 10/13 03:40 UTC"
Line 2, maximum wind: the highest wind speed anywhere in RICHAMP_wind.nc over the forecast
        e.g. "about 52 mph (23.1 m/s) at 41.32N 71.21W, 10/13 06:00 UTC"
A line is left empty when its file is missing or unreadable, so the email simply leaves it out.
The text has no ";" or '"' (it is put into the Slurm job comment, ";"-separated).

Usage: python3 forecast_summary.py SURGE_PEAKS_CSV RICHAMP_WIND_NC
"""
import csv
import sys
from datetime import datetime, timezone

M_TO_FT = 3.28084
MS_TO_MPH = 2.23694


def clean(text):
    return text.replace(";", ",").replace('"', "")


def peak_surge(path):
    try:
        with open(path, newline="") as f:
            rows = [r for r in csv.DictReader(f) if r.get("model") == "ADCIRC" and r.get("highest_surge_m")]
        if not rows:
            return ""
        top = max(rows, key=lambda r: float(r["highest_surge_m"]))
        metres = float(top["highest_surge_m"])
        when = datetime.strptime(top["time_utc"], "%Y-%m-%d %H:%M").strftime("%m/%d %H:%M")
        return clean(f"about {metres * M_TO_FT:.1f} ft ({metres:.2f} m) at {top['station']}, {when} UTC")
    except Exception as error:
        print("peak surge: " + repr(error), file=sys.stderr)
        return ""


def max_wind(path):
    try:
        import netCDF4
        import numpy as np
        with netCDF4.Dataset(path) as data:
            main = data.groups.get("Main", data)
            speed = main.variables["spd"]
            best, where = -1.0, None
            for step in range(speed.shape[0]):   # one hourly map at a time: the file is several GB
                field = np.ma.filled(speed[step].astype("float64"), np.nan)
                if np.all(np.isnan(field)):
                    continue
                index = np.nanargmax(field)
                if field.flat[index] > best:
                    best, where = float(field.flat[index]), (step, *np.unravel_index(index, field.shape))
            if where is None:
                return ""
            step, row, col = where
            lat, lon = float(main.variables["lat"][row]), float(main.variables["lon"][col])
            seconds = int(main.variables["time_unix"][step])
        when = datetime.fromtimestamp(seconds, timezone.utc).strftime("%m/%d %H:%M")
        place = f"{abs(lat):.2f}{'N' if lat >= 0 else 'S'} {abs(lon):.2f}{'W' if lon < 0 else 'E'}"
        return clean(f"about {best * MS_TO_MPH:.0f} mph ({best:.1f} m/s) at {place}, {when} UTC")
    except Exception as error:
        print("max wind: " + repr(error), file=sys.stderr)
        return ""


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    print(peak_surge(sys.argv[1]))
    print(max_wind(sys.argv[2]))
