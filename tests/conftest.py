import os
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient as FastAPITestClient

_test_directory = tempfile.TemporaryDirectory(prefix="excel-ai-assistant-tests-")
_test_root = Path(_test_directory.name)
os.environ["DATABASE_URL"] = f"sqlite:///{(_test_root / 'test.db').as_posix()}"
os.environ["STORAGE_ROOT"] = str(_test_root / "storage")
os.environ["CORS_ORIGINS"] = "http://localhost:5173,http://127.0.0.1:5173,http://tauri.localhost"
os.environ["APP_PASSWORD"] = "test-only-password-not-for-use"


class UnauthenticatedTestClient(FastAPITestClient):
    def __init__(self, app, **kwargs):
        kwargs.setdefault("client", ("127.0.0.1", 50000))
        super().__init__(app, **kwargs)


class TestClient(UnauthenticatedTestClient):
    def __init__(self, app, **kwargs):
        super().__init__(app, **kwargs)
        response = super().post(
            "/api/auth/login",
            json={"password": os.environ["APP_PASSWORD"]},
        )
        if response.status_code != 200:
            raise RuntimeError("Could not authenticate test client.")
        self.headers.update({"Authorization": f"Bearer {response.json()['access_token']}"})


def pytest_sessionstart(session):
    from backend.app.core.config import settings
    from backend.app.core.database import engine

    if Path(engine.url.database).resolve() != (_test_root / "test.db").resolve():
        raise RuntimeError("Tests must use the temporary SQLite database.")
    if settings.storage_path.resolve() != (_test_root / "storage").resolve():
        raise RuntimeError("Tests must use temporary storage.")


def pytest_sessionfinish(session, exitstatus):
    from backend.app.core.database import engine

    engine.dispose()
    _test_directory.cleanup()
