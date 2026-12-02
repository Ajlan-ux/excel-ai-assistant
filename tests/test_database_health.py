import logging
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import OperationalError

from backend.app.main import render_health


class FakeDatabaseDriverError(Exception):
    sqlstate = "28P01"


class FakeMariaDBDriverError(Exception):
    def __init__(self, message):
        super().__init__(1045, message)


@pytest.mark.parametrize(
    ("driver_error", "expected_code", "expected_category"),
    [
        (
            FakeDatabaseDriverError(
                "password authentication failed; password=secret-marker"
            ),
            "28P01",
            "authentication_failed",
        ),
        (
            FakeMariaDBDriverError(
                "Access denied for user; password=secret-marker"
            ),
            "1045",
            "authentication_failed",
        ),
    ],
)
def test_health_failure_logs_only_safe_database_diagnostics(
    caplog, driver_error, expected_code, expected_category
):
    db = Mock()
    db.execute.side_effect = OperationalError("SELECT 1", {}, driver_error)

    with caplog.at_level(logging.ERROR, logger="backend.app.main"):
        with pytest.raises(HTTPException) as exc_info:
            render_health(db)

    assert exc_info.value.status_code == 503
    assert "driver=" in caplog.text
    assert f"code={expected_code}" in caplog.text
    assert f"category={expected_category}" in caplog.text
    assert "secret-marker" not in caplog.text
