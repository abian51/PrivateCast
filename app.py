"""PrivateCast stage-1 server: local host UI, public guest UI and WebRTC signaling."""

from __future__ import annotations

import asyncio
import getpass
import json
import os
import platform
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import traceback
import time
from collections import deque
import webbrowser
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import uvicorn
import httpx
import websockets
from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response

from room import RoomError, RoomState
from remote_control import RemoteControl
from network import NetworkConfig, choose_network


RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
DATA_DIR = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else RESOURCE_DIR
STATIC_DIR = RESOURCE_DIR / "static"
PUBLIC_PORT = 8443
HOST_PORT = 8765
ERROR_LOG = DATA_DIR / "privatecast-last-error.txt"


class CoordinatedServer(uvicorn.Server):
    """Let PrivateCast own signals so both Uvicorn listeners stop together."""

    @contextmanager
    def capture_signals(self):
        yield


def report_startup_failure(message: str) -> None:
    print(message)
    try:
        ERROR_LOG.write_text(
            "PrivateCast startup failure\n" + message + "\n",
            encoding="utf-8",
        )
        print(f"错误信息已保存到：{ERROR_LOG}")
    except OSError:
        pass


def validate_invite_url(value: str) -> str:
    """Validate a host-provided guest link before opening it."""
    entered = value.strip()
    if not entered:
        raise ValueError("请输入房主发给你的完整邀请链接。")
    try:
        parsed = urlsplit(entered)
        port = parsed.port
    except ValueError:
        raise ValueError("邀请链接格式不正确。") from None
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("邀请链接必须以 http:// 或 https:// 开头。")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("邀请链接中不能包含账号、查询参数或片段。")
    if port is None:
        raise ValueError("邀请链接缺少端口号。")
    if parsed.path not in {"", "/"}:
        raise ValueError("邀请链接路径不正确，请完整复制房主显示的链接。")
    return entered


def find_app_browser() -> str | None:
    """Find an installed Chromium browser that supports an app-style window."""
    system = platform.system()
    if system == "Darwin":
        candidates = [
            Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
            Path("/Applications/Brave Browser.app/Contents/MacOS/Brave Browser"),
            Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            Path.home() / "Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            Path.home() / "Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
        ]
        fallback_names = ("google-chrome", "microsoft-edge", "brave-browser", "chrome")
    else:
        candidates = [
            Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "BraveSoftware/Brave-Browser/Application/brave.exe",
            Path(os.environ.get("PROGRAMFILES(X86)", "")) / "BraveSoftware/Brave-Browser/Application/brave.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "BraveSoftware/Brave-Browser/Application/brave.exe",
        ]
        fallback_names = ("msedge", "chrome", "brave")
    for candidate in candidates:
        if str(candidate) and candidate.is_file():
            return str(candidate)
    for name in fallback_names:
        found = shutil.which(name)
        if found:
            return found
    return None


