import os
import requests
import geopandas as gpd

base_dir = '/home/przemoerb/Documents/Magisterka/Project/data'
src_dir = os.path.join(base_dir, 'dem-rejurb-rejstat-shp')
dst_dir = os.path.join(base_dir, 'wroclaw')
os.makedirs(dst_dir, exist_ok=True)

# 1. Pobranie poligonu Wrocławia z OSM (Nominatim API)
print("Pobieranie granic Wrocławia z OpenStreetMap...")
url = "https://nominatim.openstreetmap.org/search?city=Wrocław&country=Poland&format=geojson&polygon_geojson=1"
headers = {'User-Agent': 'Magisterka-Wroclaw-Data-Filter'}
response = requests.get(url, headers=headers)
data = response.json()

# Stworzenie GeoDataFrame z wynikami Nominatim (pierwszy wynik to całe miasto Wrocław)
wroclaw_poly_wgs84 = gpd.GeoDataFrame.from_features(data['features'], crs="EPSG:4326").head(1)

# 2. Przetwarzanie REJSTAT
print("Przetwarzanie Rejonów Statystycznych (REJSTAT)...")
gdf_stat = gpd.read_file(os.path.join(src_dir, 'REJSTAT_20251231.shp'))

# Transformacja poligonu Wrocławia do polskiego układu (PUWG 2000), w którym są dane GUS
wroclaw_poly_stat_crs = wroclaw_poly_wgs84.to_crs(gdf_stat.crs)

# Filtr przestrzenny (Spatial Join) - zostawiamy tylko te rejony, których granice przecinają się z Wrocławiem
wroclaw_stat = gpd.sjoin(gdf_stat, wroclaw_poly_stat_crs[['geometry']], how='inner', predicate='intersects').drop(columns=['index_right'])

# Zostawiamy tylko najważniejsze kolumny dla modelu
kolumny_stat = ['REJON', 'SUMA', 'LUD_NA_KM2', 'geometry']
wroclaw_stat = wroclaw_stat[kolumny_stat]

# Transformacja na uniwersalny system WGS84, żeby ładnie współgrało z OSMnx i H3
wroclaw_stat = wroclaw_stat.to_crs(epsg=4326)
wroclaw_stat.to_file(os.path.join(dst_dir, 'rejstat_wroclaw_4326.shp'))
print(f"Zapisano REJSTAT: {len(wroclaw_stat)} rejonów we Wrocławiu.")

# 3. Przetwarzanie REJURB
print("Przetwarzanie Obwodów Spisowych (REJURB)...")
gdf_urb = gpd.read_file(os.path.join(src_dir, 'REJURB_20251231.shp'))
wroclaw_poly_urb_crs = wroclaw_poly_wgs84.to_crs(gdf_urb.crs)

wroclaw_urb = gpd.sjoin(gdf_urb, wroclaw_poly_urb_crs[['geometry']], how='inner', predicate='intersects').drop(columns=['index_right'])

# Sprawdzamy jakie kolumny są dostępne i zachowujemy te same
kolumny_urb = ['REJON', 'SUMA', 'LUD_NA_KM2', 'geometry']
kolumny_urb_dostepne = [col for col in kolumny_urb if col in wroclaw_urb.columns]
if 'geometry' not in kolumny_urb_dostepne:
    kolumny_urb_dostepne.append('geometry')
wroclaw_urb = wroclaw_urb[kolumny_urb_dostepne]

wroclaw_urb = wroclaw_urb.to_crs(epsg=4326)
wroclaw_urb.to_file(os.path.join(dst_dir, 'rejurb_wroclaw_4326.shp'))
print(f"Zapisano REJURB: {len(wroclaw_urb)} obwodów we Wrocławiu.")
print("Wszystko zrobione! Pliki czekają w folderze data/wroclaw/")
