from Reader import Reader, Fort14Reader, Fort74Reader, Fort63Reader, Fort64Reader, GFSWindReader, GFSRainReader, PostWindReader, WaveReader
from Grapher import Grapher, setUnitSystem, setFloodBands
from DiffGrapher import DiffGrapher
from GetBuoyWind import GetBuoyWind
from GetBuoyWater import GetBuoyWater
from GetStofsWater import GetStofsWater
from GetBuoyWaves import GetBuoyWaves
from GetObsRain import GetObsRain
from GetObsElevation import GetObsElevation
from GetRunup import GetRunup
from RunLog import RunLog
import datetime
import argparse
import json
import os
import re

NO_STOFS_NOTE = "No STOFS for this period at this time"
NARRAGANSETT_MOUTH_MAP = "NarragansettMouth.png"
NARRAGANSETT_MOUTH_OUTLINE_MAP = "NarragansettMouthOutline.png"
NARRAGANSETT_MOUTH_AXIS = [-71.52799682617189, -71.32200317382814, 41.50218339933836, 41.34772474532908]
SOUTH_NEW_ENGLAND_MAP = "subsetFlipped.png"
SOUTH_NEW_ENGLAND_AXIS = [-71.905117442267496, -71.0339945492675, 42.200717972845119, 41.028319358056874]
NORTH_ATLANTIC_MAP = "NorthAtlanticBasin3.png"
NORTH_ATLANTIC_AXIS = [-76.59179620444773, -63.41595750651321, 46.70943547053439, 36.92061410517965]
ATLANTIC_MAP = "AtlanticBasin.png"
ATLANTIC_AXIS = [-89.47265625, -45.52734375, 49.402995871752374, 23.351173294924422]
# AMERICA_MAP = "America.png"
# AMERICA_AXIS = [-152.73436963558197, -47.327660052105784, 68.95333199817976, -8.92452857958399]
MIDWEST_MAP = "Midwest.png"
MIDWEST_AXIS = [-91.59179620444776, -78.41595750651324, 47.17062597464635, 37.45872529389382]
RHODE_ISLAND_MAP = "RhodeIsland.png"
RHODE_ISLAND_AXIS = [-71.82698726277798, -71.00349734415707, 41.90734758914777, 41.29154575705807]
SOUTH_RHODE_ISLAND_MAP = "SouthRhodeIsland.png"
SOUTH_RHODE_ISLAND_AXIS = [-71.82698726277798, -71.00349734415707, 41.75806308487547, 41.140832039790766]
NEWPORT_MAP = "Newport.png"
NEWPORT_AXIS = [-71.55599363138899, -71.14424867207853, 41.65409629818921, 41.34571806834695]
PROVIDENCE_MAP = "Providence.png"
PROVIDENCE_AXIS = [-71.54599363138901, -71.1342486720785, 41.853618749387486, 41.54619474986597]
NORTH_PROVIDENCE_MAP = "NorthProvidence.png"
NORTH_PROVIDENCE_AXIS = [-71.745993631389, -71.33424867207854, 42.00824736593589, 41.70156547197295]
WESTERLY_MAP = "Westerly.png"
WESTERLY_AXIS = [-71.89599363138898, -71.48424867207852, 41.45457197608142, 41.14524327341847]
NARRAGANSETT_MAP = "Narragansett.png"
NARRAGANSETT_AXIS = [-71.54599363138901, -71.13424867207856, 41.45457197608142, 41.14524327341847]
BLOCK_ISLAND_MAP = "BlockIsland.png"
BLOCK_ISLAND_AXIS = [-71.64599363138898, -71.23424867207852, 41.45457197608142, 41.14524327341847]
RHODE_ISLAND_CHAMP_MAP = "RhodeIslandChamp.png"
RHODE_ISLAND_CHAMP_AXIS = [-71.9050164752, -71.1307245329, 42.000010143316864, 41.1192500979]
EAST_COAST_MAP = "EastCoast.png"
EAST_COAST_OUTLINE_MAP = "EastCoastOutline.png"
EAST_COAST_AXIS = [-83.18359374999999, -56.816406249999986, 45.49399717614716, 24.090563202580892]
HAWAII_MAP = "Hawaii.png"
HAWAII_AXIS = [-160.7958984375, -154.2041015625, 23.06539242194311, 16.873745326186384]
NEW_LONDON_MAP = "NewLondon.png"
NEW_LONDON_OUTLINE_MAP = "NewLondonOutline.png"
NEW_LONDON_AXIS = [-72.20299682617187, -71.99700317382812, 41.42727255213162, 41.27263562301683]
NEW_LONDON_METRO_MAP = "NewLondonMetro.png"
NEW_LONDON_METRO_OUTLINE_MAP = "NewLondonMetroOutline.png"
NEW_LONDON_METRO_AXIS = [-72.13149841308592, -72.02850158691405, 41.383650725307994, 41.306326318981746]
NEW_LONDON_NORWICH_MAP = "NewLondonNorwich.png"
NEW_LONDON_NORWICH_AXIS = [-72.30599365234374, -71.89400634765624, 41.34571806834695, 41.245298232693365]
NEW_LONDON_COAST_GUARD_OUTLINE_MAP = "NewLondonCoastGuardOutline.png"
NEW_LONDON_COAST_GUARD_MAP = "NewLondonCoastGuard.png"
NEW_LONDON_COAST_GUARD_AXIS = [-72.13649841308596, -72.03350158691408, 41.383650725307994, 41.306326318981746]
LONG_ISLAND_SOUND_EAST_OUTLINE_MAP = "LongIslandSoundEastOutline.png"
LONG_ISLAND_SOUND_EAST_MAP = "LongIslandSoundEast.png"
LONG_ISLAND_SOUND_EAST_AXIS = [-73.37397460937501, -71.72602539062501, 41.8170316891045, 40.577095781586486]
LONG_ISLAND_MAP = "LongIsland.png"
LONG_ISLAND_OUTLINE_MAP = "LongIslandOutline.png"
LONG_ISLAND_AXIS = [-74.34794921875002, -71.05205078125002, 42.23196681807541, 39.74456845975795]
BLOCK_ISLAND_SOUND_MAP = "BlockIslandSound.png"
BLOCK_ISLAND_SOUND_OUTLINE_MAP = "BlockIslandSoundOutline.png"
BLOCK_ISLAND_SOUND_AXIS = [-72.52397460937502, -70.87602539062502, 42.11417769664206, 40.87994188758605]

GULF_YUCATAN_MAP = "GulfYucatan.png"
GULF_YUCATAN_OUTLINE_MAP = "GulfYucatanOutline.png"
GULF_YUCATAN_AXIS = [-91.59179687500001, -78.40820312500001, 30.821121549266778, 18.889657344434774]

FLORIDA_MAP = "Florida.png"
FLORIDA_OUTLINE_MAP = "FloridaOutline.png"
FLORIDA_AXIS = [-85.7958984375, -79.2041015625, 30.383786045108156, 24.538640329845318]

CHARLESTOWN_MAP = "Charlestown.png"
CHARLESTOWN_OUTLINE_MAP = "CharlestownOutline.png"
CHARLESTOWN_AXIS = [-71.67074920654298, -71.61925079345704, 41.38432229342453, 41.34567196713463]

GALILEE_MAP="Galilee.png"
GALILEE_OUTLINE_MAP="GalileeOutline.png"
GALILEE_AXIS=[-71.57649841308594, -71.47350158691407, 41.43362102050805, 41.35635601867699]

CAPE_COD_BAY_MAP = "CapeCodBay.png"
CAPE_COD_BAY_OUTLINE_MAP = "CapeCodBayOutline.png"
CAPE_COD_BAY_AXIS = [-71.32397460937499, -69.67602539062499, 42.411307106237615, 41.18280523636922]

