import sys
import os
from fastapi.testclient import TestClient

sys.path.append("/home/przemoerb/Documents/Magisterka/Project")
from backend.api import app

client = TestClient(app)

response = client.get("/api/health")
print("Health status:", response.status_code, response.json())

response = client.get("/api/boundary")
print("Boundary status:", response.status_code)

response = client.get("/api/grid")
print("Grid status:", response.status_code)
# Optionally check simulate (might be slow)
response = client.post("/api/simulate", json={"trafficFactor": 1.2})
print("Simulate status:", response.status_code)