def create_guest_proxy(remote_url: str, shutdown_event: asyncio.Event) -> FastAPI:
    """Serve the guest UI on localhost and proxy signaling to an HTTP host."""
    parsed = urlsplit(remote_url)
    remote_http = f"{parsed.scheme}://{parsed.netloc}"
    remote_ws = f"{'wss' if parsed.scheme == 'https' else 'ws'}://{parsed.netloc}/ws"
    proxy = FastAPI(title="PrivateCast Guest", docs_url=None, redoc_url=None, openapi_url=None)

    @proxy.get("/")
    async def guest_page() -> FileResponse:
        return FileResponse(STATIC_DIR / "guest.html")

    @proxy.get("/static/style.css")
    async def guest_style() -> FileResponse:
        return FileResponse(STATIC_DIR / "style.css")

    @proxy.get("/static/rtc.js")
    async def guest_script() -> FileResponse:
        return FileResponse(STATIC_DIR / "rtc.js")

    async def forward(method: str, path: str, content: bytes | None = None) -> Response:
        try:
            async with httpx.AsyncClient(
                timeout=15, follow_redirects=False, trust_env=False
            ) as client:
                response = await client.request(
                    method,
                    remote_http + path,
                    content=content,
                    headers={"content-type": "application/json"} if content is not None else None,
                )
        except httpx.HTTPError as error:
            return JSONResponse(
                {"error": "host_unreachable", "message": f"无法连接房主：{error}"},
                status_code=502,
            )
        return Response(
            content=response.content,
            status_code=response.status_code,
            media_type=response.headers.get("content-type"),
        )

    @proxy.get("/api/config")
    async def guest_config() -> Response:
        return await forward("GET", "/api/config")

    @proxy.post("/api/join")
    async def guest_join(request: Request) -> Response:
        return await forward("POST", "/api/join", await request.body())

    @proxy.post("/api/leave")
    async def guest_leave(request: Request) -> Response:
        return await forward("POST", "/api/leave", await request.body())

    @proxy.post("/api/guest-shutdown")
    async def guest_shutdown() -> dict[str, bool]:
        shutdown_event.set()
        return {"stopping": True}

    @proxy.websocket("/ws")
    async def guest_websocket(client_socket: WebSocket) -> None:
        await client_socket.accept()
        try:
            async with websockets.connect(
                remote_ws, open_timeout=15, proxy=None
            ) as host_socket:
                async def client_to_host() -> None:
                    while True:
                        message = await client_socket.receive()
                        if message["type"] == "websocket.disconnect":
                            return
                        if message.get("text") is not None:
                            await host_socket.send(message["text"])
                        elif message.get("bytes") is not None:
                            await host_socket.send(message["bytes"])

                async def host_to_client() -> None:
                    async for message in host_socket:
                        if isinstance(message, str):
                            await client_socket.send_text(message)
                        else:
                            await client_socket.send_bytes(message)

                tasks = [asyncio.create_task(client_to_host()), asyncio.create_task(host_to_client())]
                done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for task in pending:
                    task.cancel()
                await asyncio.gather(*pending, return_exceptions=True)
                for task in done:
                    task.result()
                close_code = host_socket.close_code or 1000
                close_reason = host_socket.close_reason or ""
                with suppress(RuntimeError):
                    await client_socket.close(code=close_code, reason=close_reason)
        except websockets.ConnectionClosed as error:
            with suppress(RuntimeError):
                frame = error.rcvd
                if frame and frame.code not in (1005, 1006, 1015):
                    await client_socket.close(code=frame.code, reason=frame.reason)
                else:
                    await client_socket.close(code=1011, reason="房主连接已中断")
        except (OSError, TimeoutError):
            with suppress(RuntimeError):
                await client_socket.close(code=1011, reason="无法连接房主")

    return proxy


async def run_guest_app(url: str) -> None:
    shutdown_event = asyncio.Event()
    proxy = create_guest_proxy(url, shutdown_event)
    listen_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        listen_socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    listen_socket.bind(("127.0.0.1", 0))
    listen_socket.listen(128)
    local_port = listen_socket.getsockname()[1]
    local_url = f"http://127.0.0.1:{local_port}/"
    server = CoordinatedServer(
        uvicorn.Config(proxy, log_level="warning", access_log=False)
    )
    server_task = asyncio.create_task(server.serve(sockets=[listen_socket]))
    while not server.started and not server_task.done():
        await asyncio.sleep(0.02)
    if server_task.done():
        await server_task

    browser = find_app_browser()
    if browser:
        subprocess.Popen([browser, f"--app={local_url}", "--start-maximized"])
        print("访客窗口已打开。请保持本窗口运行，退出观看时点击页面内的“退出房间”。")
    elif webbrowser.open(local_url):
        print("已用默认浏览器打开。请保持本窗口运行。")
    else:
        server.should_exit = True
        await server_task
        raise OSError("无法打开访客窗口，请确认已安装最新版 Chrome、Edge 或 Brave。")
    await shutdown_event.wait()
    server.should_exit = True
    await server_task


