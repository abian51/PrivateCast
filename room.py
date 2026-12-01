"""PrivateCast's process-local room state.

Nothing in this module writes passwords, members, or session tokens to disk.
Guest browsers may keep a temporary token so a page can resume the same live room.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
import unicodedata
from collections import defaultdict, deque
from dataclasses import dataclass


class RoomError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass
class Session:
    participant_id: str
    nickname: str
    token: str
    created_at: float
    connected: bool = False
    disconnected_at: float | None = None


class RoomState:
    MAX_GUESTS = 4
    MAX_NICKNAME_LENGTH = 20
    PENDING_TTL_SECONDS = 30
    DISCONNECTED_TTL_SECONDS = 2 * 60 * 60
    ATTEMPT_WINDOW_SECONDS = 60
    MAX_FAILED_ATTEMPTS = 5

    def __init__(self, password: str = "") -> None:
        self._password_digest = self._digest(password) if password else None
        self._sessions: dict[str, Session] = {}
        self._tokens: dict[str, str] = {}
        self._failed_attempts: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.RLock()
        self.host_token = secrets.token_urlsafe(32)

    @staticmethod
    def _digest(value: str) -> bytes:
        return hashlib.sha256(value.encode("utf-8")).digest()

    @property
    def password_required(self) -> bool:
        return self._password_digest is not None

    @staticmethod
    def normalize_nickname(value: object) -> str:
        if not isinstance(value, str):
            raise RoomError("invalid_nickname", "请输入昵称。")
        nickname = unicodedata.normalize("NFKC", value).strip()
        if not nickname:
            raise RoomError("invalid_nickname", "请输入昵称。")
        if len(nickname) > RoomState.MAX_NICKNAME_LENGTH:
            raise RoomError("invalid_nickname", "昵称最多 20 个字符。")
        if any(unicodedata.category(char).startswith("C") for char in nickname):
            raise RoomError("invalid_nickname", "昵称包含不支持的字符。")
        return nickname

    def _purge_expired(self, now: float) -> None:
        expired = [
            participant_id
            for participant_id, session in self._sessions.items()
            if (
                not session.connected
                and session.disconnected_at is None
                and now - session.created_at > self.PENDING_TTL_SECONDS
            )
            or (
                not session.connected
                and session.disconnected_at is not None
                and now - session.disconnected_at > self.DISCONNECTED_TTL_SECONDS
            )
        ]
        for participant_id in expired:
            self._remove_unlocked(participant_id)

    def _check_rate_limit(self, client_key: str, now: float) -> deque[float]:
        attempts = self._failed_attempts[client_key]
        while attempts and now - attempts[0] >= self.ATTEMPT_WINDOW_SECONDS:
            attempts.popleft()
        if len(attempts) >= self.MAX_FAILED_ATTEMPTS:
            raise RoomError("rate_limited", "尝试次数过多，请一分钟后再试。", 429)
        return attempts

    def join(self, nickname_value: object, password_value: object, client_key: str) -> Session:
        now = time.monotonic()
        nickname = self.normalize_nickname(nickname_value)
        password = password_value if isinstance(password_value, str) else ""

        with self._lock:
            self._purge_expired(now)
            attempts = self._check_rate_limit(client_key, now)
            supplied_digest = self._digest(password)
            if self._password_digest is not None and not hmac.compare_digest(
                supplied_digest, self._password_digest
            ):
                attempts.append(now)
                raise RoomError("wrong_password", "房间密码不正确。", 401)
            attempts.clear()

            folded = nickname.casefold()
            if any(item.nickname.casefold() == folded for item in self._sessions.values()):
                raise RoomError("duplicate_nickname", "这个昵称已有人使用。", 409)
            if len(self._sessions) >= self.MAX_GUESTS:
                raise RoomError("room_full", "房间已满（最多 4 位访客）。", 409)

            participant_id = secrets.token_urlsafe(9)
            token = secrets.token_urlsafe(32)
            session = Session(participant_id, nickname, token, now)
            self._sessions[participant_id] = session
            self._tokens[token] = participant_id
            return session

    def authenticate(self, token: object) -> Session | None:
        if not isinstance(token, str):
            return None
        with self._lock:
            self._purge_expired(time.monotonic())
            participant_id = self._tokens.get(token)
            return self._sessions.get(participant_id) if participant_id else None

    def mark_connected(self, participant_id: str) -> None:
        with self._lock:
            session = self._sessions.get(participant_id)
            if session:
                session.connected = True
                session.disconnected_at = None

    def mark_disconnected(self, participant_id: str) -> None:
        with self._lock:
            session = self._sessions.get(participant_id)
            if session:
                session.connected = False
                session.disconnected_at = time.monotonic()

    def _remove_unlocked(self, participant_id: str) -> Session | None:
        session = self._sessions.pop(participant_id, None)
        if session:
            self._tokens.pop(session.token, None)
        return session

    def remove(self, participant_id: str) -> Session | None:
        with self._lock:
            return self._remove_unlocked(participant_id)

    def members(self) -> list[dict[str, str]]:
        with self._lock:
            return [
                {"id": item.participant_id, "nickname": item.nickname}
                for item in self._sessions.values()
                if item.connected
            ]

    def clear(self) -> None:
        with self._lock:
            self._sessions.clear()
            self._tokens.clear()
            self._failed_attempts.clear()
            self._password_digest = None
            self.host_token = ""
