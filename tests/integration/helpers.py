import re

from fastapi.testclient import TestClient

from apps.backend.main import app


def browser():
    return TestClient(app, base_url="https://testserver", follow_redirects=False)


def token(response):
    assert response.status_code == 200
    return re.search(r'name="csrf" value="([^"]+)"', response.text)[1]


def login(name, password, expected=303):
    client = browser()
    response = client.post(
        "/login", data={"csrf": token(client.get("/login")), "login": name, "password": password}
    )
    assert response.status_code == expected
    if expected == 303:
        assert "HttpOnly" in response.headers["set-cookie"]
        assert "Secure" in response.headers["set-cookie"]
    return client


def post(client, path, **data):
    return client.post(path, data={"csrf": token(client.get("/schedule")), **data})