def launch_guest_app() -> None:
    url = validate_invite_url(input("\n请粘贴房主发给你的完整邀请链接："))
    asyncio.run(run_guest_app(url))


def occupied_ports(network: NetworkConfig) -> list[str]:
    """Return friendly labels for endpoints that cannot be exclusively bound."""
    endpoints = [(network.bind_host, PUBLIC_PORT), ("127.0.0.1", HOST_PORT)]
    occupied: list[str] = []
    probes: list[socket.socket] = []
    try:
        for host, port in endpoints:
            family = socket.AF_INET6 if ":" in host else socket.AF_INET
            probe = socket.socket(family, socket.SOCK_STREAM)
            probes.append(probe)
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            try:
                probe.bind((host, port))
            except OSError:
                occupied.append(f"{host}:{port}")
        return occupied
    finally:
        for probe in probes:
            probe.close()


class SignalingHub:
    def __init__(self, room: RoomState, guest_url: str | None = None) -> None:
        self.room = room
        self.https_invite = guest_url is None or urlsplit(guest_url).scheme == "https"
        self.control = RemoteControl()
        self.host: WebSocket | None = None
        self.guests: dict[str, WebSocket] = {}
        self.peer_sessions: dict[str, str] = {}
        self.connected_media: set[str] = set()
        self.danmaku_sent_at: dict[str, float] = {}
        self.danmaku_history: deque[dict[str, Any]] = deque(maxlen=100)
        self._lock = asyncio.Lock()
        self.sharing = False
        self.share_has_audio = False
        self.screen_track_id: str | None = None
        self.host_camera_track_id: str | None = None
        self.screen_stream_id: str | None = None
        self.host_camera_stream_id: str | None = None

    async def send(self, socket: WebSocket | None, message: dict[str, Any]) -> None:
        if socket is None:
            return
        with suppress(RuntimeError, WebSocketDisconnect):
            await socket.send_json(message)

    async def broadcast_members(self) -> None:
        message = {"type": "members", "members": self.room.members()}
        targets = ([self.host] if self.host else []) + list(self.guests.values())
        await asyncio.gather(*(self.send(socket, message) for socket in targets))

    async def connect_host(self, socket: WebSocket) -> None:
        async with self._lock:
            previous = self.host
            notify_guests = self.control.screen
            self.host = socket
            self.connected_media.clear()
            self.control.configure(False, "", "")
            self.control.screen = False
        if previous and previous is not socket:
            await previous.close(code=4001, reason="新的房主页面已连接")
        await self.send(socket, {
            "type": "ready", "role": "host", "members": self.room.members(),
            "danmakuHistory": list(self.danmaku_history),
            "control": self.control_state(),
        })
        if notify_guests:
            await self.publish_control()
        for participant_id, session in list(self.peer_sessions.items()):
            await self.send(socket, {"type": "peer-ready", "participantId": participant_id, "session": session})

    async def connect_guest(self, socket: WebSocket, participant_id: str) -> None:
        async with self._lock:
            previous = self.guests.get(participant_id)
            self.guests[participant_id] = socket
            session = secrets.token_hex(12)
            self.peer_sessions[participant_id] = session
            self.connected_media.discard(participant_id)
            self.room.mark_connected(participant_id)
            revoke_control = self.control.release(participant_id)
        if previous and previous is not socket:
            with suppress(RuntimeError):
                await previous.close(code=4001, reason="访客已重新连接")
        await self.send(
            socket,
            {
                "type": "ready",
                "role": "guest",
                "danmakuHistory": list(self.danmaku_history),
                "participantId": participant_id,
                "sharing": self.sharing,
                "shareHasAudio": self.share_has_audio,
                "screenTrackId": self.screen_track_id,
                "hostCameraTrackId": self.host_camera_track_id,
                "screenStreamId": self.screen_stream_id,
                "hostCameraStreamId": self.host_camera_stream_id,
                "control": self.control_state(socket, participant_id),
            },
        )
        if revoke_control:
            await self.publish_control()
        if self.guests.get(participant_id) is socket:
            await self.send(self.host, {"type": "peer-ready", "participantId": participant_id, "session": session})
        await self.broadcast_members()

    async def disconnect_guest(self, participant_id: str, socket: WebSocket | None = None) -> None:
        async with self._lock:
            current = self.guests.get(participant_id)
            if socket is not None and current is not socket:
                return
            self.guests.pop(participant_id, None)
            self.connected_media.discard(participant_id)
            self.peer_sessions.pop(participant_id, None)
            self.danmaku_sent_at.pop(participant_id, None)
            self.room.mark_disconnected(participant_id)
        await self.drop_control(participant_id)
        await self.send(self.host, {"type": "peer-left", "participantId": participant_id})
        await self.broadcast_members()

    async def remove_guest(self, participant_id: str) -> bool:
        async with self._lock:
            socket = self.guests.pop(participant_id, None)
            self.connected_media.discard(participant_id)
            self.peer_sessions.pop(participant_id, None)
            self.danmaku_sent_at.pop(participant_id, None)
            removed = self.room.remove(participant_id)
        await self.drop_control(participant_id)
        if socket:
            with suppress(RuntimeError):
                await socket.close(code=1000, reason="访客主动退出")
        if removed:
            await self.send(self.host, {"type": "peer-left", "participantId": participant_id})
            await self.broadcast_members()
        return removed is not None

    def control_state(self, socket=None, participant=None):
        control = self.control
        secure = self.https_invite and (socket is None or socket.url.scheme == "wss")
        locked = control.incidents >= 2 or asyncio.get_running_loop().time() < control.until
        media_ready = socket is None or participant in self.connected_media
        ready = control.available and control.screen and secure and media_ready and not locked
        busy = control.owner is not None
        members = {member["id"]: member["nickname"] for member in self.room.members()}
        return {
            "type": "control-state", "available": control.available, "secure": secure,
            "request": ready and not busy and control.requests,
            "direct": ready and not busy and control.secret is not None,
            "busy": busy, "awaitingApproval": participant in control.pending,
            "waitingForMedia": control.screen and not media_ready,
            "active": control.owner is not None and control.owner == participant,
            "locked": locked, "disabled": control.incidents >= 2,
            **({"pending": [{"id": item, "nickname": members[item], "requestId": request_id}
                            for item, request_id in control.pending.items() if item in members],
                "controller": members.get(control.owner),
                "requestsConfigured": control.requests} if socket is None else {}),
        }

    async def publish_control(self):
        await asyncio.gather(
            self.send(self.host, self.control_state()),
            *(self.send(socket, self.control_state(socket, guest)) for guest, socket in self.guests.items()),
        )

    async def drop_control(self, guest):
        if self.control.release(guest):
            await self.publish_control()

    async def route_control(self, sender, message):
        control = self.control
        if not control.available:
            return
        kind = message["type"]
        now = asyncio.get_running_loop().time()
        if sender == "host":
            if kind == "control-state-request":
                await self.send(self.host, self.control_state())
                return
            if kind == "control-media":
                guest = message.get("guest")
                if not isinstance(guest, str) or guest not in self.guests or message.get("session") != self.peer_sessions[guest]:
                    return
                connected = message.get("connected") is True
                if connected == (guest in self.connected_media):
                    return
                if connected:
                    self.connected_media.add(guest)
                else:
                    self.connected_media.discard(guest)
                    control.release(guest)
                await self.publish_control()
                return
            if kind == "control-requests":
                control.requests = message.get("enabled") is True
                if not control.requests:
                    control.pending.clear()
            elif kind == "control-config":
                account, password = message.get("account", ""), message.get("password", "")
                if not isinstance(account, str) or not isinstance(password, str):
                    return
                if len(account) > 64 or len(password) > 128 or (bool(account) != bool(password)) or (account and len(password) < 12):
                    await self.send(self.host, {"type": "control-notice", "text": "直连密码至少需要 12 个字符，或同时留空以关闭直连。"})
                    return
                if any(0xD800 <= ord(char) <= 0xDFFF for char in account + password):
                    return
                control.configure(message.get("requests"), account, password)
            elif kind == "control-reset" and control.incidents >= 2:
                control.reset_protection()
            elif kind == "control-revoke":
                control.owner = None
                control.pending.clear()
            elif kind == "control-decision":
                guest = message.get("guest")
                if not isinstance(guest, str) or guest not in control.pending or message.get("requestId") != control.pending[guest]:
                    return
                del control.pending[guest]
                target = self.guests.get(guest)
                if target and message.get("allow") is True and self.control_state(target, guest)["request"]:
                    control.grant(guest)
                elif target:
                    await self.send(target, {"type": "control-notice", "text": "房主未授予控制权。"})
            else:
                return
            await self.publish_control()
            return

        socket = self.guests.get(sender)
        if socket is None or socket.url.scheme != "wss":
            return
        if kind == "control-state-request":
            await self.send(socket, self.control_state(socket, sender))
            return
        if kind == "control-release":
            await self.drop_control(sender)
            return
        if kind == "control-input":
            if control.owner == sender and control.screen and sender in self.connected_media and not control.input(message, now):
                control.owner = None
                await self.publish_control()
                await self.send(socket, {"type": "control-notice", "text": "房主端已停止接收远程输入，控制权已收回。"})
            return
        state = self.control_state(socket, sender)
        if control.owner is not None:
            await self.send(socket, {"type": "control-notice", "text": "已有访客正在控制。"})
        elif kind == "control-request" and state["request"] and sender not in control.pending:
            control.pending[sender] = secrets.token_hex(12)
            await self.publish_control()
            await self.send(socket, {"type": "control-notice", "text": "已提交申请，等待房主同意。"})
        elif kind == "control-login" and state["direct"]:
            accepted = control.authenticate(message.get("account"), message.get("password"), now)
            if accepted:
                control.grant(sender)
            await self.publish_control()
            if not accepted and not self.control_state(socket, sender)["locked"]:
                await self.send(socket, {"type": "control-notice", "text": "账号或密码错误。"})

    async def route(self, sender: str, message: dict[str, Any]) -> None:
        message_type = message.get("type")
        if isinstance(message_type, str) and message_type.startswith("control-"):
            await self.route_control(sender, message)
        elif message_type == "signal":
            target = message.get("to")
            data = message.get("data")
            if not isinstance(data, dict):
                return
            if sender == "host" and isinstance(target, str) and target in self.guests:
                await self.send(self.guests[target], {"type": "signal", "from": "host", "data": data})
            elif sender != "host" and target == "host":
                await self.send(self.host, {"type": "signal", "from": sender, "data": data})
        elif message_type == "danmaku":
            source = self.host if sender == "host" else self.guests.get(sender)
            text = message.get("text")
            if source is None or not isinstance(text, str) or len(text) > 80:
                return
            text = " ".join(text.split())
            if not text or any(0xD800 <= ord(char) <= 0xDFFF for char in text):
                return
            now = asyncio.get_running_loop().time()
            last = self.danmaku_sent_at.get(sender)
            if last is not None and now - last < 2:
                await self.send(source, {"type": "danmaku-wait"})
                return
            self.danmaku_sent_at[sender] = now
            nickname = "房主" if sender == "host" else next(
                (member["nickname"] for member in self.room.members() if member["id"] == sender),
                None,
            )
            if nickname is None:
                return
            payload = {
                "type": "danmaku", "text": text, "nickname": nickname,
                "role": "host" if sender == "host" else "guest",
                "sentAt": time.time_ns() // 1_000_000,
            }
            self.danmaku_history.append(payload)
            targets = [self.host, *self.guests.values()]
            await asyncio.gather(*(self.send(target, payload) for target in targets))
        elif message_type == "host-state" and sender == "host":
            allowed = (
                message.get("sharing") is True and message.get("controlScreen") is True
                and self.control.single_screen()
            )
            control_changed = self.control.screen != allowed or (
                allowed and message.get("screenTrackId") != self.screen_track_id
            )
            if control_changed:
                self.control.screen = allowed
                self.control.owner = None
                self.control.pending.clear()
            self.sharing = bool(message.get("sharing"))
            self.share_has_audio = bool(message.get("shareHasAudio"))
            screen_track_id = message.get("screenTrackId")
            camera_track_id = message.get("hostCameraTrackId")
            self.screen_track_id = screen_track_id if isinstance(screen_track_id, str) else None
            self.host_camera_track_id = (
                camera_track_id if isinstance(camera_track_id, str) else None
            )
            screen_stream_id = message.get("screenStreamId")
            camera_stream_id = message.get("hostCameraStreamId")
            self.screen_stream_id = screen_stream_id if isinstance(screen_stream_id, str) else None
            self.host_camera_stream_id = camera_stream_id if isinstance(camera_stream_id, str) else None
            payload = {
                "type": "host-state",
                "sharing": self.sharing,
                "shareHasAudio": self.share_has_audio,
                "screenTrackId": self.screen_track_id,
                "hostCameraTrackId": self.host_camera_track_id,
                "screenStreamId": self.screen_stream_id,
                "hostCameraStreamId": self.host_camera_stream_id,
            }
            await asyncio.gather(*(self.send(socket, payload) for socket in self.guests.values()))
            if control_changed:
                await self.publish_control()