CAPE_COD_MAP = "CapeCod.png"
CAPE_COD_OUTLINE_MAP = "CapeCodOutline.png"
CAPE_COD_AXIS = [-70.30599365234376, -69.89400634765626, 42.15289894651102, 41.84673278181634]

SOUTHERN_RHODE_ISLAND_MAP = "SouthernRhodeIsland.png"
SOUTHERN_RHODE_ISLAND_OUTLINE_MAP = "SouthernRhodeIslandOutline.png"
SOUTHERN_RHODE_ISLAND_AXIS = [-71.90599365234377, -71.49400634765627, 41.454571991786615, 41.145060792196574]

WESTERLY_MAP = "Westerly.png"
WESTERLY_OUTLINE_MAP = "WesterlyOutline.png"
WESTERLY_AXIS = [-71.95299682617187, -71.74700317382812, 41.42727255213162, 41.27263562301683]

NAPATREE_OFFSHORE_MAP = "NapatreeOffshore.png"
NAPATREE_OFFSHORE_OUTLINE_MAP = "NapatreeOffshoreOutline.png"
NAPATREE_OFFSHORE_AXIS = [-71.95299682617187, -71.74700317382812, 41.327391216900665, 41.17251699986816]

LITTLE_NARRAGANSETT_BAY_MAP = "LittleNarragansettBay.png"
LITTLE_NARRAGANSETT_BAY_OUTLINE_MAP = "LittleNarragansettBayOutline.png"
LITTLE_NARRAGANSETT_BAY_AXIS = [-71.89574920654297, -71.84425079345704, 41.339335652731975, 41.3006586089844]


NAPATREE_MAP = "Napatree.png"
NAPATREE_OUTLINE_MAP = "NapatreeOutline.png"
NAPATREE_AXIS = [-71.88687460327148, -71.86112539672851, 41.31967002720852, 41.30032853828529]

WATCH_HILL_MAP = "WatchHill.png"
WATCH_HILL_OUTLINE_MAP = "WatchHillOutline.png"
WATCH_HILL_AXIS = [-71.86287460327148, -71.83712539672851, 41.31967002720852, 41.30032853828529]

MISQUAMICUT_MAP = "Misquamicut.png"
MISQUAMICUT_OUTLINE_MAP = "MisquamicutOutline.png"
MISQUAMICUT_AXIS = [-71.84074920654298, -71.78925079345704, 41.34433416895306, 41.30566009263403]

ATLANTIC_BEACH_PARK_MAP = "AtlanticBeachPark.png"
ATLANTIC_BEACH_PARK_OUTLINE_MAP = "AtlanticBeachParkOutline.png"
ATLANTIC_BEACH_PARK_AXIS = [-71.86149841308595, -71.75850158691408, 41.36366259899496, 41.28631444735617]

NAPATREE_BEACH_MAP = "NapatreeBeach.png"
NAPATREE_BEACH_OUTLINE_MAP = "NapatreeBeachOutline.png"
NAPATREE_BEACH_AXIS = [-71.87760932540894, -71.87439067459107, 41.31020885039359, 41.30779112719234]

NAPATREE_BEACH_2_MAP = "NapatreeBeach2.png"
NAPATREE_BEACH_2_OUTLINE_MAP = "NapatreeBeach2Outline.png"
NAPATREE_BEACH_2_AXIS = [-71.87705466270445, -71.87544533729552, 41.30960442799856, 41.30839556639793]

WINNAPAUG_MAP = "Winnapaug.png"
WINNAPAUG_OUTLINE_MAP = "WinnapaugOutline.png"
WINNAPAUG_AXIS = [-71.81074920654297, -71.75925079345703, 41.34433416895306, 41.30566009263403]

DEFAULT_RUN_PROPERTIES = "properties/run.properties"


def readRunProperties(runPropertiesFile):
    """Parse the "key : value" lines generateRunProperties.py writes."""
    properties = {}
    if not runPropertiesFile or not os.path.exists(runPropertiesFile):
        return properties
    with open(runPropertiesFile) as f:
        for line in f:
            if ":" not in line:
                continue
            key, value = line.split(":", 1)
            properties[key.strip()] = value.strip()
    return properties


def findRunProperties(explicitPath, dataFiles):
    """Locate run.properties, preferring an explicit --runProperties path.

    The batch script runs from $POSTHOME where properties/run.properties sits
    in the working directory, but an ad hoc run points --water and friends at
    an archived scenario directory instead, so also look beside the data and
    walk up towards the advisory directory.
    """
    if explicitPath:
        return explicitPath if os.path.exists(explicitPath) else ""
    candidates = [DEFAULT_RUN_PROPERTIES]
    for dataFile in dataFiles:
        if not dataFile:
            continue
        directory = os.path.dirname(os.path.abspath(dataFile))
        for _ in range(4):
            candidates.append(os.path.join(directory, "run.properties"))
            candidates.append(os.path.join(directory, DEFAULT_RUN_PROPERTIES))
            parent = os.path.dirname(directory)
            if parent == directory:
                break
            directory = parent
    seen = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        if os.path.exists(candidate):
            return candidate
    return ""


def formatForecastTime(rawTime, packedTime):
    """Prefer the human readable rawstart/rawend, fall back to the packed form."""
    if rawTime:
        return rawTime
    if packedTime:
        try:
            return datetime.datetime.strptime(packedTime, "%Y%m%d%H%M%S").strftime("%Y-%m-%d %H:%M")
        except ValueError:
            return packedTime
    return ""


def buildStormBanner(properties, dataWindow=None, windProduct=None):
    """Build the two line storm banner drawn at the top of every graph.

    Line one identifies the forcing: "NHC: HENRI - 2021, storm: 8, adv: 023,
    Track: CENTER" for an advisory, "GFS: cycle 2025-10-09 12Z" for a model
    cycle. Line two gives the forecast window. Missing properties are dropped.
    A dataWindow (start, end) pair, read from the netcdf times, replaces the
    run.properties forecast window. A windProduct (e.g. "GDAS") replaces the
    run.properties stormtype, which names the wind forcing ("gfs").
    """
    properties = dict(properties or {})
    if windProduct:
        properties["stormtype"] = windProduct
    if not properties and not dataWindow:
        return ""
    forcing = properties.get("stormtype", "").strip().upper()
    stormLine = ""
    if properties.get("advisory"):
        # NHC: HENRI - 2021, storm: 8, adv: 023, Track: CENTER
        stormName = properties.get("stormname", "").strip()
        stormClass = properties.get("stormclass", "").strip()
        head = stormName + (" (" + stormClass + ")" if stormName and stormClass else "")
        if properties.get("year"):
            head = (head + " - " if head else "") + properties["year"]
        fields = [head] if head else []
        for label, key in (("storm: ", "stormnumber"), ("adv: ", "advisory"), ("Track: ", "track")):
            value = properties.get(key, "").strip()
            if value:
                fields.append(label + value)
        stormLine = (forcing or "NHC") + ": " + ", ".join(fields)
    elif windProduct:
        stormLine = forcing  # the product name already carries the cycle (e.g. GFS-22112026-06Z)
    elif forcing:
        # GFS: cycle 2025-10-09 12Z
        cycle = formatForecastTime(properties.get("rawstart", ""), properties.get("forecastValidStart", ""))
        if re.match(r"\d{4}-\d{2}-\d{2} \d{2}", cycle):
            stormLine = forcing + ": cycle " + cycle[:10] + " " + cycle[11:13] + "Z"
        else:
            stormLine = forcing + (": " + properties["year"] if properties.get("year") else "")
    if dataWindow:
        start, end = dataWindow
    else:
        start = formatForecastTime(properties.get("rawstart", ""), properties.get("forecastValidStart", ""))
        end = formatForecastTime(properties.get("rawend", ""), properties.get("forecastValidEnd", ""))
    if windProduct and start and end:
        # the product name already carries the cycle (e.g. GFS-22112026-06Z); dates only, no hours
        start, end = start[:10], end[:10]
    bannerLines = []
    if stormLine:
        bannerLines.append(stormLine)
    if start and end:
        bannerLines.append(start + " – " + end + " UTC")
    return "\n".join(bannerLines)


