# %% Paths
from pathlib import Path
import geopandas as gpd
import pyogrio
import rasterio

raw = Path.home() / "Desktop" / "Wine Atlas 2026" / "data" / "raw"
ava_path = next((raw / "AVAs").glob("*.geojson"))
gdb_path = next((raw / "Crops").glob("*.gdb"))
dem_path = next((raw / "DEM").glob("*.tif"))
print(ava_path.name, gdb_path.name, dem_path.name, sep="\n")

# %% AVAs
avas = gpd.read_file(ava_path)
print("CRS:", avas.crs)
print("Features:", len(avas), "| Unique names:", avas["name"].nunique())
print("Invalid geometries:", (~avas.is_valid).sum())
print("Columns:", list(avas.columns))

for name in ["Contra Costa", "Comptche", "Yucaipa Valley",
             "San Luis Rey", "Crystal Springs of Napa Valley"]:
    print(f"  {name}: {name in avas['name'].values}")

# %% Crop geodatabase: what layers are inside?
for layer, geom_type in pyogrio.list_layers(gdb_path):
    print(layer, geom_type)

# %% Crop layer details (change the layer name if needed)
crop_layer = pyogrio.list_layers(gdb_path)[0][0]
info = pyogrio.read_info(gdb_path, layer=crop_layer)
print("Layer:", crop_layer)
print("CRS:", info["crs"])
print("Features:", info["features"])
print("Fields:", list(info["fields"]))

# %% Crop attributes only (skips geometry, so it loads fast)
crops = gpd.read_file(gdb_path, layer=crop_layer, ignore_geometry=True)
class_cols = [c for c in crops.columns
              if any(k in c.upper() for k in ["CLASS", "CROP", "SUBCL"])]
for c in class_cols:
    print(f"\n--- {c} ---")
    print(crops[c].value_counts().head(25))

# %% DEM
with rasterio.open(dem_path) as src:
    print("CRS:", src.crs)
    print("Size:", src.width, "x", src.height)
    print("Cell size:", src.res)
    print("NoData:", src.nodata, "| Data type:", src.dtypes[0])