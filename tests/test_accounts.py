from conftest import UnauthenticatedTestClient

from backend.app.core.auth import hash_password
from backend.app.core.config import settings
from backend.app.core.database import SessionLocal
from backend.app.main import app
from backend.app.models.project import Project, User, Workbook


def _login(client, email: str, password: str) -> str:
    response = client.post("/api/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200
    return response.json()["access_token"]


def test_invited_accounts_are_isolated_and_admin_controls_access(monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", "accounts")
    monkeypatch.setattr(settings, "jwt_secret_key", "test-signing-key-with-at-least-32-characters")
    monkeypatch.setattr(settings, "allow_remote_clients", True)
    admin_password = "admin-test-password-2026"
    member_password = "member-test-password-2026"
    with SessionLocal() as db:
        admin = User(
            email="admin@example.test",
            password_hash=hash_password(admin_password),
            is_admin=True,
            is_active=True,
            must_change_password=False,
        )
        member = User(
            email="member@example.test",
            password_hash=hash_password(member_password),
            is_admin=False,
            is_active=True,
            must_change_password=False,
        )
        db.add_all([admin, member])
        db.commit()
        db.refresh(admin)
        db.refresh(member)
        admin_id = admin.id
        member_id = member.id
        db.add_all([
            Project(owner_id=admin_id, name="Admin project"),
            Project(owner_id=member_id, name="Member project"),
        ])
        db.commit()

    owner_client = UnauthenticatedTestClient(app)
    member_client = UnauthenticatedTestClient(app)
    owner_client.headers.update({"Authorization": f"Bearer {_login(owner_client, 'admin@example.test', admin_password)}"})
    member_client.headers.update({"Authorization": f"Bearer {_login(member_client, 'member@example.test', member_password)}"})

    assert owner_client.get("/health").json() == {"status": "ok", "database": "ok"}
    assert [item["name"] for item in owner_client.get("/api/projects").json()] == ["Admin project"]
    assert [item["name"] for item in member_client.get("/api/projects").json()] == ["Member project"]

    upload = owner_client.post(
        "/api/files/upload",
        files={"file": ("private.csv", b"Name,Value\nOwner,42\n", "text/csv")},
    )
    assert upload.status_code == 200
    file_id = upload.json()["id"]
    assert file_id in [item["id"] for item in owner_client.get("/api/files").json()]
    assert member_client.get("/api/files").json() == []
    assert member_client.get(f"/api/files/{file_id}/preview").status_code == 404
    assert member_client.get(f"/api/files/{file_id}/download").status_code == 404
    assert member_client.patch(f"/api/files/{file_id}", json={"filename": "stolen.csv"}).status_code == 404
    assert member_client.delete(f"/api/files/{file_id}").status_code == 404

    with SessionLocal() as db:
        workbook = db.get(Workbook, file_id)
        assert workbook is not None
        assert workbook.owner_id == admin_id

    report = owner_client.post("/api/reports/generate", json={
        "report_type": "pdf",
        "workbook_name": "private.csv",
        "summary": {"Rows": 1},
        "data": [{"Name": "Owner", "Value": 42}],
    })
    assert report.status_code == 200
    report_filename = report.json()["filename"]
    assert len(owner_client.get("/api/reports").json()) == 1
    assert member_client.get("/api/reports").json() == []
    assert member_client.get(f"/api/reports/{report_filename}/download").status_code == 404

    assert owner_client.get("/api/admin/users").status_code == 200
    assert member_client.get("/api/admin/users").status_code == 403
    created = owner_client.post("/api/admin/users", json={"email": "new@example.test"})
    assert created.status_code == 200
    temporary_password = created.json()["temporary_password"]
    new_client = UnauthenticatedTestClient(app)
    new_token = _login(new_client, "new@example.test", temporary_password)
    new_client.headers.update({"Authorization": f"Bearer {new_token}"})
    assert new_client.get("/api/auth/me").json()["must_change_password"] is True
    assert new_client.get("/api/files").status_code == 403
    changed = new_client.post("/api/auth/change-password", json={
        "current_password": temporary_password,
        "new_password": "new-account-password-2026",
    })
    assert changed.status_code == 200
    new_client.headers.update({"Authorization": f"Bearer {changed.json()['access_token']}"})
    assert new_client.get("/api/auth/me").json()["must_change_password"] is False
    assert new_client.get("/api/files").json() == []

    with SessionLocal() as db:
        member = db.get(User, member_id)
        assert member is not None
        member.is_active = False
        member.token_version += 1
        db.commit()
    assert member_client.get("/api/files").status_code == 401
