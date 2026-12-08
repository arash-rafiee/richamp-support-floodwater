#!/usr/bin/env python3
"""Print the "RICHAMP Check Graphs" email for a run: subject on the first line, body after it.

Sent to the modeling team as soon as the check graphs (water level, surge and ADCIRC wind made
from the model output alone) are ready, while the dashboard files are still being made.
The graphs go as attachments; gmail_slurm_relay.gs (saveCheckGraphs) copies them to Google
Drive, into "RICHAMP Check Graphs/<run folder name>". It finds the folder name in the
"Run folder:" line below, so keep that line as it is.

Usage: python3 check_email.py RUN_NAME RUN_DIR
"""
import os
import sys

from forecast_email import SIGNATURE, describe


def email(run_name, run_dir):
    subject_words, body_words = describe(run_name)
    subject = f"RICHAMP Check Graphs - {subject_words}"
    body = (f"Hello,\n\n"
            f"The model run for {body_words} has finished. The check graphs (water level and surge "
            f"at the NOAA stations, and the ADCIRC wind when it is available) are attached. "
            f"The dashboard files are being made now; the \"Forecast Ready\" email follows when they "
            f"are done.\n\n"
            f"If the model does not look good, please reply so we can put the forecast On Hold.\n\n"
            f"Run folder: {run_dir}\n"
            f"Graphs on Unity: {os.path.join(run_dir, 'check_graphs')}\n\n"
            f"{SIGNATURE}\n\n"
            f"(This message was sent automatically when the model run finished.)")
    return subject, body


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    subject, body = email(sys.argv[1], sys.argv[2])
    print(subject)
    print(body)
