"""Section 0: the server is up and identifies itself."""


def test_health_endpoint(http):
    response = http.get("/healthz")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["server"] == "ledgergate"
    assert body["version"] == "0.1.0"
