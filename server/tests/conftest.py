import os
import uuid

import psycopg
import pytest
import storage
from fastapi.testclient import TestClient
from main import app


@pytest.fixture(scope="session")
def client(tmp_path_factory):
    os.environ["MUNINN_PROFILE"] = "manual"
    import vectors

    vectors.start = lambda: None
    schema = "test_" + uuid.uuid4().hex
    with psycopg.connect(autocommit=True) as db:
        db.execute(f"CREATE SCHEMA {schema}")
        os.environ["PGOPTIONS"] = f"-c search_path={schema}"
        storage.ROOT = tmp_path_factory.mktemp("files")
        try:
            with TestClient(app, base_url="http://testserver/api/v1/") as session:
                yield session
        finally:
            os.environ.pop("PGOPTIONS")
            db.execute(f"DROP SCHEMA {schema} CASCADE")
