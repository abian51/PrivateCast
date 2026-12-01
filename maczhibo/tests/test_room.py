import pytest

from room import RoomError, RoomState


def test_optional_password_accepts_empty_value():
    room = RoomState("")
    session = room.join("小明", "", "client-a")
    assert session.nickname == "小明"
    assert room.authenticate(session.token) is session


def test_password_is_checked_and_rate_limited():
    room = RoomState("secret")
    with pytest.raises(RoomError, match="密码") as error:
        room.join("朋友", "wrong", "client-a")
    assert error.value.code == "wrong_password"

    for _ in range(room.MAX_FAILED_ATTEMPTS - 1):
        with pytest.raises(RoomError):
            room.join("朋友", "wrong", "client-a")
    with pytest.raises(RoomError) as limited:
        room.join("朋友", "secret", "client-a")
    assert limited.value.code == "rate_limited"


def test_nickname_validation_and_duplicate_detection():
    room = RoomState()
    room.join("Alice", "", "one")
    with pytest.raises(RoomError) as duplicate:
        room.join(" alice ", "", "two")
    assert duplicate.value.code == "duplicate_nickname"
    with pytest.raises(RoomError):
        room.join("x" * 21, "", "three")
    with pytest.raises(RoomError):
        room.join("bad\nname", "", "four")


def test_room_capacity_is_four_guests():
    room = RoomState()
    for index in range(4):
        room.join(f"guest-{index}", "", str(index))
    with pytest.raises(RoomError) as full:
        room.join("guest-4", "", "four")
    assert full.value.code == "room_full"


def test_remove_and_clear_invalidate_sessions():
    room = RoomState("temporary")
    first = room.join("one", "temporary", "one")
    room.remove(first.participant_id)
    assert room.authenticate(first.token) is None

    second = room.join("two", "temporary", "two")
    room.clear()
    assert room.authenticate(second.token) is None
    assert room.members() == []
    assert room.host_token == ""
    assert room.password_required is False


def test_disconnected_guest_can_resume_with_the_same_token():
    room = RoomState("temporary")
    session = room.join("朋友", "temporary", "one")
    room.mark_connected(session.participant_id)
    room.mark_disconnected(session.participant_id)

    restored = room.authenticate(session.token)

    assert restored is session
    assert restored.connected is False
    room.mark_connected(session.participant_id)
    assert room.members() == [{"id": session.participant_id, "nickname": "朋友"}]
