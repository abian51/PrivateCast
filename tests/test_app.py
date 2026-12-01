import asyncio

import pytest
from fastapi.testclient import TestClient

from app import create_apps, create_guest_proxy, occupied_ports, validate_invite_url
from network import NetworkConfig
from room import RoomState


def test_reopening_guest_replaces_old_socket_and_preserves_session():
    room = RoomState()
    app, _, hub = create_apps(room)
    guest = room.join("朋友", "", "client")
    auth = {"type": "auth", "role": "guest", "token": guest.token}
    with TestClient(app) as client, client.websocket_connect("/ws") as first:
        first.send_json(auth)
        assert first.receive_json()["type"] == "ready"
        assert first.receive_json()["type"] == "members"
        with client.websocket_connect("/ws") as second:
            second.send_json(auth)
            assert first.receive()["code"] == 4001
            assert second.receive_json()["participantId"] == guest.participant_id
            assert second.receive_json()["members"] == room.members()
            assert len(hub.guests) == 1


def test_guest_join_api_does_not_return_password():
    public_app, _, _ = create_apps(RoomState("secret"))
    with TestClient(public_app) as client:
        response = client.post("/api/join", json={"nickname": "访客", "password": "secret"})
    assert response.status_code == 200
    assert "password" not in response.json()
    assert response.json()["nickname"] == "访客"


def test_wrong_password_has_clear_error():
    public_app, _, _ = create_apps(RoomState("secret"))
    with TestClient(public_app) as client:
        response = client.post("/api/join", json={"nickname": "访客", "password": "bad"})
    assert response.status_code == 401
    assert response.json()["error"] == "wrong_password"


def test_danmaku_broadcasts_both_ways_and_limits_repeated_sends():
    room = RoomState()
    public_app, host_app, _ = create_apps(room)
    public_app.mount("/host-test", host_app)
    guest = room.join("访客", "", "client")
    with TestClient(public_app) as client:
        with client.websocket_connect("/host-test/ws") as host:
            host.send_json({"type": "auth", "role": "host", "token": room.host_token})
            assert host.receive_json()["type"] == "ready"
            with client.websocket_connect("/ws") as viewer:
                viewer.send_json({"type": "auth", "role": "guest", "token": guest.token})
                assert viewer.receive_json()["type"] == "ready"
                assert viewer.receive_json()["type"] == "members"
                assert host.receive_json()["type"] == "peer-ready"
                assert host.receive_json()["type"] == "members"
                history = []
                for sender, content, nickname, role in [
                    (viewer, "直播好看", "访客", "guest"), (host, "欢迎", "房主", "host"),
                ]:
                    sender.send_json({
                        "type": "danmaku", "text": content, "nickname": "伪造昵称", "role": "host",
                    })
                    message = host.receive_json()
                    assert viewer.receive_json() == message
                    assert message == {
                        "type": "danmaku", "text": content, "nickname": nickname,
                        "role": role, "sentAt": message["sentAt"],
                    }
                    assert isinstance(message["sentAt"], int)
                    history.append(message)
                viewer.send_json({"type": "danmaku", "text": "再发一条"})
                assert viewer.receive_json() == {"type": "danmaku-wait"}
            late = room.join("新访客", "", "late")
            with client.websocket_connect("/ws") as viewer:
                viewer.send_json({"type": "auth", "role": "guest", "token": late.token})
                assert viewer.receive_json()["danmakuHistory"] == history


def test_guest_receives_stream_ids_on_join_and_when_sharing_changes():
    room = RoomState()
    public_app, host_app, _ = create_apps(room)
    guest = room.join("访客", "", "client")
    public_app.mount("/host-test", host_app)
    with TestClient(public_app) as guest_client:
        with guest_client.websocket_connect("/host-test/ws") as host:
            host.send_json({"type": "auth", "role": "host", "token": room.host_token})
            assert host.receive_json()["type"] == "ready"
            with guest_client.websocket_connect("/ws") as viewer:
                viewer.send_json({"type": "auth", "role": "guest", "token": guest.token})
                assert viewer.receive_json()["type"] == "ready"
                assert viewer.receive_json()["type"] == "members"
                host.send_json({"type": "host-state", "sharing": True,
                                "screenStreamId": "screen", "hostCameraStreamId": "camera"})
                state = viewer.receive_json()
                assert state["screenStreamId"] == "screen"
                assert state["hostCameraStreamId"] == "camera"
            with guest_client.websocket_connect("/ws") as viewer:
                viewer.send_json({"type": "auth", "role": "guest", "token": guest.token})
                ready = viewer.receive_json()
                assert ready["screenStreamId"] == "screen"
                assert ready["hostCameraStreamId"] == "camera"