def create_apps(
    room: RoomState,
    guest_url: str | None = None,
    shutdown_event: asyncio.Event | None = None,
) -> tuple[FastAPI, FastAPI, SignalingHub]:
    hub = SignalingHub(room, guest_url)
    public_app = FastAPI(title="PrivateCast", docs_url=None, redoc_url=None, openapi_url=None)
    host_app = FastAPI(title="PrivateCast Host", docs_url=None, redoc_url=None, openapi_url=None)

    for application in (public_app, host_app):
        application.add_api_route(
            "/static/style.css", lambda: FileResponse(STATIC_DIR / "style.css"), methods=["GET"]
        )
        application.add_api_route(
            "/static/rtc.js", lambda: FileResponse(STATIC_DIR / "rtc.js"), methods=["GET"]
        )

    @public_app.get("/")
    async def guest_page() -> FileResponse:
        return FileResponse(STATIC_DIR / "guest.html")

    @public_app.get("/api/config")
    async def public_config() -> dict[str, bool]:
        return {"passwordRequired": room.password_required}

    @public_app.post("/api/join")
    async def join(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            body = {}
        if not isinstance(body, dict):
            body = {}
        client_key = request.client.host if request.client else "unknown"
        try:
            session = room.join(body.get("nickname"), body.get("password"), client_key)
        except RoomError as error:
            return JSONResponse(
                {"error": error.code, "message": error.message}, status_code=error.status_code
            )
        return JSONResponse(
            {"token": session.token, "participantId": session.participant_id, "nickname": session.nickname}
        )

    @public_app.post("/api/leave")
    async def leave(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            body = {}
        token = body.get("token") if isinstance(body, dict) else None
        session = room.authenticate(token)
        if not session:
            return JSONResponse(
                {"error": "invalid_session", "message": "会话已失效。"}, status_code=401
            )
        await hub.remove_guest(session.participant_id)
        return JSONResponse({"left": True})

    @public_app.websocket("/ws")
    async def guest_signaling(socket: WebSocket) -> None:
        await socket.accept()
        identity: str | None = None
        try:
            auth = await asyncio.wait_for(socket.receive_json(), timeout=10)
            if not isinstance(auth, dict) or auth.get("type") != "auth":
                await socket.close(code=4401, reason="需要身份验证")
                return
            session = room.authenticate(auth.get("token"))
            if not session or auth.get("role") != "guest":
                await socket.close(code=4401, reason="会话已失效")
                return
            identity = session.participant_id
            await hub.connect_guest(socket, identity)

            while hub.guests.get(identity) is socket:
                message = await socket.receive_json()
                if hub.guests.get(identity) is socket and isinstance(message, dict):
                    await hub.route(identity, message)
        except (WebSocketDisconnect, asyncio.TimeoutError, ValueError):
            pass
        finally:
            if identity:
                await hub.disconnect_guest(identity, socket)

    @host_app.websocket("/ws")
    async def host_signaling(socket: WebSocket) -> None:
        await socket.accept()
        authenticated = False
        try:
            auth = await asyncio.wait_for(socket.receive_json(), timeout=10)
            if (
                not isinstance(auth, dict)
                or auth.get("type") != "auth"
                or auth.get("role") != "host"
                or auth.get("token") != room.host_token
            ):
                await socket.close(code=4401, reason="房主身份验证失败")
                return
            authenticated = True
            await hub.connect_host(socket)
            while hub.host is socket:
                message = await socket.receive_json()
                if hub.host is socket and isinstance(message, dict):
                    await hub.route("host", message)
        except (WebSocketDisconnect, asyncio.TimeoutError, ValueError):
            pass
        finally:
            if authenticated and hub.host is socket:
                hub.host = None
                hub.control.configure(False, "", "")
                hub.control.screen = False
                hub.connected_media.clear()
                hub.sharing = False
                hub.share_has_audio = False
                hub.screen_track_id = None
                hub.host_camera_track_id = None
                hub.screen_stream_id = None
                hub.host_camera_stream_id = None
                await asyncio.gather(
                    hub.publish_control(),
                    *(hub.send(item, {"type": "host-offline"}) for item in hub.guests.values())
                )

    @host_app.get("/")
    async def host_page() -> FileResponse:
        return FileResponse(STATIC_DIR / "host.html")

    @host_app.get("/api/host-config")
    async def host_config() -> dict[str, Any]:
        return {
            "token": room.host_token,
            "signalingUrl": f"ws://127.0.0.1:{HOST_PORT}/ws",
            "guestUrl": guest_url or f"http://127.0.0.1:{PUBLIC_PORT}/",
            "stage": 1,
        }

    @host_app.post("/api/shutdown")
    async def shutdown(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            body = {}
        if not isinstance(body, dict) or body.get("token") != room.host_token:
            return JSONResponse({"error": "forbidden"}, status_code=403)
        if shutdown_event is not None:
            shutdown_event.set()
        return JSONResponse({"stopping": True})

    return public_app, host_app, hub


async def serve(room: RoomState, network: NetworkConfig) -> None:
    stop_requested = asyncio.Event()
    public_app, host_app, _ = create_apps(room, network.guest_url, stop_requested)
    public_config = uvicorn.Config(
        public_app,
        host=network.bind_host,
        port=PUBLIC_PORT,
        log_level="warning",
        access_log=False,
        ssl_certfile=network.certfile,
        ssl_keyfile=network.keyfile,
        proxy_headers=False,
    )
    host_config = uvicorn.Config(
        host_app, host="127.0.0.1", port=HOST_PORT, log_level="warning", access_log=False
    )
    public_server = CoordinatedServer(public_config)
    host_server = CoordinatedServer(host_config)
    print(f"房主控制页：http://127.0.0.1:{HOST_PORT}/")
    print(f"访客邀请链接：{network.guest_url}")
    if not network.secure:
        print("提示：当前使用 HTTP；访客需通过 PrivateCast 的选项 3 加入才能开麦。")
        print("直接把链接粘贴到普通浏览器时，浏览器仍会禁用麦克风。")
    print("PrivateCast 正在运行。按 Ctrl+C 可安全退出并释放端口。")
    print("浏览器打开后，本窗口可能被挡在后面，请不要关闭它。")
    ERROR_LOG.unlink(missing_ok=True)
    async def open_host_page() -> None:
        await asyncio.sleep(0.8)
        await asyncio.to_thread(webbrowser.open, f"http://127.0.0.1:{HOST_PORT}/")

    browser_task = None
    if os.environ.get("PRIVATECAST_NO_BROWSER") != "1":
        browser_task = asyncio.create_task(open_host_page())

    loop = asyncio.get_running_loop()
    original_handlers: dict[signal.Signals, Any] = {}

    def request_stop(_signum: int, _frame: Any) -> None:
        loop.call_soon_threadsafe(stop_requested.set)

    handled_signals = [signal.SIGINT, signal.SIGTERM]
    if hasattr(signal, "SIGBREAK"):
        handled_signals.append(signal.SIGBREAK)
    for handled_signal in handled_signals:
        try:
            original_handlers[handled_signal] = signal.signal(handled_signal, request_stop)
        except (OSError, ValueError):
            pass

    server_tasks = [
        asyncio.create_task(public_server.serve(), name="public-server"),
        asyncio.create_task(host_server.serve(), name="host-server"),
    ]
    stop_task = asyncio.create_task(stop_requested.wait(), name="shutdown-request")
    try:
        done, _ = await asyncio.wait(
            [*server_tasks, stop_task], return_when=asyncio.FIRST_COMPLETED
        )
        public_server.should_exit = True
        host_server.should_exit = True
        results = await asyncio.gather(*server_tasks, return_exceptions=True)
        for result in results:
            if isinstance(result, BaseException):
                raise result
    finally:
        public_server.should_exit = True
        host_server.should_exit = True
        stop_task.cancel()
        with suppress(asyncio.CancelledError):
            await stop_task
        unfinished = [task for task in server_tasks if not task.done()]
        if unfinished:
            try:
                await asyncio.wait_for(
                    asyncio.gather(*unfinished, return_exceptions=True), timeout=5
                )
            except asyncio.TimeoutError:
                for task in unfinished:
                    task.cancel()
        for handled_signal, original_handler in original_handlers.items():
            signal.signal(handled_signal, original_handler)
        if browser_task:
            browser_task.cancel()
            with suppress(asyncio.CancelledError):
                await browser_task
        room.clear()


def main(network: NetworkConfig | None = None) -> None:
    try:
        if network is None:
            print("\n请选择使用方式：")
            print("  1. 房主：公网 IPv6")
            print("  2. 房主：虚拟局域网（组网由你自行处理）")
            print("  3. 访客：使用邀请链接加入")
            if os.name == "nt":
                print("  4. 房主：公网 IPv6 + HTTPS（自动申请或续期证书）")
            choice = input("请输入选项 [1]：").strip() or "1"
            if choice == "3":
                launch_guest_app()
                return
            if choice == "4" and os.name == "nt":
                from https_setup import main as start_https

                start_https()
                return
            network = choose_network(choice)
    except ValueError as error:
        report_startup_failure(f"启动失败：{error}")
        return
    except OSError as error:
        report_startup_failure(f"启动失败：{error}")
        return
    conflicts = occupied_ports(network)
    if conflicts:
        report_startup_failure("启动失败：以下端口已被占用：" + "、".join(conflicts))
        print("PrivateCast 可能已经在运行。请先检查是否已有房主页面或旧的命令窗口。")
        return
    password_prompt = "\n本次直播设置密码吗？（可留空）："
    password = getpass.getpass(password_prompt) if sys.stdin.isatty() else input(password_prompt)
    room = RoomState(password)
    password = ""
    try:
        asyncio.run(serve(room, network))
    except KeyboardInterrupt:
        pass
    except SystemExit as error:
        report_startup_failure(
            f"服务启动失败（退出代码 {error.code}）。请检查 8443/8765 端口是否被占用，以及 IPv6 是否已启用。"
        )
    except OSError as error:
        report_startup_failure(f"服务启动失败：{error}")
    except Exception:
        report_startup_failure("PrivateCast 遇到未预期错误：\n" + traceback.format_exc())
    finally:
        room.clear()


if __name__ == "__main__":
    main()
