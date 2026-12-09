import os

os.environ["APP_ENV"] = "test"
os.environ["JWT_SECRET_KEY"] = "a" * 64
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["TRUSTED_HOSTS"] = "testserver,localhost"
os.environ["CORS_ORIGINS"] = "http://localhost:8080"

import pytest
from fastapi.testclient import TestClient

from backend_placeholder import placeholder  # replaced below