def test_guest_can_explicitly_clear_a_saved_session():
    room = RoomState("secret")
    public_app, _, _ = create_apps(room)
    with TestClient(public_app) as client:
        joined = client.post("/api/join", json={"nickname": "访客", "password": "secret"}).json()
        response = client.post("/api/leave", json={"token": joined["token"]})

    assert response.json() == {"left": True}
    assert room.authenticate(joined["token"]) is None


def test_host_secret_exists_only_on_host_app():
    room = RoomState()
    public_app, host_app, _ = create_apps(room)
    with TestClient(public_app) as public_client:
        assert public_client.get("/api/host-config").status_code == 404
        assert public_client.get("/static/host.html").status_code == 404
    with TestClient(host_app) as host_client:
        payload = host_client.get("/api/host-config").json()
    assert payload["token"] == room.host_token
    assert payload["signalingUrl"] == "ws://127.0.0.1:8765/ws"


def test_host_and_guest_pages_include_quality_and_fullscreen_controls():
    public_app, host_app, _ = create_apps(RoomState())
    with TestClient(host_app) as host_client:
        host_page = host_client.get("/").text
    with TestClient(public_app) as guest_client:
        guest_page = guest_client.get("/").text
    for control_id in ('id="resolution"', 'id="frame-rate"', 'id="bitrate"'):
        assert control_id in host_page
    assert 'id="fullscreen"' in guest_page
    assert 'id="host-camera-toggle"' in host_page
    assert 'id="host-camera-preview"' in host_page
    assert 'id="guest-cameras"' in host_page
    assert 'id="guest-camera"' in guest_page
    assert 'id="host-camera"' in guest_page


def test_host_config_uses_selected_invite_url():
    room = RoomState()
    _, host_app, _ = create_apps(room, "http://100.64.0.8:8443/")
    with TestClient(host_app) as host_client:
        payload = host_client.get("/api/host-config").json()
    assert payload["guestUrl"] == "http://100.64.0.8:8443/"


def test_host_shutdown_requires_secret_and_sets_event():
    room = RoomState()
    shutdown_event = asyncio.Event()
    _, host_app, _ = create_apps(room, shutdown_event=shutdown_event)
    with TestClient(host_app) as client:
        assert client.post("/api/shutdown", json={"token": "wrong"}).status_code == 403
        response = client.post("/api/shutdown", json={"token": room.host_token})
    assert response.json() == {"stopping": True}
    assert shutdown_event.is_set()


def test_port_preflight_reports_no_conflict_on_unused_ports(monkeypatch):
    monkeypatch.setattr("app.PUBLIC_PORT", 0)
    monkeypatch.setattr("app.HOST_PORT", 0)
    config = NetworkConfig("virtual-lan", "127.0.0.1", "127.0.0.1")
    assert occupied_ports(config) == []


def test_guest_app_accepts_privatecast_invite_links():
    ipv6 = "http://[240e:1234::ca59]:8443/"
    assert validate_invite_url(ipv6) == ipv6
    assert validate_invite_url("https://100.64.0.5:8443/") == "https://100.64.0.5:8443/"


@pytest.mark.parametrize(
    "value",
    ["", "240e:1234::ca59", "ftp://host:8443/", "http://host/", "http://host:8443/?x=1"],
)
def test_guest_app_rejects_invalid_invite_links(value):
    with pytest.raises(ValueError):
        validate_invite_url(value)


def test_guest_proxy_serves_local_ui_and_can_stop():
    shutdown_event = asyncio.Event()
    proxy = create_guest_proxy("http://[240e:1234::ca59]:8443/", shutdown_event)
    with TestClient(proxy) as client:
        page = client.get("/")
        response = client.post("/api/guest-shutdown")
    assert page.status_code == 200
    assert "加入私人直播间" in page.text
    assert response.json() == {"stopping": True}
    assert shutdown_event.is_set()
