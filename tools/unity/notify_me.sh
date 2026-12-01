#!/bin/bash
# Send a short email notification from Unity through Slurm's own mailer.
#
# Unity login nodes have no mail/sendmail, but Slurm can email job events.
# This submits a 1-minute do-nothing job whose name is your message; when it
# ends, jobs@unity.rc.umass.edu emails "Job unity.<id>: Ended" with your
# message in the "Name:" row of the body (verified 2026-11-30).
#
# Usage:  notify_me.sh "ADCIRC run finished" [email]
# Chain after another job:  notify_me.sh "Run done" "" --dependency=afterany:<jobid>

MSG=${1:-"Unity notification"}
TO=${2:-arash_rafiee@uri.edu}
[ -z "$TO" ] && TO=arash_rafiee@uri.edu
shift $(( $# < 2 ? $# : 2 ))

sbatch --job-name="$MSG" \
       --mail-type=END --mail-user="$TO" \
       --partition=uri-cpu --time=00:01:00 --ntasks=1 --mem=100M \
       --output=/dev/null "$@" \
       --wrap="true"
