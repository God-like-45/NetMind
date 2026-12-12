"""
Test suite root configuration.

conftest.py is automatically loaded by pytest before any tests run.
Provides shared fixtures available to all test modules.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from dotenv import load_dotenv
from fastapi.testclient import TestClient

# Real database credentials come from the repo .env. The defaults below only fill gaps,
# so a hardcoded test password cannot override the working local one.
load_dotenv(Path(__file__).resolve().parents[2] / ".env")


@pytest.fixture
def client():
    from netmind.app import create_app

    app = create_app()
    with TestClient(app) as c:
        yield c


# ─── Override environment before any imports that read settings ──────────────
# These must be set before the application creates settings objects.
os.environ.setdefault("POSTGRES_PASSWORD", "test_password")
os.environ["POSTGRES_HOST"] = "localhost"
# The test database exists (see README/Makefile), but the role is the normal app role.
# A non-existent role made every DB-backed test fail at connect time.
os.environ.setdefault("POSTGRES_DB", "netmind_test")
os.environ.setdefault("POSTGRES_USER", "netmind")
os.environ.setdefault("REDIS_HOST", "localhost")
os.environ.setdefault("JWT_SECRET_KEY", "test_secret_key_for_testing_only_not_for_production")
os.environ.setdefault("APP_ENV", "development")


@pytest.fixture(autouse=True)
def clear_settings_cache() -> None:
    """
    Clear lru_cache on settings functions before each test.

    Ensures environment variable changes between tests take effect.
    """
    from netmind.core.config import (
        get_jwt_settings,
        get_kafka_settings,
        get_mlflow_settings,
        get_ollama_settings,
        get_postgres_settings,
        get_redis_settings,
        get_settings,
    )

    get_settings.cache_clear()
    get_postgres_settings.cache_clear()
    get_redis_settings.cache_clear()
    get_kafka_settings.cache_clear()
    get_jwt_settings.cache_clear()
    get_ollama_settings.cache_clear()
    get_mlflow_settings.cache_clear()