def readNetcdfWindow(dataFiles):
    """Return the first and last time of the first readable netcdf file.

    Times are "<unit> since <date> <time>" offsets; ADCIRC appends extra text
    after the reference time, so the units string is matched rather than
    handed to netCDF4.num2date. Post wind files keep time inside "Main".
    """
    import re
    import netCDF4
    unitSeconds = {"second": 1, "minute": 60, "hour": 3600, "day": 86400}
    for dataFile in dataFiles:
        if not dataFile or not os.path.exists(dataFile):
            continue
        with netCDF4.Dataset(dataFile) as dataset:
            group = dataset
            if "time" not in group.variables and "Main" in dataset.groups:
                group = dataset["Main"]
            if "time" not in group.variables:
                continue
            timeVariable = group.variables["time"]
            match = re.match(r"\s*(second|minute|hour|day)s?\s+since\s+(\d{4}-\d{2}-\d{2})[ T](\d{1,2}:\d{2}(?::\d{2})?)",
                             timeVariable.units)
            if not match or len(timeVariable) == 0:
                continue
            clock = match.group(3) if match.group(3).count(":") == 2 else match.group(3) + ":00"
            reference = datetime.datetime.strptime(match.group(2) + " " + clock, "%Y-%m-%d %H:%M:%S")
            scale = unitSeconds[match.group(1)]
            first = reference + datetime.timedelta(seconds=float(timeVariable[0]) * scale)
            last = reference + datetime.timedelta(seconds=float(timeVariable[-1]) * scale)
            return first.strftime("%Y-%m-%d %H:%M"), last.strftime("%Y-%m-%d %H:%M")
    return None


def main():
    p = argparse.ArgumentParser(description="Make a request to generate graphs")
    p.add_argument(
            "--stations", help="Stations json file", type=str
    )
    p.add_argument(
        "--wind", help="Wind netcdf file", type=str
    )
    p.add_argument(
        "--water", help="Water elevation netcdf file", type=str
    )
    p.add_argument(
        "--stillwater", help="Water elevation netcdf file", type=str
    )
    p.add_argument(
        "--tidewater", help="Tide Water elevation netcdf file", type=str
    )
    p.add_argument(
        "--velocity", help="Water velocity (fort.64) netcdf file", type=str
    )
    p.add_argument(
        "--rain", help="Rain netcdf file", type=str
    )
    p.add_argument(
        "--mesh", help="Fort.14 mesh file", type=str
    )
    p.add_argument(
        "--waveswh", type=str, help="Wave significant wave height netcdf file"
    )
    p.add_argument(
        "--wavemwd", help="Wave mean wave direction netcdf file", type=str
    )
    p.add_argument(
        "--wavemwp", help="Wave mean wave period netcdf file", type=str
    )
    p.add_argument(
        "--wavepwp", help="Wave peak wave period netcdf file", type=str
    )
    p.add_argument(
        "--waverad", help="Radiation stress gradient netcdf file", type=str
    )
    #TODO: Fix rhia
    p.add_argument(
        "--fort74Exists", "--adcircExists", dest="fort74Exists", type=bool,
        help="Graph the ADCIRC wind output (fort.74.nc given with --wind); --adcircExists is the old name"
    )
    p.add_argument(
        "--gfsExists", type=bool, help="Graph gfs wind data"
    )
    p.add_argument(
        "--postExists", type=bool, help="Graph post wind data"
    )
    p.add_argument(
        "--obsExists", type=bool, help="Graph observational wind data"
    )
    p.add_argument(
        "--waterExists", type=bool, help="Graph adcirc water elevation data"
    )
    p.add_argument(
        "--stillwaterExists", type=bool, help="Graph adcirc still water elevation data"
    )
    p.add_argument(
        "--tidewaterExists", type=bool, help="Graph adcirc tide water elevation data"
    )
    p.add_argument(
        "--velocityExists", type=bool, help="Graph adcirc water velocity (fort.64) data"
    )
    p.add_argument(
        "--wavesExists", type=bool, help="Graph adcirc wave data"
    )
    p.add_argument(
        "--rainExists", type=bool, help="Graph adcirc wave data"
    )
    p.add_argument(
        "--meshExists", type=bool, help="Graph adcirc fort.14 mesh"
    )
    p.add_argument(
        "--backgroundChoice", type=str, help="Options: RHODE_ISLAND, NORTH_ATLANTIC, AMERICA, MIDWEST"
    )
    p.add_argument(
        "--tempDir", type=str, help="Temp json data file directory"
    )
    p.add_argument(
        "--prefix", type=str, help="Prefix for title of graphs" 
    )
    p.add_argument(
        "--runProperties", type=str,
        help="run.properties file whose storm info is banded across the top of every graph; "
             "defaults to properties/run.properties or one found beside the input data"
    )
    p.add_argument(
        "--maps", type=bool,
        help="Also draw map frames of water/velocity/waves/wind/rain over --backgroundChoice and save them as an .avi (water: .mp4 when an ffmpeg program is already available)"
    )
    p.add_argument(
        "--stofs", type=str,
        help="Add the NOAA STOFS-2D-Global forecast to the water graphs: a cycle as YYYYMMDDHH (e.g. 2026092412), "
             "auto for the cycle at the start of --water, or a downloaded stofs_2d_glo.tHHz.points.cwl.nc file"
    )
    p.add_argument(
        "--stofsExists", type=bool,
        help="Graph NOAA's STOFS-2D-Global forecast on its own, without a fort.63, over --startDate..--endDate "
             "(stitched from the daily cycles; --stofs may name one cycle or a downloaded file to use instead)"
    )
    p.add_argument(
        "--stofsTideExists", type=bool,
        help="With --stofsExists, also graph the STOFS tide-only run (the cycle's .points.htp.nc file)"
    )
    p.add_argument(
        "--surgeExists", type=bool,
        help="With --waterExists: draw the NOAA predicted tide on the station water graphs and a surge panel "
             "under them (ADCIRC and STOFS minus the NOAA predicted tide) with each model's highest surge; "
             "NOAA stations only, also written to surge_peaks.csv. Turns on --obsExists"
    )
    p.add_argument(
        "--windFigureExists", type=bool,
        help="With a wind run (--wind and --gfsExists, --fort74Exists or --postExists): also draw one figure per "
             "station, <station>_wind.png, with speed, the direction the wind comes from, barbs (m/s) and a wind "
             "rose; forecast only. The usual _wind_speed and _wind_direction graphs are still drawn"
    )
    p.add_argument(
        "--nestExists", type=bool,
        help="Include the Brown NEST water-level sensors (stations with source \"NEST\" in --stations); "
             "left out unless this is given"
    )
    p.add_argument(
        "--startDate", type=str,
        help="With --stofsExists, start of the graphed window as YYYYMMDDHH UTC (default: now)"
    )
    p.add_argument(
        "--endDate", type=str,
        help="With --stofsExists, end of the graphed window as YYYYMMDDHH UTC (default: 180 hours after the start)"
    )
    p.add_argument(
        "--obsPredicted", type=bool,
        help="Plot NOAA tide predictions in place of the observed (verified/preliminary) water levels"
    )
    p.add_argument(
        "--bannerFromData", type=bool,
        help="Show the first and last time of the input netcdf in the banner instead of the run.properties window"
    )
    p.add_argument(
        "--windProduct", "--WindProduct", dest="windProduct", type=str,
        help="Wind forcing name shown in the banner (e.g. GDAS), replacing the run.properties stormtype"
    )
    p.add_argument(
        "--unit", "--units", dest="unit", type=str, default="metric",
        help="Units shown on the graphs and videos: metric (default; m, m/s, mm), imperial (ft, mph, in), "
             "or both (metric axis on the left, the same axis in imperial on the right). "
             "Only the display changes; data and calculations stay metric"
    )
    p.add_argument(
        "--floodBands", type=bool,
        help="With --waterExists: shade the NWS coastal flood categories (minor, moderate, major) on each NOAA "
             "station's water level graph, in m NAVD88, from the NOAA CO-OPS station metadata. The graph always "
             "reaches at least the minor level. Stations without published levels are drawn as before"
    )
    p.add_argument(
        "--logFile", type=str,
        help="Run log to append to (default graphs/graph_run.log): header, everything printed, and a summary "
             "of the graphs made, notes, warnings and errors"
    )
    p.add_argument(
        "--generateRunup", type=bool, help="Generate runup predictions from runup stations"
    )
    args = p.parse_args()
    try:
        print("Graph units: " + setUnitSystem(args.unit), flush=True)
        setFloodBands(bool(args.floodBands))
    except ValueError as error:
        p.error(str(error))
    if args.stofsExists and args.waterExists:
        p.error("--stofsExists graphs STOFS in place of the ADCIRC water series; use --waterExists (with --stofs) or --stofsExists, not both")
    if args.stofsExists and args.maps:
        p.error("--maps needs the ADCIRC mesh output and is not available with --stofsExists")
    if args.wavesExists and not args.waveswh:
        p.error("--wavesExists needs --waveswh (swan_HS.63.nc); --wavemwd, --wavemwp, --wavepwp and --waverad are optional")
    args.epsg = 4326
    Reader.GENERATE_MAPS = bool(args.maps)
    print("Generating Wind Graphs!", flush=True)
    wind_temp_directory = args.tempDir
    graphs_directory = "graphs/"
    water_temp_directory = args.tempDir
    wave_temp_directory = args.tempDir
    
