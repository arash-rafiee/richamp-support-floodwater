#!/usr/bin/env python3
"""Print the "RICHAMP Forecast Ready" email for a run: subject on the first line, body after it.

The run name is the folder name made by runFolderName.py:
    GFS_20261123_18Z            -> November 23 2026 18Z GFS Cycle
    NHC_20260725_Advisory03     -> NHC Advisory 03 July 25 2026
    ..._V02                     -> (rerun 2)
anything else is used as it is. The subject has no commas (plain words and a dash).
The same wording is used by gmail_slurm_relay.gs (describeRun); change both together.

Usage: python3 forecast_email.py RUN_NAME RUN_DIR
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


def email(run_name, run_dir):
    subject_words, body_words = describe(run_name)
    subject = f"RICHAMP Forecast Ready - {subject_words}"
    body = (f"Hello all,\n\n"
            f"The forecast results for {body_words} are ready. You can find the dashboard files "
            f"in the following directory on Unity:\n\n{run_dir}\n\n{SIGNATURE}\n\n"
            f"(This message was sent automatically when the forecast finished.)")
    return subject, body


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    subject, body = email(sys.argv[1], sys.argv[2])
    print(subject)
    print(body)
