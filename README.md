# richamp-support-floodwater

Post-processing for the RICHAMP real-time storm-surge forecasts (ADCIRC, Rhode Island mesh ricv1).
The forecasts run on Unity under The Water Institute's **Floodwater** system (ecflow). After each
forecast, Floodwater calls `run.sh` in this folder, which makes:

- **Check graphs** for the modeling team: water level and surge at the NOAA gauges (with observations,
  predicted tide, STOFS and NWS flood levels), the max inundation map, and wind at each station.
- **Dashboard files** for the RICHAMP dashboard: `RICHAMP_wind.nc`, `RICHAMP_rain.nc`,
  `RICHAMP_fort63.nc`, `RICHAMP_max_inundation.png`, `graphs/` and `properties/`.
- Two **emails**: one with the check graphs, one saying the dashboard files are ready.

> Unity runs this folder as it is. Files the pipeline uses must not be moved or renamed.

## How a forecast is processed

```
Floodwater (ecflow, forecast postprocessing task)
└─ run.sh                                    reads $POST_ENV (PostEnv.sh), waits for the job below
   └─ richamp_scale_and_subset_post_init.sh  sbatch the job script
      └─ richamp_scale_and_subset_post_init.scr   (Slurm job, runs in this folder)
         1. generateRunProperties.py        properties/run.properties (+ generateParametricInput.py for a track)
            runFolderName.py                run folder name, e.g. GFS_20261210_18Z
         2. generateGraphs.py  (check)      check graphs -> <run folder>/check_graphs, emailed
         3. windgfdl                        only for hurricane-track runs (reads diag_parm.nml)
            scale_and_subset.py             RICHAMP_wind.nc / RICHAMP_rain.nc (land roughness scaling)
         4. generateGraphs.py  (dashboard)  graphs/ and RICHAMP_max_inundation.png
         5. tools/subset_fort63_richamp.py  RICHAMP_fort63.nc
         6. cp everything to $RICHAMP_OUTDIR/<run folder>
         7. tools/unity/forecast_summary.py + forecast_email.py + send_mail.py   "files ready" email
```

Logs: `richamp_scale_and_subset_post_init.sh.log` in this folder, and the Slurm output.

## Files in the top folder

| Files | Used for |
|---|---|
| `run.sh`, `richamp_scale_and_subset_post_init.sh/.scr` | The entry point and the Slurm job above |
| `generateGraphs.py`, `Grapher.py`, `DiffGrapher.py`, `basemap.py` | All graphs and maps |
| `Reader.py`, `Dataset.py`, `Encoders.py`, `RunLog.py` | Reading model output, shared helpers |
| `GetBuoyWater.py`, `GetBuoyWaves.py`, `GetBuoyWind.py`, `GetObsElevation.py`, `GetObsRain.py`, `GetStofsWater.py`, `GetRunup.py` | Observations (NOAA CO-OPS, NDBC, NEST) and STOFS |
| `scale_and_subset.py`, `windgfdl`, `diag_parm.nml` | Wind and rain files for the dashboard |
| `generateRunProperties.py`, `generateParametricInput.py`, `generateParametricRain.py`, `runFolderName.py` | Run properties, storm track and parametric rain, run folder name |
| `NLCD_z0_RICHAMP_Reg_Grid.nc`, `gfs-roughness.nc` | Land and GFS roughness for the wind scaling |
| `StateBorders.json`, `maps/vector/` | Map layers (made by `tools/fetch_vector_basemap.py`) |
| `OBS_STATIONS.json` | The stations graphed in real time (set by `WIND_STATIONS` in PostEnv.sh) |
| `CO-OPS_*_met.csv` | NOAA water levels, downloaded again on each run; the saved copy is the fallback |
| `*_STATIONS.json` (NAPATREE, RUNUP, WINNAPAUG, HAWAII, MIDWEST) | Other station sets `generateGraphs.py --stations` can use |
| `mail_recipients.example.txt`, `check_recipients.example.txt` | Templates for the recipient lists (the real lists are not in Git) |
| `owi2wind.py`, `OceanweatherTo306.py` | OWI wind conversion, used by `gdas/` |
| `MAP_BACKGROUND_BOUNDS.txt` | Map bounds for `tools/pc_dashboard/wind_video.py` |
| `localGenerator.sh`, `scriptgraph.sh` | Example `generateGraphs.py` runs by hand |

## Settings (PostEnv.sh on Unity, not in this repo)

`run.sh` reads the file named by `$POST_ENV`. It sets, among others:

| Variable | Meaning |
|---|---|
| `POSTHOME` | This folder |
| `POST_TEMP_DIR` | Scratch folder for temporary files |
| `RICHAMP_OUTDIR` | Where each run folder is copied |
| `WIND_STATIONS` | Station file, normally `OBS_STATIONS.json` |
| `BACKGROUND_CHOICE` | Map background, e.g. `RHODE_ISLAND_CHAMP` |
| `GRAPH_ADCIRC`, `GRAPH_GFS`, `GRAPH_RAIN`, `GRAPH_POST`, `GRAPH_OBS`, `GRAPH_WAVES`, `GRAPH_WATER` | Which dashboard graphs to make (`True`/`False`) |
| `RICHAMP_MAIL_TO` | Optional; otherwise `mail_recipients.txt` in this folder |

## Other folders

| Folder | What is in it |
|---|---|
| `tools/unity/` | Email scripts used by the job; `gmail_slurm_relay.gs` and `check_graphs_deck.gs` run in Google Apps Script (Drive copy, check-graph deck) |
| `tools/wind_validation/`, `tools/nest/` | Wind validation against observations; NEST sensor data |
| `tools/pc_dashboard/`, `tools/wind_slides/` | Running the dashboard steps and wind figures on a PC |
| `tools/adcirc_inputs/` | ADCIRC input helpers (fort.20) |
| `tools/` (other) | Basemap download, pond time series, station CSV export |
| `gdas/` | GDAS forcing in OWI format (see `gdas/README.md`) |
| `legacy/` | Old MATLAB, runup and spectrum code, backups and old run outputs; nothing here is used (see `legacy/README.md`) |

## Updating the code on Unity

The live job script on Unity has local Slurm reservation lines that are not in Git. Keep them when pulling:

```bash
cd $POSTHOME
git stash && git pull && git stash pop
```

Do not pull while a `pst_init` job is running (`squeue -u $USER`). Test changes on scratch first,
not in the live folder.

## Environment

Use the Unity `floodwater` conda environment. Do not install packages into it.