#      Create temp and graphs directories
    if not os.path.exists(graphs_directory):
        os.makedirs(graphs_directory)
    if not os.path.exists(wind_temp_directory):
        os.makedirs(wind_temp_directory)
    if not os.path.exists(water_temp_directory):
        os.makedirs(water_temp_directory)
    
    dataToGraph = {}
    stofsNote = None            # caption line on the water graphs when STOFS could not be added
    stofsUnavailable = False    # --stofsExists: the STOFS series could not be downloaded
    print("Loading NetCDF file!", flush=True)
    STATIONS_FILE = args.stations
    if STATIONS_FILE and not args.nestExists:
        # NEST sensors are opt-in: every reader gets a copy of the station list without them
        with open(STATIONS_FILE) as stationsFile:
            allStations = json.load(stationsFile)
        withoutNest = {group: {key: station for key, station in entries.items()
                               if not (isinstance(station, dict) and station.get("source") == "NEST")}
                       if isinstance(entries, dict) else entries
                       for group, entries in allStations.items()}
        STATIONS_FILE = os.path.join(args.tempDir or os.path.dirname(os.path.abspath(args.stations)),
                                     "stations_without_nest.json")
        with open(STATIONS_FILE, "w") as stationsFile:
            json.dump(withoutNest, stationsFile, indent=2)
        print("NEST sensors left out (add --nestExists true to include them)", flush=True)
#     Default to Rhode Island Map
    if(not args.backgroundChoice):
        backgroundChoice = "RHODE_ISLAND"
    else:
        backgroundChoice = args.backgroundChoice
        
    if(not args.prefix):
        titlePrefix = ""
    else:
        titlePrefix = args.prefix

    runPropertiesFile = findRunProperties(args.runProperties, [
        args.water, args.stillwater, args.tidewater, args.velocity,
        args.wind, args.rain, args.waveswh, args.mesh,
    ])
    dataWindow = None
    if args.bannerFromData:
        dataFiles = [args.water, args.stillwater, args.tidewater, args.velocity,
                     args.wind, args.rain, args.waveswh]
        dataWindow = readNetcdfWindow(dataFiles)
        if not dataWindow:
            print("--bannerFromData: no readable time variable in the input netcdf, "
                  "falling back to the run.properties window", flush=True)
    stormBanner = buildStormBanner(readRunProperties(runPropertiesFile), dataWindow, args.windProduct)
    if stormBanner:
        bannerSource = runPropertiesFile or "netcdf"
        if dataWindow:
            bannerSource += " (window from netcdf times)"
        print("Graph banner from " + bannerSource + ": "
              + stormBanner.replace("\n", " | "), flush=True)
    else:
        print("No storm banner; found no run.properties next to the input data "
              "or in properties/. Pass --runProperties to point at one.", flush=True)
        
        
    backgroundMap = None
    backgroundAxis = None
    if(backgroundChoice == "RHODE_ISLAND"):
        backgroundMap = RHODE_ISLAND_MAP
        backgroundAxis = RHODE_ISLAND_AXIS
    elif(backgroundChoice == "NORTH_ATLANTIC"):
        backgroundMap = NORTH_ATLANTIC_MAP
        backgroundAxis = NORTH_ATLANTIC_AXIS
    elif(backgroundChoice == "ATLANTIC"):
        backgroundMap = ATLANTIC_MAP
        backgroundAxis = ATLANTIC_AXIS
