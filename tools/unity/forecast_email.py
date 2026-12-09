#!/usr/bin/env python3
"""Print the "Forecast Complete" email for a run: subject on the first line, body after it.

Subject: CHAMP Forecast Complete <GFS|NHC> <Forecast|Advisory> MM/DD-HHz
    GFS_20261123_18Z                          -> CHAMP Forecast Complete GFS Forecast 11/23-18z
    NHC_20260725_Advisory03, cycle 2026072512 -> CHAMP Forecast Complete NHC Advisory 07/25-12z
    ..._V02                                   -> ... (rerun 2)
The NHC folder name has no hour, so it comes from CYCLE (YYYYMMDDHH, the run.properties
forecastValidStart); without it the subject has the date only. Anything else is used as it is.
The body names the run in words (describe). The same wording is used by gmail_slurm_relay.gs
(subjectLine, describeRun); change both together.

SURGE and WIND are the impact texts from forecast_summary.py; given, the body lists them under
"Top-level impacts".

Usage: python3 forecast_email.py RUN_NAME RUN_DIR [CYCLE [SURGE [WIND]]]
"""
import re
import sys
from datetime import datetime

SIGNATURE = "Sincerely,\nArash Rafiee"


def describe(run_name):
    """(subject words, body words) for a run folder name."""
    rerun = ""
    m = re.search(r"_V(\d+)$", run_name)
    if m:
        rerun, run_name = f" (rerun {int(m.group(1))})", run_name[:m.start()]
    m = re.fullmatch(r"NHC_(\d{8})_Advisory(\w+)", run_name)
    if m:
        d = datetime.strptime(m.group(1), "%Y%m%d")
        return (f"NHC Advisory {m.group(2)} {d:%B} {d.day} {d.year}{rerun}",
                f"the NHC Advisory {m.group(2)} forecast of {d:%B} {d.day}, {d.year}{rerun}")
    m = re.fullmatch(r"([A-Z]+)_(\d{8})_(\d{2})Z", run_name)
    if m and m.group(1) != "RUN":
        d = datetime.strptime(m.group(2), "%Y%m%d")
        return (f"{d:%B} {d.day} {d.year} {m.group(3)}Z {m.group(1)} Cycle{rerun}",
                f"the {d:%B} {d.day}, {d.year}, {m.group(3)}Z {m.group(1)} cycle{rerun}")
    return run_name + rerun, f"run {run_name}{rerun}"


def subject_line(run_name, cycle=""):
    """CHAMP Forecast Complete <GFS|NHC> <Forecast|Advisory> MM/DD-HHz (see the module docstring)."""
    rerun = ""
    m = re.search(r"_V(\d+)$", run_name)
    if m:
        rerun, run_name = f" (rerun {int(m.group(1))})", run_name[:m.start()]
    cycle = re.sub(r"\D", "", cycle or "")
    m = re.fullmatch(r"NHC_(\d{8})_Advisory\w+", run_name)
    if m:
        day = cycle[:8] if len(cycle) >= 8 else m.group(1)
        hour = f"-{cycle[8:10]}z" if len(cycle) >= 10 else ""
        return f"CHAMP Forecast Complete NHC Advisory {day[4:6]}/{day[6:8]}{hour}{rerun}"
    m = re.fullmatch(r"([A-Z]+)_(\d{8})_(\d{2})Z", run_name)
    if m and m.group(1) != "RUN":
        day = m.group(2)
        return f"CHAMP Forecast Complete {m.group(1)} Forecast {day[4:6]}/{day[6:8]}-{m.group(3)}z{rerun}"
    return f"CHAMP Forecast Complete {run_name}{rerun}"


def impacts_block(surge="", wind=""):
    """The "Top-level impacts" lines (texts from forecast_summary.py); empty when there are none."""
    lines = []
    if surge:
        lines.append(f"- Peak surge: {surge} (highest ADCIRC surge at the NOAA tide gauges)")
    if wind:
        lines.append(f"- Maximum wind speed: {wind} (anywhere in the RICHAMP wind area)")
    return ("Top-level impacts:\n" + "\n".join(lines) + "\n\n") if lines else ""


def email(run_name, run_dir, cycle="", surge="", wind=""):
    _, body_words = describe(run_name)
    subject = subject_line(run_name, cycle)
    body = (f"Hello all,\n\n"
            f"The forecast results for {body_words} are ready. You can find the dashboard files "
            f"in the following directory on Unity:\n\n{run_dir}\n\n"
            f"{impacts_block(surge, wind)}{SIGNATURE}\n\n"
            f"(This message was sent automatically when the forecast finished.)")
    return subject, body


if __name__ == "__main__":
    if not 3 <= len(sys.argv) <= 6:
        sys.exit(__doc__)
    subject, body = email(*sys.argv[1:6])
    print(subject)
    print(body)
