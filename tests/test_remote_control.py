import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi.testclient import TestClient

from app import create_apps
from remote_control import RemoteControl
from room import RoomState


def test_global_lock_then_local_reset_required():
    control = RemoteControl()
    control.configure(True, "owner", "test password")
    for attempt in (1, 2, 3):
        assert not control.authenticate("wrong", "wrong", attempt)
    assert control.until == 903
    assert not control.authenticate("owner", "test password", 902)
    assert control.authenticate("owner", "test password", 903)
    for attempt in (904, 905, 906):
        assert not control.authenticate("wrong", "wrong", attempt)
    assert control.incidents == 2
    assert not control.authenticate("owner", "test password", 9999)


def test_approval_only_controller_can_send_input(monkeypatch):
    room = RoomState()
    public, host, hub = create_apps(room)
    public.mount("/host-test", host)
    monkeypatch.setattr(hub.control, "available", True)
    monkeypatch.setattr(hub.control, "single_screen", lambda: True)
    received = []
    monkeypatch.setattr(hub.control, "input", lambda message, now: received.append(message) or True)
    guest = room.join("朋友", "", "client")
    secure_url = "wss://testserver/ws"
    with TestClient(public) as client, client.websocket_connect("/host-test/ws") as admin:
        admin.send_json({"type": "auth", "role": "host", "token": room.host_token})
        assert admin.receive_json()["type"] == "ready"
        with client.websocket_connect(secure_url) as viewer:
            viewer.send_json({"type": "auth", "role": "guest", "token": guest.token})
            assert not viewer.receive_json()["control"]["request"]
            assert viewer.receive_json()["type"] == "members"
            peer = admin.receive_json()
            assert peer["type"] == "peer-ready"
            assert admin.receive_json()["type"] == "members"

            admin.send_json({"type": "control-config", "requests": True})
            assert not admin.receive_json()["request"]
            assert not viewer.receive_json()["request"]
            admin.send_json({"type": "host-state", "sharing": True, "controlScreen": True})
            assert viewer.receive_json()["type"] == "host-state"
            assert admin.receive_json()["request"]
            assert not viewer.receive_json()["request"]
            media = {"type": "control-media", "guest": guest.participant_id, "session": peer["session"]}
            admin.send_json({**media, "connected": True})
            assert admin.receive_json()["request"]
            assert viewer.receive_json()["request"]

            event = {"type": "control-input", "action": "click", "x": 0.5, "y": 0.5, "button": 0}
            viewer.send_json(event)
            viewer.send_json({"type": "control-request"})
            pending = admin.receive_json()["pending"][0]
            assert pending["id"] == guest.participant_id
            assert viewer.receive_json()["awaitingApproval"]
            assert viewer.receive_json()["type"] == "control-notice"
            assert received == []

            viewer.send_json({"type": "control-release"})
            assert admin.receive_json()["pending"] == []
            assert not viewer.receive_json()["awaitingApproval"]
            viewer.send_json({"type": "control-request"})
            new_request = admin.receive_json()["pending"][0]
            assert viewer.receive_json()["awaitingApproval"]
            assert viewer.receive_json()["type"] == "control-notice"
            decision = {"type": "control-decision", "guest": guest.participant_id, "allow": True}
            admin.send_json({**decision, "requestId": pending["requestId"]})
            admin.send_json({"type": "control-state-request"})
            assert admin.receive_json()["pending"] == [new_request]
            admin.send_json({**decision, "requestId": new_request["requestId"]})
            assert admin.receive_json()["controller"] == "朋友"
            assert viewer.receive_json()["active"]
            viewer.send_json(event)
            viewer.send_json({"type": "control-state-request"})
            assert viewer.receive_json()["active"]
            admin.send_json({**media, "connected": False})
            assert admin.receive_json()["controller"] is None
            state = viewer.receive_json()
            assert not state["active"] and not state["request"]
            viewer.send_json(event)
            admin.send_json({**media, "connected": True})
            assert admin.receive_json()["controller"] is None
            state = viewer.receive_json()
            assert not state["active"] and state["request"]
            viewer.send_json({"type": "control-state-request"})
            assert not viewer.receive_json()["active"]
            assert received == [event]


