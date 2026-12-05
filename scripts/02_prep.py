"""
02_prep.py - Wine Atlas 2026

Prepares every input in California Albers (EPSG:3310, meters):
  DEM          -> dem_3310.tif, slope_3310.tif, aspect_3310.tif,
                  northness_3310.tif, eastness_3310.tif
  AVAs + crops -> wine_atlas.gpkg with layers 'avas' and 'vineyards'

Run from the project folder, with the wineatlas environment active:
    python scripts/02_prep.py

Steps whose output already exists are skipped, so reruns are fast.
Delete an output file to force that step to run again.
"""
import subprocess
import warnings
from pathlib import Path

import geopandas as gpd
import numpy as np
import pyogrio

# The crop .gdb stores M values on its vertices; GDAL drops them. Harmless.
warnings.filterwarnings("ignore", message="Measured")

# ------------------------------------------------------------------ paths
try:
    ROOT = Path(__file__).resolve().parents[1]
except NameError:  # running cell by cell in VS Code
    ROOT = Path.home() / "Desktop" / "Wine Atlas 2026"

RAW = ROOT / "data" / "raw"
PROC = ROOT / "data" / "processed"
PROC.mkdir(parents=True, exist_ok=True)

ava_path = next((RAW / "AVAs").glob("*.geojson"))
gdb_path = next((RAW / "Crops").glob("*.gdb"))
dem_path = next((RAW / "DEM").glob("*.tif"))

CRS = "EPSG:3310"              # California Albers, meters
SQM_PER_ACRE = 4046.8564224
GPKG = PROC / "wine_atlas.gpkg"

dem_3310 = PROC / "dem_3310.tif"
slope_3310 = PROC / "slope_3310.tif"
aspect_3310 = PROC / "aspect_3310.tif"
north_3310 = PROC / "northness_3310.tif"
east_3310 = PROC / "eastness_3310.tif"

# Compressed, tiled GeoTIFFs keep the statewide rasters to a manageable size
CO = ["-co", "COMPRESS=DEFLATE", "-co", "TILED=YES", "-co", "BIGTIFF=IF_SAFER"]
CALC_CO = ["--co", "COMPRESS=DEFLATE", "--co", "TILED=YES", "--co", "BIGTIFF=IF_SAFER"]


def run(cmd, out):
    """Run a GDAL command-line tool unless its output already exists."""
    out = Path(out)
    if out.exists():
        print(f"  skip (exists): {out.name}")
        return
    print(f"  {cmd[0]} -> {out.name} ...")
    subprocess.run([str(c) for c in cmd], check=True)


def fix_geometries(gdf):
    """Repair invalid polygons; buffer(0) keeps them as (Multi)Polygons."""
    bad = ~gdf.is_valid
    if bad.any():
        print(f"  repairing {bad.sum()} invalid geometries")
        gdf.loc[bad, "geometry"] = gdf.loc[bad].buffer(0)
    return gdf


# ------------------------------------------------------------------ 1. DEM
print("\n1. Terrain rasters")

# Reproject the 1 arc-second DEM to 30 m cells in California Albers.
# Bilinear resampling is right for continuous elevation values.
run(["gdalwarp",
     "-t_srs", CRS, "-tr", "30", "30", "-tap",
     "-r", "bilinear",
     "-srcnodata", "32767", "-dstnodata", "32767",
     "-multi", "-wo", "NUM_THREADS=ALL_CPUS",
     *CO, dem_path, dem_3310], dem_3310)

# Slope in degrees
run(["gdaldem", "slope", dem_3310, slope_3310, "-compute_edges", *CO], slope_3310)

# Aspect in degrees clockwise from north; flat cells become NoData (-9999)
run(["gdaldem", "aspect", dem_3310, aspect_3310, "-compute_edges", *CO], aspect_3310)

# Northness (+1 north, -1 south) and eastness (+1 east, -1 west).
# NoData (flat) cells in the aspect raster stay NoData.
run(["gdal_calc.py", "-A", aspect_3310, "--outfile", north_3310,
     "--calc", "cos(radians(A))", "--type", "Float32",
     "--NoDataValue", "-9999", "--quiet", *CALC_CO], north_3310)
run(["gdal_calc.py", "-A", aspect_3310, "--outfile", east_3310,
     "--calc", "sin(radians(A))", "--type", "Float32",
     "--NoDataValue", "-9999", "--quiet", *CALC_CO], east_3310)


# ------------------------------------------------------------------ 2. AVAs
print("\n2. AVAs")
avas = gpd.read_file(ava_path)

crystal = avas["name"].str.contains("Crystal", case=False, na=False)
print(f"  {len(avas)} AVAs | Crystal Springs present: {crystal.any()}")

avas = fix_geometries(avas.to_crs(CRS))
avas["ava_acres"] = avas.area / SQM_PER_ACRE
avas.to_file(GPKG, layer="avas", driver="GPKG")
print(f"  saved layer 'avas' -> {GPKG.name}")


# ------------------------------------------------------------------ 3. Vineyards
print("\n3. Vineyards from the DWR crop map")
layer = pyogrio.list_layers(gdb_path)[0][0]
keep = ["UniqueID", "COUNTY", "REGION", "ACRES", "MAIN_CROP",
        "MAIN_CROP_DATE", "SPECOND2", "IRR_TYP2PA", "YR_PLANTED", "DataStatus"]

crops = gpd.read_file(gdb_path, layer=layer, columns=keep)
print(f"  {len(crops):,} crop fields read from layer '{layer}'")

# Text codes carry stray spaces (' V'); '**' and '****' mean no data
text_cols = crops.select_dtypes(include="object").columns
for c in text_cols:
    crops[c] = crops[c].str.strip()
crops[text_cols] = crops[text_cols].replace({"**": np.nan, "****": np.nan})

vin = crops[crops["MAIN_CROP"] == "V"].copy()
del crops

vin["geometry"] = vin.geometry.force_2d()       # drop Z/M values
vin = fix_geometries(vin.to_crs(CRS))
vin["vin_acres"] = vin.area / SQM_PER_ACRE
vin = vin.rename(columns={"UniqueID": "vin_id"})

print(f"  {len(vin):,} vineyard fields, {vin['vin_acres'].sum():,.0f} acres")
print("  Special condition codes on vineyards (SPECOND2):")
print(vin["SPECOND2"].value_counts(dropna=False).head(10).to_string())

vin.to_file(GPKG, layer="vineyards", driver="GPKG")
print(f"  saved layer 'vineyards' -> {GPKG.name}")

print("\nDone. Outputs are in data/processed/")