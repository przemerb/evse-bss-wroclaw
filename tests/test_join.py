import geopandas as gpd
import pandas as pd
import h3
import time
from shapely.geometry import Polygon

print("Loading...")
hex_df = pd.read_parquet('data/cache/h3_hexagons.parquet')
rejstat = gpd.read_file('data/wroclaw/rejstat_wroclaw_4326.shp')
rejstat = rejstat.to_crs(epsg=2180) # Local metric CRS for area calculations
rejstat['tract_area'] = rejstat.geometry.area

hex_polygons = []
for _, row in hex_df.iterrows():
    boundary = h3.cell_to_boundary(row["h3_index"])
    coords = [(lng, lat) for lat, lng in boundary]
    coords.append(coords[0])
    hex_polygons.append(Polygon(coords))

hex_gdf = gpd.GeoDataFrame(hex_df, geometry=hex_polygons, crs="EPSG:4326")
hex_gdf = hex_gdf.to_crs(epsg=2180)

t0 = time.time()
print("Intersecting...")
# Use overlay for intersection
intersections = gpd.overlay(hex_gdf, rejstat, how='intersection')
intersections['overlap_area'] = intersections.geometry.area
intersections['allocated_pop'] = (intersections['overlap_area'] / intersections['tract_area']) * intersections['SUMA']

agg = intersections.groupby('h3_index').agg(
    population=('allocated_pop', 'sum'),
).reset_index()

print("Time:", time.time() - t0)
print(agg[agg['h3_index'] == '881e2040e9fffff'])

