# legacy/

Files the live pipeline no longer uses, kept for reference. Nothing in run.sh,
richamp_scale_and_subset_post_init.scr or the Python it calls reads from this folder.
Moved here on 2026-12-11 with `git mv`, so `git log --follow <file>` still shows each file's history.

| Folder | What is in it |
|---|---|
| matlab/ | The old MATLAB post-processing (Plot_Eonly_asgs.m, subset_fort63_richamp.m, plot_max_inundation.m, ...) and RTF_RI.txt. Replaced by Grapher.py and tools/subset_fort63_richamp.py. |
| runup_fun_spectrum/ | Runup, FUNWAVE and wave-spectrum research code, track readers, MapGenerator.py, and station sets no code uses (ASSET, FLORIDA). |
| old_scripts/ | The 2023 ASGS setup README and an old email about the MATLAB scripts, get_metget_data.py (has a syntax error at line 358, never runs), the earlier richamp_scale_and_subset.sh/.scr job, the notify job, small shell helpers and old notes and inputs. |
| backups/ | Working copies and leftovers: Grapher_current_working.py, Grapher_runup_reference.py, the .scr_original, an editor swap file, two test scripts, Pipfile (the cluster uses the floodwater conda env), debug.dat. |
| run_outputs/ | Outputs of past runs that were committed: Station2-5Data.txt and ObsWater/Dec232023/. |
| examples/ | Example inputs: an NHC best track (.btk), an NHC forecast (.fcst) and track.richamp.txt. |

Kept in the top folder on purpose, because the pipeline or a tool still reads them:
- diag_parm.nml: windgfdl reads it from the repo folder (the job runs `cd $POSTHOME`).
- CO-OPS_*_met.csv: OBS_STATIONS.json names them; each run downloads into them and falls back to them.
- NAPATREE_*, RUNUP_*, WINNAPAUG, HAWAII and MIDWEST station sets: options in generateGraphs.py, GetRunup.py and localGenerator.sh.
- owi2wind.py and OceanweatherTo306.py: used by gdas/.
- MAP_BACKGROUND_BOUNDS.txt: used by tools/pc_dashboard/wind_video.py.
