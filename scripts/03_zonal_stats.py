"""
03_zonal_stats.py - Wine Atlas 2026

Terrain statistics at three levels, all from the EPSG:3310 rasters made by 02_prep.py:
  1. Each vineyard field             -> layer 'vineyard_stats'
  2. All vineyard land in each AVA   -> 'vin_' columns  } layer 'ava_profiles'
  3. Each AVA's whole area           -> 'ava_' columns  } + output/ava_profiles.csv

Comparing 2 with 3 shows which terrain growers choose within each AVA.
Nested AVAs are handled: a vineyard inside Oakville also counts toward Napa Valley.

Aspect is summarized from northness/eastness means (circular mean), never averaged directly.

Run from the project folder, with the wineatlas environment active:
    python scripts/03_zonal_stats.py
"""
import warnings
from pathlib import Path

import geopandas as gpd
import numpy as np
from exactextract import exact_extract

warnings.filterwarnings("ignore", category=UserWarning)

# ------------------------------------------------------------------ paths
try:
    ROOT = Path(__file__).resolve().parents[1]
except NameError:  # running cell by cell in VS Code
    ROOT = Path.home() / "Desktop" / "Wine_Atlas_2026"

PROC = ROOT / "data" / "processed"
OUT = ROOT / "output"
OUT.mkdir(exist_ok=True)
GPKG = PROC / "wine_atlas.gpkg"
SQM_PER_ACRE = 4046.8564224

RASTERS = {
    "elev":  PROC / "dem_3310.tif",        # meters
    "slope": PROC / "slope_3310.tif",      # degrees
    "north": PROC / "northness_3310.tif",  # +1 north, -1 south
    "east":  PROC / "eastness_3310.tif",   # +1 east,  -1 west
}
FULL = ["mean", "stdev", "min", "max", "quantile(q=0.1)", "quantile(q=0.9)"]
OPS = {"elev": FULL, "slope": FULL, "north": ["mean"], "east": ["mean"]}


def zonal(gdf, id_col, prefix):
    """Run every raster's statistics for each polygon; columns get a prefix."""
    out = gdf[[id_col]].copy()
    for label, path in RASTERS.items():
        print(f"    {prefix or 'field_'}{label} ...")
        df = exact_extract(str(path), gdf, OPS[label],
                           include_cols=[id_col], output="pandas")
        df.columns = [c if c == id_col else f"{prefix}{label}_{c}" for c in df.columns]
        out = out.merge(df, on=id_col, how="left")
    return out


def add_aspect(df, prefix):
    """Circular mean aspect (0-360, 0 = north) and consistency R (0-1)."""
    n, e = df[f"{prefix}north_mean"], df[f"{prefix}east_mean"]
    df[f"{prefix}aspect_mean"] = (np.degrees(np.arctan2(e, n)) + 360) % 360
    df[f"{prefix}aspect_R"] = np.hypot(e, n)   # 1 = one direction, 0 = every direction
    return df


# ------------------------------------------------------------------ load
print("Loading layers")
avas = gpd.read_file(GPKG, layer="avas")
vin = gpd.read_file(GPKG, layer="vineyards")

# Drop the few fields flagged A (abandoned); '*' is DWR's blank placeholder
vin = vin[vin["SPECOND2"].fillna("").str.strip() != "A"].reset_index(drop=True)
vin["vid"] = np.arange(len(vin))          # guaranteed-unique id for joins
print(f"  {len(avas)} AVAs, {len(vin):,} vineyard fields")


# ------------------------------------------------------------------ 1. each vineyard field
print("\n1. Stats for each vineyard field")
fstats = add_aspect(zonal(vin, "vid", ""), "")
vin_out = vin.merge(fstats, on="vid")
vin_out.to_file(GPKG, layer="vineyard_stats", driver="GPKG")
print(f"  saved layer 'vineyard_stats'")


# ------------------------------------------------------------------ 2. vineyard land per AVA
print("\n2. Vineyard land within each AVA")
pieces = gpd.overlay(vin[["vid", "geometry"]], avas[["ava_id", "geometry"]],
                     how="intersection", keep_geom_type=True)
pieces["acres"] = pieces.area / SQM_PER_ACRE

counts = pieces.groupby("ava_id").agg(
    vin_fields=("vid", "nunique"),
    vin_acres=("acres", "sum"),
    vin_median_field_acres=("acres", "median"),
).reset_index()

vin_by_ava = pieces.dissolve(by="ava_id").reset_index()[["ava_id", "geometry"]]
vstats = add_aspect(zonal(vin_by_ava, "ava_id", "vin_"), "vin_")


# ------------------------------------------------------------------ 3. whole AVA
print("\n3. Whole-AVA terrain")
astats = add_aspect(zonal(avas, "ava_id", "ava_"), "ava_")


# ------------------------------------------------------------------ combine
print("\nBuilding AVA profiles")
prof = (avas.merge(astats, on="ava_id", how="left")
            .merge(counts, on="ava_id", how="left")
            .merge(vstats, on="ava_id", how="left"))

prof[["vin_fields", "vin_acres"]] = prof[["vin_fields", "vin_acres"]].fillna(0)
prof["pct_planted"] = 100 * prof["vin_acres"] / prof["ava_acres"]

# What growers choose: vineyard land minus the AVA as a whole
prof["sel_elev_m"] = prof["vin_elev_mean"] - prof["ava_elev_mean"]
prof["sel_slope_deg"] = prof["vin_slope_mean"] - prof["ava_slope_mean"]
prof["sel_northness"] = prof["vin_north_mean"] - prof["ava_north_mean"]

# Percentile rank among AVAs that have vineyards (0-100)
for col in ["vin_elev_mean", "vin_slope_mean", "vin_north_mean",
            "vin_acres", "pct_planted"]:
    prof[f"pctl_{col}"] = (prof[col].where(prof["vin_acres"] > 0)
                           .rank(pct=True) * 100).round()

prof.to_file(GPKG, layer="ava_profiles", driver="GPKG")

long_text = ["boundary_description", "used_maps", "approved_maps",
             "cfr_revision_history"]
(prof.drop(columns=["geometry"] + [c for c in long_text if c in prof.columns])
     .round(3)
     .to_csv(OUT / "ava_profiles.csv", index=False))

# ------------------------------------------------------------------ summary
have = prof[prof["vin_acres"] > 0]
print(f"\n{len(have)} of {len(prof)} AVAs contain mapped vineyards")
cols = ["name", "vin_acres", "pct_planted", "vin_elev_mean",
        "vin_slope_mean", "vin_aspect_mean", "sel_northness"]
print(have.sort_values("vin_acres", ascending=False)[cols]
          .head(12).round(1).to_string(index=False))
print("\nSaved: layer 'ava_profiles' in wine_atlas.gpkg, and output/ava_profiles.csv")