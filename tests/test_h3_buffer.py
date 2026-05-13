import geopandas as gpd
import pandas as pd
import h3
import osmnx as ox

from backend.geo.road_graph import get_wroclaw_polygon

polygon = get_wroclaw_polygon()

# without buffer
coords = list(polygon.exterior.coords)
h3_polygon = h3.LatLngPoly([(lat, lng) for lng, lat in coords])
hex_set1 = h3.polygon_to_cells(h3_polygon, 8)

# with buffer
buffered_poly = polygon.buffer(0.01) # ~1km
coords2 = list(buffered_poly.exterior.coords)
h3_polygon2 = h3.LatLngPoly([(lat, lng) for lng, lat in coords2])
hex_set2 = h3.polygon_to_cells(h3_polygon2, 8)

print(f"Without buffer: {len(hex_set1)} hexes")
print(f"With buffer: {len(hex_set2)} hexes")
