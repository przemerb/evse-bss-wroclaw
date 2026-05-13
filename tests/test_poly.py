from backend.geo.road_graph import get_wroclaw_boundary
gdf = get_wroclaw_boundary()
geom = gdf.geometry.iloc[0]
print(geom.geom_type)
if geom.geom_type == 'MultiPolygon':
    for i, p in enumerate(geom.geoms):
        print(f"Polygon {i} area:", p.area)