#     elif(backgroundChoice == "AMERICA"):
#         backgroundMap = AMERICA_MAP
#         backgroundAxis = AMERICA_AXIS
    elif(backgroundChoice == "MIDWEST"):
        backgroundMap = MIDWEST_MAP
        backgroundAxis = MIDWEST_AXIS
    elif(backgroundChoice == "RHODE_ISLAND"):
        backgroundMap = RHODE_ISLAND_MAP
        backgroundAxis = RHODE_ISLAND_AXIS
    elif(backgroundChoice == "SOUTH_RHODE_ISLAND"):
        backgroundMap = SOUTH_RHODE_ISLAND_MAP
        backgroundAxis = SOUTH_RHODE_ISLAND_AXIS
    elif(backgroundChoice == "PROVIDENCE"):
        backgroundMap = PROVIDENCE_MAP
        backgroundAxis = PROVIDENCE_AXIS
    elif(backgroundChoice == "NORTH_PROVIDENCE"):
        backgroundMap = NORTH_PROVIDENCE_MAP
        backgroundAxis = NORTH_PROVIDENCE_AXIS
    elif(backgroundChoice == "WESTERLY"):
        backgroundMap = WESTERLY_MAP
        backgroundAxis = WESTERLY_AXIS
    elif(backgroundChoice == "NEWPORT"):
        backgroundMap = NEWPORT_MAP
        backgroundAxis = NEWPORT_AXIS
    elif(backgroundChoice == "NARRAGANSETT"):
        backgroundMap = NARRAGANSETT_MAP
        backgroundAxis = NARRAGANSETT_AXIS
    elif(backgroundChoice == "BLOCK_ISLAND"):
        backgroundMap = BLOCK_ISLAND_MAP
        backgroundAxis = BLOCK_ISLAND_AXIS
    elif(backgroundChoice == "RHODE_ISLAND_CHAMP"):
        backgroundMap = RHODE_ISLAND_CHAMP_MAP
        backgroundAxis = RHODE_ISLAND_CHAMP_AXIS
    elif(backgroundChoice == "EAST_COAST"):
        backgroundMap = EAST_COAST_MAP
        backgroundAxis = EAST_COAST_AXIS
    elif(backgroundChoice == "EAST_COAST_OUTLINE"):
        backgroundMap = EAST_COAST_OUTLINE_MAP
        backgroundAxis = EAST_COAST_AXIS
    elif(backgroundChoice == "HAWAII"):
        backgroundMap = HAWAII_MAP
        backgroundAxis = HAWAII_AXIS
    elif(backgroundChoice == "NEW_LONDON"):
        backgroundMap = NEW_LONDON_MAP
        backgroundAxis = NEW_LONDON_AXIS
    elif(backgroundChoice == "NEW_LONDON_OUTLINE"):
        backgroundMap = NEW_LONDON_OUTLINE_MAP
        backgroundAxis = NEW_LONDON_AXIS
    elif(backgroundChoice == "NEW_LONDON_METRO"):
        backgroundMap = NEW_LONDON_METRO_MAP
        backgroundAxis = NEW_LONDON_METRO_AXIS
    elif(backgroundChoice == "NEW_LONDON_METRO_OUTLINE"):
        backgroundMap = NEW_LONDON_METRO_OUTLINE_MAP
        backgroundAxis = NEW_LONDON_METRO_AXIS
    elif(backgroundChoice == "LONG_ISLAND_SOUND_EAST_OUTLINE"):
        backgroundMap = LONG_ISLAND_SOUND_EAST_OUTLINE_MAP     
        backgroundAxis = LONG_ISLAND_SOUND_EAST_AXIS
    elif(backgroundChoice == "LONG_ISLAND_SOUND_EAST"):
        backgroundMap = LONG_ISLAND_SOUND_EAST_MAP     
        backgroundAxis = LONG_ISLAND_SOUND_EAST_AXIS  
    elif(backgroundChoice == "LONG_ISLAND"):
        backgroundMap = LONG_ISLAND_MAP     
        backgroundAxis = LONG_ISLAND_AXIS  
    elif(backgroundChoice == "LONG_ISLAND_OUTLINE"):
        backgroundMap = LONG_ISLAND_OUTLINE_MAP     
        backgroundAxis = LONG_ISLAND_AXIS 
    elif(backgroundChoice == "BLOCK_ISLAND_SOUND"):
        backgroundMap = BLOCK_ISLAND_SOUND_MAP     
        backgroundAxis = BLOCK_ISLAND_SOUND_AXIS  
    elif(backgroundChoice == "BLOCK_ISLAND_SOUND_OUTLINE"):
        backgroundMap = BLOCK_ISLAND_SOUND_OUTLINE_MAP     
        backgroundAxis = BLOCK_ISLAND_SOUND_AXIS 
    elif(backgroundChoice in ("GULF_YUCATAN", "GULF_YUTACAN")):   # old misspelling still accepted
        backgroundMap = GULF_YUCATAN_MAP
        backgroundAxis = GULF_YUCATAN_AXIS
    elif(backgroundChoice in ("GULF_YUCATAN_OUTLINE", "GULF_YUTACAN_OUTLINE")):
        backgroundMap = GULF_YUCATAN_OUTLINE_MAP
        backgroundAxis = GULF_YUCATAN_AXIS
    elif(backgroundChoice == "FLORIDA"):
        backgroundMap = FLORIDA_MAP     
        backgroundAxis = FLORIDA_AXIS  
    elif(backgroundChoice == "FLORIDA_OUTLINE"):
        backgroundMap = FLORIDA_OUTLINE_MAP     
        backgroundAxis = FLORIDA_AXIS
    elif(backgroundChoice == "GALILEE"):
        backgroundMap = GALILEE_MAP
        backgroundAxis = GALILEE_AXIS
    elif(backgroundChoice == "GALILEE_OUTLINE"):
        backgroundMap = GALILEE_OUTLINE_MAP
        backgroundAxis = GALILEE_AXIS
    elif(backgroundChoice == "CAPE_COD_BAY"):
        backgroundMap = CAPE_COD_BAY_MAP
        backgroundAxis = CAPE_COD_BAY_AXIS
    elif(backgroundChoice == "CAPE_COD_BAY_OUTLINE"):
        backgroundMap = CAPE_COD_BAY_OUTLINE_MAP
        backgroundAxis = CAPE_COD_BAY_AXIS
    elif(backgroundChoice == "CAPE_COD"):
        backgroundMap = CAPE_COD_MAP
        backgroundAxis = CAPE_COD_AXIS
    elif(backgroundChoice == "CAPE_COD_OUTLINE"):
        backgroundMap = CAPE_COD_OUTLINE_MAP
        backgroundAxis = CAPE_COD_AXIS
    elif(backgroundChoice == "SOUTHERN_RHODE_ISLAND"):
        backgroundMap = SOUTHERN_RHODE_ISLAND_MAP
        backgroundAxis = SOUTHERN_RHODE_ISLAND_AXIS
    elif(backgroundChoice == "SOUTHERN_RHODE_ISLAND_OUTLINE"):
        backgroundMap = SOUTHERN_RHODE_ISLAND_OUTLINE_MAP
        backgroundAxis = SOUTHERN_RHODE_ISLAND_AXIS
    elif(backgroundChoice == "CHARLESTOWN"):
        backgroundMap = CHARLESTOWN_MAP
        backgroundAxis = CHARLESTOWN_AXIS
    elif(backgroundChoice == "CHARLESTOWN_OUTLINE"):
        backgroundMap = CHARLESTOWN_OUTLINE_MAP
        backgroundAxis = CHARLESTOWN_AXIS
    elif(backgroundChoice == "WESTERLY"):
        backgroundMap = WESTERLY_MAP
        backgroundAxis = WESTERLY_AXIS
    elif(backgroundChoice == "WESTERLY_OUTLINE"):
        backgroundMap = WESTERLY_OUTLINE_MAP
        backgroundAxis = WESTERLY_AXIS
    elif(backgroundChoice == "NAPATREE_OFFSHORE"):
        backgroundMap = NAPATREE_OFFSHORE_MAP
        backgroundAxis = NAPATREE_OFFSHORE_AXIS
    elif(backgroundChoice == "NAPATREE_OFFSHORE_OUTLINE"):
        backgroundMap = NAPATREE_OFFSHORE_OUTLINE_MAP
        backgroundAxis = NAPATREE_OFFSHORE_AXIS
    elif(backgroundChoice == "LITTLE_NARRAGANSETT_BAY"):
        backgroundMap = LITTLE_NARRAGANSETT_BAY_MAP
        backgroundAxis = LITTLE_NARRAGANSETT_BAY_AXIS
    elif(backgroundChoice == "LITTLE_NARRAGANSETT_BAY_OUTLINE"):
        backgroundMap = LITTLE_NARRAGANSETT_BAY_OUTLINE_MAP
        backgroundAxis = LITTLE_NARRAGANSETT_BAY_AXIS
    elif(backgroundChoice == "NAPATREE"):
        backgroundMap = NAPATREE_MAP
        backgroundAxis = NAPATREE_AXIS
    elif(backgroundChoice == "NAPATREE_OUTLINE"):
        backgroundMap = NAPATREE_OUTLINE_MAP
        backgroundAxis = NAPATREE_AXIS
    elif(backgroundChoice == "WATCH_HILL"):
        backgroundMap = WATCH_HILL_MAP
        backgroundAxis = WATCH_HILL_AXIS
    elif(backgroundChoice == "WATCH_HILL_OUTLINE"):
        backgroundMap = WATCH_HILL_OUTLINE_MAP
        backgroundAxis = WATCH_HILL_AXIS
    elif(backgroundChoice == "MISQUAMICUT"):
        backgroundMap = MISQUAMICUT_MAP
        backgroundAxis = MISQUAMICUT_AXIS
    elif(backgroundChoice == "MISQUAMICUT_OUTLINE"):
        backgroundMap = MISQUAMICUT_OUTLINE_MAP
        backgroundAxis = MISQUAMICUT_AXIS
    elif(backgroundChoice == "ATLANTIC_BEACH_PARK"):
        backgroundMap = ATLANTIC_BEACH_PARK_MAP
        backgroundAxis = ATLANTIC_BEACH_PARK_AXIS
    elif(backgroundChoice == "ATLANTIC_BEACH_PARK_OUTLINE"):
        backgroundMap = ATLANTIC_BEACH_PARK_OUTLINE_MAP
        backgroundAxis = ATLANTIC_BEACH_PARK_AXIS
    elif(backgroundChoice == "NAPATREE_BEACH"):
        backgroundMap = NAPATREE_BEACH_MAP
        backgroundAxis = NAPATREE_BEACH_AXIS
    elif(backgroundChoice == "NAPATREE_BEACH_OUTLINE"):
        backgroundMap = NAPATREE_BEACH_OUTLINE_MAP
        backgroundAxis = NAPATREE_BEACH_AXIS
    elif(backgroundChoice == "NAPATREE_BEACH_2"):
        backgroundMap = NAPATREE_BEACH_2_MAP
        backgroundAxis = NAPATREE_BEACH_2_AXIS
    elif(backgroundChoice == "NAPATREE_BEACH_2_OUTLINE"):
        backgroundMap = NAPATREE_BEACH_2_OUTLINE_MAP
        backgroundAxis = NAPATREE_BEACH_2_AXIS
    elif(backgroundChoice == "WINNAPAUG"):
        backgroundMap = WINNAPAUG_MAP
        backgroundAxis = WINNAPAUG_AXIS
    elif(backgroundChoice == "WINNAPAUG_OUTLINE"):
        backgroundMap = WINNAPAUG_OUTLINE_MAP
        backgroundAxis = WINNAPAUG_AXIS
    elif(backgroundChoice == "NARRAGANSETT_MOUTH"):
        backgroundMap = NARRAGANSETT_MOUTH_MAP
        backgroundAxis = NARRAGANSETT_MOUTH_AXIS
    elif(backgroundChoice == "NARRAGANSETT_MOUTH_OUTLINE"):
        backgroundMap = NARRAGANSETT_MOUTH_OUTLINE_MAP
        backgroundAxis = NARRAGANSETT_MOUTH_AXIS
        
    print("args.fort74Exists", args.fort74Exists, flush=True)
    if(args.fort74Exists):
        ADCIRC_WIND_FILE = args.wind
        ADCIRC_WIND_DATA_FILE = wind_temp_directory + "adcirc_wind_data_file" + ".json"
        (windStartDateObject, windEndDateObject) = Fort74Reader(ADCIRC_WIND_FILE=ADCIRC_WIND_FILE, STATIONS_FILE=STATIONS_FILE, ADCIRC_WIND_DATA_FILE=ADCIRC_WIND_DATA_FILE, BACKGROUND_AXIS=backgroundAxis).generateWindDataForStations()
        dataToGraph["FORT"] = ADCIRC_WIND_DATA_FILE
    print("args.gfsExists", args.gfsExists, flush=True)
    if(args.gfsExists):
        GFS_WIND_FILE = args.wind
        GFS_WIND_DATA_FILE = wind_temp_directory + "gfs_wind_data_file" + ".json"
        (windStartDateObject, windEndDateObject) = GFSWindReader(GFS_WIND_FILE=GFS_WIND_FILE, STATIONS_FILE=STATIONS_FILE, GFS_WIND_DATA_FILE=GFS_WIND_DATA_FILE, BACKGROUND_AXIS=backgroundAxis).generateWindDataForStations()
        dataToGraph["GFS"] = GFS_WIND_DATA_FILE
    print("args.rainExists", args.rainExists, flush=True)
    if(args.rainExists):
        GFS_RAIN_FILE = args.rain
        GFS_RAIN_DATA_FILE = wind_temp_directory + "gfs_rain_data_file" + ".json"
        (rainStartDateObject, rainEndDateObject) = GFSRainReader(GFS_RAIN_FILE=GFS_RAIN_FILE, STATIONS_FILE=STATIONS_FILE, GFS_RAIN_DATA_FILE=GFS_RAIN_DATA_FILE, BACKGROUND_AXIS=backgroundAxis).generateRainDataForStations()
