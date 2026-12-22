import requests
from api.routers import health

print(health.check(), requests)
