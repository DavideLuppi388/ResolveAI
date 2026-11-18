from backend.scripts.create_superadmin import create_or_promote


async def test_creates_superadmin_who_can_login(client):
    msg = await create_or_promote("Root@Example.com", "Root", lambda: "password123")
    assert "created" in msg

    login = await client.post("/auth/login", data={"username": "root@example.com", "password": "password123"})
    assert login.status_code == 200
    me = await client.get("/auth/me", headers={"Authorization": f"Bearer {login.json()['access_token']}"})
    assert me.json()["is_superadmin"] is True


async def test_existing_user_is_promoted_without_asking_for_a_password(client, make_user):
    headers = await make_user("user@example.com")
    assert (await client.get("/auth/me", headers=headers)).json()["is_superadmin"] is False

    def must_not_be_called():
        raise AssertionError("password asked for an existing user")

    msg = await create_or_promote("user@example.com", "ignored", must_not_be_called)
    assert "promoted" in msg
    assert (await client.get("/auth/me", headers=headers)).json()["is_superadmin"] is True
    # la password originale funziona ancora
    assert (await client.post("/auth/login", data={"username": "user@example.com", "password": "password123"})).status_code == 200