#         rainStartDateObject = datetime.datetime(year=2024, month=7, day=25)
#         rainEndDateObject = datetime.datetime(year=2024, month=10, day=2)
        dataToGraph["RAIN"] = GFS_RAIN_DATA_FILE
    print("args.postExists", args.postExists, flush=True)
    if(args.postExists):
        POST_WIND_FILE = args.wind
        POST_WIND_DATA_FILE = wind_temp_directory + "post_wind_data_file" + ".json"
        (windStartDateObject, windEndDateObject) = PostWindReader(POST_WIND_FILE=POST_WIND_FILE, STATIONS_FILE=STATIONS_FILE, POST_WIND_DATA_FILE=POST_WIND_DATA_FILE, BACKGROUND_AXIS=backgroundAxis).generateWindDataForStations()
        dataToGraph["POST"] = POST_WIND_DATA_FILE

    
    print("args.waterExists", args.waterExists, flush=True)
    if(args.waterExists):
        ADCIRC_WATER_FILE = args.water
#         ADCIRC_WATER_DATA_FILE = water_temp_directory + "sandy_deb_adcirc_water_data_file" + ".json"
#         ADCIRC_DIFF_WATER_DATA_FILE = water_temp_directory + "sandy_deb_adcirc_water_data_file" + ".json"

        ADCIRC_WATER_DATA_FILE = water_temp_directory + "adcirc_water_data_file" + ".json"

        (waterStartDateObject, waterEndDateObject) = Fort63Reader(ADCIRC_WATER_FILE=ADCIRC_WATER_FILE, STATIONS_FILE=STATIONS_FILE, ADCIRC_WATER_DATA_FILE=ADCIRC_WATER_DATA_FILE, BACKGROUND_AXIS=backgroundAxis).generateWindDataForStations()
#         waterStartDateObject = datetime.datetime(year=2022, month=12, day=20, hour=0, tzinfo=datetime.timezone.utc)
#         waterEndDateObject = datetime.datetime(year=2022, month=12, day=25, hour=0, tzinfo=datetime.timezone.utc)
        dataToGraph["WATER"] = ADCIRC_WATER_DATA_FILE