def test_host_reset_after_second_lock_can_reenable_immediately():
    async def scenario():
        _, _, hub = create_apps(RoomState())
        control = hub.control
        control.available = True
        control.screen = True
        control.incidents = 2
        control.until = asyncio.get_running_loop().time() + 900
        await hub.route("host", {"type": "control-reset"})
        assert not hub.control_state()["locked"]
        assert not hub.control_state()["request"]
        await hub.route("host", {"type": "control-config", "requests": True})
        assert hub.control_state()["request"]

    asyncio.run(scenario())


@pytest.mark.parametrize(("invite_scheme", "socket_scheme", "expected"), [
    ("https", "wss", True), ("https", "ws", False), ("http", "wss", False),
])
def test_direct_control_lifecycle(invite_scheme, socket_scheme, expected):
    async def scenario():
        room = RoomState()
        guest = room.join("观众", "", "client").participant_id
        _, _, hub = create_apps(room, f"{invite_scheme}://example.test:8443/")
        socket = SimpleNamespace(url=SimpleNamespace(scheme=socket_scheme), send_json=AsyncMock())
        await hub.connect_guest(socket, guest)
        hub.control.available = True
        hub.control.single_screen = lambda: True
        hub.control.input = Mock(return_value=True)
        await hub.route("host", {"type": "control-config", "account": "viewer", "password": "test password"})
        share = {"type": "host-state", "sharing": True, "controlScreen": True, "screenTrackId": "screen"}
        await hub.route("host", share)
        media = {"type": "control-media", "guest": guest, "connected": True}
        await hub.route("host", {**media, "session": "old-session"})
        assert not hub.control_state(socket, guest)["direct"]
        await hub.route("host", {**media, "session": hub.peer_sessions[guest]})
        login = {"type": "control-login", "account": "viewer", "password": "test password"}
        await hub.route(guest, login)
        assert hub.control_state(socket, guest)["active"] is expected
        if expected:
            await hub.route(guest, {"type": "control-release"})
            assert hub.control.owner is None
            await hub.route(guest, login)
            assert hub.control.owner == guest
            await hub.route("host", {**share, "screenTrackId": "new-screen"})
            assert hub.control.owner is None
            await hub.route(guest, login)
            await hub.route("host", {**share, "sharing": False})
        await hub.route(guest, {"type": "control-input", "action": "key", "key": "a"})
        hub.control.input.assert_not_called()
        assert hub.control.owner is None

    asyncio.run(scenario())


def test_key_and_click_bursts_stay_in_order_and_input_failure_revokes(monkeypatch):
    control = RemoteControl()
    user32 = Mock()
    user32.GetAsyncKeyState.return_value = 0
    monkeypatch.setattr("remote_control.ctypes.windll", SimpleNamespace(user32=user32), raising=False)
    monkeypatch.setattr(control, "single_screen", lambda: True)

    def count_batch(size, batch, stride):
        return size

    user32.SendInput.side_effect = count_batch
    events = [
        {"action": "key", "key": "A"}, {"action": "key", "key": "B"},
        {"action": "click", "x": 0.5, "y": 0.1, "button": 0},
    ]
    for event in events:
        assert control.input(event, 1)
    batches = [call.args[1] for call in user32.SendInput.call_args_list]
    assert [batch[0].data.key.scan for batch in batches[:2]] == [ord("A"), ord("B")]
    assert [event.data.mouse.flags for event in batches[2]] == [0x8001, 2, 4]
    user32.SendInput.side_effect = None
    user32.SendInput.return_value = 0
    assert not control.input(events[0], 1.1)