#         dataToGraph["DIFF"] = ADCIRC_DIFF_WATER_DATA_FILE
        if(args.stofs):
            STOFS_WATER_DATA_FILE = water_temp_directory + "stofs_water_data_file" + ".json"
            try:
                GetStofsWater(STATIONS_FILE=STATIONS_FILE, STOFS_WATER_DATA_FILE=STOFS_WATER_DATA_FILE, stofs=args.stofs,
                              startDateObject=waterStartDateObject, endDateObject=waterEndDateObject)
                dataToGraph["STOFS"] = STOFS_WATER_DATA_FILE
            except Exception as error:
                # NOAA posts each STOFS cycle some hours after its start; until then graph without it
                print("STOFS not available, graphing without it:", error, flush=True)
                stofsNote = NO_STOFS_NOTE

    print("args.stillwaterExists", args.stillwaterExists, flush=True)
    if(args.stillwaterExists):
        ADCIRC_STILLWATER_FILE = args.stillwater
        ADCIRC_STILLWATER_DATA_FILE = water_temp_directory + "adcirc_stillwater_data_file" + ".json"
        (stillwaterStartDateObject, stillwaterEndDateObject) = Fort63Reader(ADCIRC_WATER_FILE=ADCIRC_STILLWATER_FILE, STATIONS_FILE=STATIONS_FILE, ADCIRC_WATER_DATA_FILE=ADCIRC_STILLWATER_DATA_FILE, BACKGROUND_AXIS=backgroundAxis).generateWindDataForStations()
        dataToGraph["STILLWATER"] = ADCIRC_STILLWATER_DATA_FILE

    print("args.tidewaterExists", args.tidewaterExists, flush=True)
    if(args.tidewaterExists):
        ADCIRC_TIDEWATER_FILE = args.tidewater
        ADCIRC_TIDEWATER_DATA_FILE = water_temp_directory + "adcirc_tidewater_data_file" + ".json"
        (tidewaterStartDateObject, tidewaterEndDateObject) = Fort63Reader(ADCIRC_WATER_FILE=ADCIRC_TIDEWATER_FILE, STATIONS_FILE=STATIONS_FILE, ADCIRC_WATER_DATA_FILE=ADCIRC_TIDEWATER_DATA_FILE, BACKGROUND_AXIS=backgroundAxis).generateWindDataForStations()
        dataToGraph["TIDEWATER"] = ADCIRC_TIDEWATER_DATA_FILE

    print("args.stofsExists", args.stofsExists, flush=True)
    if(args.stofsExists):
        # STOFS-only run, no fort.63: NOAA's STOFS-2D-Global forecast takes the place of the ADCIRC
        # water series over the --startDate..--endDate window. (A fort.63 run adds STOFS as an extra
        # line through the --waterExists block above instead; that block is untouched by this one.)
        toDate = lambda text: datetime.datetime.strptime(text, "%Y%m%d%H").replace(tzinfo=datetime.timezone.utc)
        stofsStartDateObject = toDate(args.startDate) if args.startDate else datetime.datetime.now(datetime.timezone.utc).replace(minute=0, second=0, microsecond=0)
        stofsEndDateObject = toDate(args.endDate) if args.endDate else None
        stofsStitch = not args.stofs   # one named cycle or file is used as it is; otherwise the daily cycles are stitched
        STOFS_WATER_DATA_FILE = water_temp_directory + "stofs_water_data_file" + ".json"
        try:
            GetStofsWater(STATIONS_FILE=STATIONS_FILE, STOFS_WATER_DATA_FILE=STOFS_WATER_DATA_FILE, stofs=args.stofs or "auto",
                          startDateObject=stofsStartDateObject, endDateObject=stofsEndDateObject, stitch=stofsStitch)
        except Exception as error:
            # nothing to graph in this mode without STOFS; the other products still run
            print("STOFS not available for this period at this time, no STOFS graphs:", error, flush=True)
            stofsUnavailable = True
    if(args.stofsExists and not stofsUnavailable):
        dataToGraph["WATER"] = STOFS_WATER_DATA_FILE
        if(args.stofsTideExists):
            STOFS_TIDE_DATA_FILE = water_temp_directory + "stofs_tide_data_file" + ".json"
            try:
                GetStofsWater(STATIONS_FILE=STATIONS_FILE, STOFS_WATER_DATA_FILE=STOFS_TIDE_DATA_FILE, stofs=args.stofs or "auto",
                              startDateObject=stofsStartDateObject, endDateObject=stofsEndDateObject, product="htp", stitch=stofsStitch)
                dataToGraph["TIDEWATER"] = STOFS_TIDE_DATA_FILE
            except Exception as error:
                print("STOFS tide-only run not available, graphing without it:", error, flush=True)
                stofsNote = "No STOFS tide-only run for this period at this time"
        # The window actually written drives the NOAA fetch below and, unless a run.properties
        # was named explicitly, the graph banner (one left behind by an ADCIRC run is ignored)
        with open(STOFS_WATER_DATA_FILE) as stofsFile:
            stofsTimes = [time for station in json.load(stofsFile).values() for time in station["times"]]
        waterStartDateObject = datetime.datetime.fromtimestamp(min(stofsTimes), datetime.timezone.utc)
        waterEndDateObject = datetime.datetime.fromtimestamp(max(stofsTimes), datetime.timezone.utc)
        if not args.runProperties:
            stormBanner = ("NOAA STOFS-2D-Global\n" + waterStartDateObject.strftime("%Y-%m-%d %H:%M") + " \u2013 "
                           + waterEndDateObject.strftime("%Y-%m-%d %H:%M") + " UTC")
        print("STOFS window", waterStartDateObject, waterEndDateObject, flush=True)

    print("args.velocityExists", args.velocityExists, flush=True)
    if(args.velocityExists):
        ADCIRC_VELOCITY_FILE = args.velocity
        ADCIRC_VELOCITY_DATA_FILE = water_temp_directory + "adcirc_velocity_data_file" + ".json"
        (velocityStartDateObject, velocityEndDateObject) = Fort64Reader(ADCIRC_VELOCITY_FILE=ADCIRC_VELOCITY_FILE, STATIONS_FILE=STATIONS_FILE, ADCIRC_VELOCITY_DATA_FILE=ADCIRC_VELOCITY_DATA_FILE, BACKGROUND_AXIS=backgroundAxis).generateVelocityDataForStations()
        dataToGraph["VELOCITY"] = ADCIRC_VELOCITY_DATA_FILE

    print("args.meshExists", args.meshExists, flush=True)
    if(args.meshExists):
        ADCIRC_MESH_FILE = args.mesh
#         ADCIRC_WATER_DATA_FILE = water_temp_directory + "sandy_deb_adcirc_water_data_file" + ".json"
#         ADCIRC_DIFF_WATER_DATA_FILE = water_temp_directory + "sandy_deb_adcirc_water_data_file" + ".json"

        ADCIRC_MESH_DATA_FILE = water_temp_directory + "adcirc_elevation_data_file" + ".json"

        Fort14Reader(ADCIRC_MESH_FILE=ADCIRC_MESH_FILE, STATIONS_FILE=STATIONS_FILE, ADCIRC_MESH_DATA_FILE=ADCIRC_MESH_DATA_FILE, BACKGROUND_AXIS=backgroundAxis).generateMeshDataForStations()
#         waterStartDateObject = datetime.datetime(year=2018, month=2, day=28, hour=5)
#         waterEndDateObject = datetime.datetime(year=2018, month=3, day=4, hour=5)
        dataToGraph["MESH"] = ADCIRC_MESH_DATA_FILE
#         dataToGraph["DIFF"] = ADCIRC_DIFF_WATER_DATA_FILE 
        
    print("args.wavesExists", args.wavesExists, flush=True)
    if(args.wavesExists):
        print("Generating Wave Graphs!", flush=True)
#         wave_temp_directory = "/project/pi_iginis_uri_edu/pranav_sai_uri_edu/post_output/wave_temp/"
    
    #     Create temp and graphs directories
        if not os.path.exists(wave_temp_directory):
            os.makedirs(wave_temp_directory)
        
        print("Loading NetCDF file!", flush=True)
        WAVE_SWH_FILE = args.waveswh 
        WAVE_MWD_FILE = args.wavemwd
        WAVE_MWP_FILE = args.wavemwp
        WAVE_PWP_FILE = args.wavepwp
        WAVE_RAD_FILE = args.waverad
        WAVE_SWH_DATA_FILE = wave_temp_directory + "wave_swh_data_file" + ".json"
        WAVE_MWD_DATA_FILE = wave_temp_directory + "wave_mwd_data_file" + ".json"
        WAVE_MWP_DATA_FILE = wave_temp_directory + "wave_mwp_data_file" + ".json"
        WAVE_PWP_DATA_FILE = wave_temp_directory + "wave_pwp_data_file" + ".json"
        WAVE_RAD_DATA_FILE = wave_temp_directory + "wave_rad_data_file" + ".json"
        (waveStartDateObject, waveEndDateObject) = WaveReader(
            WAVE_SWH_FILE=WAVE_SWH_FILE,
            WAVE_MWD_FILE=WAVE_MWD_FILE,
            WAVE_MWP_FILE=WAVE_MWP_FILE,
            WAVE_PWP_FILE=WAVE_PWP_FILE,
            WAVE_RAD_FILE=WAVE_RAD_FILE,
            STATIONS_FILE=STATIONS_FILE, 
            WAVE_SWH_DATA_FILE=WAVE_SWH_DATA_FILE,
            WAVE_MWD_DATA_FILE=WAVE_MWD_DATA_FILE,
            WAVE_MWP_DATA_FILE=WAVE_MWP_DATA_FILE,
            WAVE_PWP_DATA_FILE=WAVE_PWP_DATA_FILE,
            WAVE_RAD_DATA_FILE=WAVE_RAD_DATA_FILE,
            BACKGROUND_AXIS=backgroundAxis).generateWaveDataForStations()
        
#         waveStartDateObject = datetime.datetime(year=2023, month=12, day=15, hour=0, tzinfo=datetime.timezone.utc)
#         waveEndDateObject = datetime.datetime(year=2023, month=12, day=20, hour=0, tzinfo=datetime.timezone.utc)
        # Only the wave products whose file was given; Grapher reads each data file it is handed
        dataToGraph["SWH"] = WAVE_SWH_DATA_FILE
        if(WAVE_MWD_FILE):
            dataToGraph["MWD"] = WAVE_MWD_DATA_FILE
        if(WAVE_MWP_FILE):
            dataToGraph["MWP"] = WAVE_MWP_DATA_FILE
        if(WAVE_PWP_FILE):
            dataToGraph["PWP"] = WAVE_PWP_DATA_FILE
#         dataToGraph["RAD"] = WAVE_RAD_DATA_FILE
        
    if args.windFigureExists and not (args.gfsExists or args.fort74Exists or args.postExists):
        print("--windFigureExists needs a wind run (--wind with --gfsExists, --fort74Exists or --postExists); "
              "no wind figure will be drawn", flush=True)
    if args.surgeExists and not args.obsExists:
        # the NOAA predicted tide comes with the observation download
        print("--surgeExists needs the NOAA tide predictions; turning on --obsExists", flush=True)
        args.obsExists = True
    print("args.obsExists", args.obsExists, flush=True)
    if(args.obsExists):
        if(args.gfsExists or args.fort74Exists or args.postExists):
            print("Parsed start and end date from netCDF, ", windStartDateObject, windEndDateObject, flush=True)
            OBS_WIND_DATA_FILE = wind_temp_directory + "obs_wind_data_file" + ".json"
            GetBuoyWind(STATIONS_FILE=STATIONS_FILE, OBS_WIND_DATA_FILE=OBS_WIND_DATA_FILE, startDateObject=windStartDateObject, endDateObject=windEndDateObject)
            dataToGraph["OBS"] = OBS_WIND_DATA_FILE
        
        if(args.rainExists):
            print("Parsed start and end date from netCDF, ", rainStartDateObject, rainEndDateObject, flush=True)
            OBS_RAIN_DATA_FILE = wind_temp_directory + "obs_rain_data_file" + ".json"
            GetObsRain(STATIONS_FILE=STATIONS_FILE, OBS_RAIN_DATA_FILE=OBS_RAIN_DATA_FILE, startDateObject=rainStartDateObject, endDateObject=rainEndDateObject)
            dataToGraph["GAUGE"] = OBS_RAIN_DATA_FILE
            
        if(args.waterExists or (args.stofsExists and not stofsUnavailable)):
            print("Parsed start and end date from netCDF, ", waterStartDateObject, waterEndDateObject, flush=True)
            OBS_WATER_DATA_FILE = wind_temp_directory + "obs_water_data_file" + ".json"
            GetBuoyWater(STATIONS_FILE=STATIONS_FILE, OBS_WATER_DATA_FILE=OBS_WATER_DATA_FILE, startDateObject=waterStartDateObject, endDateObject=waterEndDateObject,
                         usePredicted=bool(args.obsPredicted))
            dataToGraph["TIDE"] = OBS_WATER_DATA_FILE
        if(args.meshExists):
            print("Calling get observational elevation data", flush=True)
            OBS_ASSET_DATA_FILE = wind_temp_directory + "obs_elevation_data_file" + ".json"
            GetObsElevation(STATIONS_FILE=STATIONS_FILE, OBS_ASSET_DATA_FILE=OBS_ASSET_DATA_FILE)
            dataToGraph["ASSET"] = OBS_ASSET_DATA_FILE
        if(args.wavesExists):
            print("Parsed start and end date from netCDF, ", waveStartDateObject, waveEndDateObject, flush=True)
            OBS_WAVE_DATA_FILE = wind_temp_directory + "obs_wave_data_file" + ".json"
            GetBuoyWaves(STATIONS_FILE=STATIONS_FILE, OBS_WAVE_DATA_FILE=OBS_WAVE_DATA_FILE, startDateObject=waveStartDateObject, endDateObject=waveEndDateObject)
#             This wave observational file will contain the observational data in correct format for three types of observational data,
#           significant wave height, mean wave direction, and mean wave period
            dataToGraph["BUOY"] = OBS_WAVE_DATA_FILE
            
    if(args.generateRunup):
        if(args.wavesExists and args.meshExists):
            RUNUP_DATA_FILE = wind_temp_directory + "runup_data_file.json"
            GetRunup(
                STATIONS_FILE = STATIONS_FILE,
                ADCIRC_WATER_DATA_FILE=dataToGraph["WATER"], 
                WAVE_SWH_DATA_FILE=dataToGraph["SWH"],
                WAVE_MWD_DATA_FILE=dataToGraph["MWD"],
                WAVE_PWP_DATA_FILE=dataToGraph["PWP"],
                ADCIRC_MESH_DATA_FILE=dataToGraph["MESH"],
                ADCIRC_STILLWATER_DATA_FILE=dataToGraph["STILLWATER"],
                ADCIRC_TIDEWATER_DATA_FILE=dataToGraph["TIDEWATER"],
                RUNUP_DATA_FILE = RUNUP_DATA_FILE
            )
            dataToGraph["RUNUP"] = RUNUP_DATA_FILE
        else:
            print("Missing one or more data files needed for runup calculation!")
#             
#     Grapher(graphObs=args.obs, graphRain=False, WIND_TYPE="POST", OBS_WIND_DATA_FILE=OBS_WIND_DATA_FILE, STATIONS_FILE=STATIONS_FILE, WIND_DATA_FILE=POST_WIND_DATA_FILE, RAIN_DATA_FILE=GFS_RAIN_DATA_FILE).generateGraphs()
        
#     print("Parsed start and end date from netCDF, ", startDateObject, endDateObject)
    Grapher(
        dataToGraph=dataToGraph, 
        STATIONS_FILE=STATIONS_FILE, 
        backgroundMap=backgroundMap,
        backgroundAxis=backgroundAxis,
        titlePrefix=titlePrefix,
        stormBanner=stormBanner,
        obsWaterLabel="NOAA Predicted Tide" if args.obsPredicted else "NOAA Observed",
        waterLabel="NOAA STOFS" if args.stofsExists else "ADCIRC",
        tidewaterLabel="STOFS Tide Only" if args.stofsExists else "ADCIRC Tide Only",
        plotPredictions=bool(args.stofsExists and args.obsExists and not args.obsPredicted),
        plotSurge=bool(args.surgeExists and not args.stofsExists and not args.obsPredicted),
        stofsNote=stofsNote,
        windFigure=bool(args.windFigureExists)).generateGraphs()

if __name__ == "__main__":
    with RunLog():      # graphs/graph_run.log, or --logFile
        main()
