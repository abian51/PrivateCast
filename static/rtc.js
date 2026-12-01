"use strict";

const role = document.body.dataset.role;
const rtcConfig = { iceServers: [] }; // Stage 1: host/LAN candidates only; no TURN service.

function setText(id, text, isError = false) {
  const node = document.getElementById(id);
  if (!node) return;
  node.textContent = text;
  node.classList.toggle("error", isError);
}

function renderMembers(id, members, includeHost = false) {
  const list = document.getElementById(id);
  list.replaceChildren();
  if (includeHost) {
    const item = document.createElement("li");
    item.textContent = "房主";
    list.append(item);
  }
  for (const member of members) {
    const item = document.createElement("li");
    item.textContent = member.nickname;
    list.append(item);
  }
  if (!includeHost && members.length === 0) {
    const item = document.createElement("li");
    item.className = "subtle";
    item.textContent = "暂无访客";
    list.append(item);
  }
}

function webSocketUrl() {
  const scheme = location.protocol === "https:" ? "wss:" : "ws:";
  return `${scheme}//${location.host}/ws`;
}

function setupDanmaku(getSocket) {
  const form = document.getElementById("danmaku-form");
  const input = document.getElementById("danmaku-input");
  const toggle = document.getElementById("danmaku-toggle");
  const layer = document.getElementById("danmaku-layer");
  const history = document.getElementById("danmaku-history");
  const clock = new Intl.DateTimeFormat("zh-CN", {
    hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
  });
  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
  let lastSent = -Infinity;

  function senderName(message) {
    if (message.role === "host") return "房主";
    return message.nickname ? `访客 · ${message.nickname}` : "访客";
  }

  function appendHistory(message) {
    if (typeof message.text !== "string") return;
    const item = document.createElement("li");
    if (Number.isFinite(message.sentAt)) {
      const time = document.createElement("time");
      time.textContent = clock.format(message.sentAt);
      item.append(time);
    }
    const name = document.createElement("strong");
    name.textContent = senderName(message);
    item.append(name, `：${message.text}`);
    history.append(item);
    if (history.children.length > 100) history.firstElementChild.remove();
  }

  form.onsubmit = (event) => {
    event.preventDefault();
    const text = input.value.trim();
    if (!text) return;
    const socket = getSocket();
    if (socket?.readyState !== WebSocket.OPEN) {
      setText("danmaku-status", "房间尚未连接，请稍后再发。");
      return;
    }
    if (performance.now() - lastSent < 2000) {
      setText("danmaku-status", "每两秒可发一条弹幕。");
      return;
    }
    socket.send(JSON.stringify({ type: "danmaku", text }));
    lastSent = performance.now();
    input.value = "";
    setText("danmaku-status", "");
  };

  toggle.onclick = () => {
    layer.hidden = !layer.hidden;
    toggle.setAttribute("aria-pressed", String(!layer.hidden));
    if (layer.hidden) layer.replaceChildren();
  };

  return (message) => {
    if (message.type === "ready") {
      history.replaceChildren();
      layer.replaceChildren();
      if (Array.isArray(message.danmakuHistory)) {
        message.danmakuHistory.forEach(appendHistory);
      }
      history.scrollTop = history.scrollHeight;
      return;
    }
    if (message.type === "danmaku-wait") {
      setText("danmaku-status", "每两秒可发一条弹幕。");
      return;
    }
    const atBottom = history.scrollHeight - history.scrollTop - history.clientHeight < 24;
    appendHistory(message);
    if (atBottom) history.scrollTop = history.scrollHeight;
    if (layer.hidden || !layer.clientWidth || typeof message.text !== "string") return;
    const occupied = new Set(Array.from(layer.children, (line) => Number(line.dataset.lane)));
    const laneCount = Math.max(1, Math.floor(layer.clientHeight / 30));
    let lane = 0;
    while (lane < laneCount && occupied.has(lane)) lane += 1;
    if (lane === laneCount) return;
    const line = document.createElement("span");
    line.className = "danmaku-line";
    line.dataset.lane = lane;
    line.style.top = `${lane * 30 + 4}px`;
    line.textContent = `${senderName(message)}：${message.text}`;
    layer.append(line);
    if (reducedMotion.matches) {
      line.style.left = "12px";
      line.style.whiteSpace = "normal";
      line.style.overflowWrap = "anywhere";
      setTimeout(() => line.remove(), 4000);
      return;
    }
    const animation = line.animate([
      { transform: `translateX(${layer.clientWidth}px)` },
      { transform: "translateX(-100%)" },
    ], 6500);
    animation.onfinish = () => line.remove();
  };
}

function currentPlatformName() {
  const platform = (navigator.userAgentData?.platform || navigator.platform || navigator.userAgent || "").toLowerCase();
  if (platform.includes("mac")) return "macOS";
  if (platform.includes("win")) return "Windows";
  return "系统";
}

function permissionHelp(deviceName) {
  const platformName = currentPlatformName();
  if (platformName === "macOS") {
    return `无法开启${deviceName}，请检查 macOS“系统设置 > 隐私与安全性”里的${deviceName}权限，以及浏览器站点权限和设备占用。`;
  }
  if (platformName === "Windows") {
    return `无法开启${deviceName}，请检查 Windows 隐私设置、浏览器权限和设备占用。`;
  }
  return `无法开启${deviceName}，请检查系统隐私设置、浏览器权限和设备占用。`;
}

function screenShareHelp() {
  if (currentPlatformName() === "macOS") {
    return "无法开始共享：请检查 macOS“系统设置 > 隐私与安全性 > 屏幕与系统音频录制”里的浏览器权限，然后重新打开浏览器再试。";
  }
  return "你取消了共享选择，或浏览器未授予屏幕共享权限。";
}

function attachPerfectNegotiation(pc, peerId, polite, sendSignal) {
  let makingOffer = false;
  let ignoreOffer = false;
  let settingRemoteAnswer = false;
  let incoming = Promise.resolve();
  const pendingCandidates = [];

  pc.onicecandidate = ({ candidate }) => {
    if (candidate) sendSignal(peerId, { candidate });
  };
  pc.onnegotiationneeded = async () => {
    try {
      makingOffer = true;
      await pc.setLocalDescription();
      sendSignal(peerId, { description: pc.localDescription });
    } catch (error) {
      console.error("协商失败", error);
    } finally {
      makingOffer = false;
    }
  };

  return (data) => incoming = incoming.then(async () => {
    try {
      if (data.description) {
        const description = data.description;
        const readyForOffer = !makingOffer &&
          (pc.signalingState === "stable" || settingRemoteAnswer);
        const collision = description.type === "offer" && !readyForOffer;
        ignoreOffer = !polite && collision;
        if (ignoreOffer) return;
        settingRemoteAnswer = description.type === "answer";
        await pc.setRemoteDescription(description);
        settingRemoteAnswer = false;
        for (const candidate of pendingCandidates.splice(0)) {
          await pc.addIceCandidate(candidate).catch(console.error);
        }
        if (description.type === "offer") {
          await pc.setLocalDescription();
          sendSignal(peerId, { description: pc.localDescription });
        }
      } else if (data.candidate) {
        if (ignoreOffer) return;
        if (!pc.remoteDescription) {
          pendingCandidates.push(data.candidate);
          return;
        }
        try {
          await pc.addIceCandidate(data.candidate);
        } catch (error) {
          if (!ignoreOffer) throw error;
        }
      }
    } catch (error) {
      settingRemoteAnswer = false;
      console.error("处理 WebRTC 信令失败", error);
    }
  });
}

function setupHostControl(socket) {
  const panel = document.getElementById("remote-host");
  if (!panel) return () => {};
  const send = (type, data = {}) => {
    if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type, ...data }));
  };
  const password = document.getElementById("remote-password");
  const requests = document.getElementById("remote-requests");
  requests.onchange = () => send("control-requests", { enabled: requests.checked });
  let retry = null;
  document.getElementById("remote-settings").onsubmit = (event) => {
    event.preventDefault();
    send("control-config", {
      requests: requests.checked,
      account: document.getElementById("remote-account").value.trim(),
      password: password.value,
    });
    password.value = "";
  };
  document.getElementById("remote-revoke").onclick = () => send("control-revoke");
  document.getElementById("remote-reset").onclick = () => send("control-reset");
  return (state) => {
    clearTimeout(retry);
    if (!state?.available) {
      panel.hidden = true;
      return;
    }
    panel.hidden = false;
    requests.checked = state.requestsConfigured === true;
    document.getElementById("remote-reset").hidden = !state.disabled;
    setText("remote-host-status", state.disabled ? "重复触发保护，远控已停用。"
      : state.locked ? "远控已锁定 15 分钟。"
      : !state.secure ? "本次使用 HTTP 开播。使用 HTTPS 邀请链接开播后可远控。"
      : state.controller ? `当前控制者：${state.controller}`
      : state.request || state.direct ? "远控已就绪。" : "远控未开放。");
    if (state.locked && !state.disabled) retry = setTimeout(() => send("control-state-request"), 15000);
    const pending = document.getElementById("remote-pending");
    pending.replaceChildren();
    for (const guest of state.pending || []) {
      const row = document.createElement("li");
      row.textContent = `${guest.nickname} 申请控制 `;
      for (const [title, allow] of [["同意", true], ["拒绝", false]]) {
        const button = document.createElement("button");
        button.className = "button";
        button.textContent = title;
        button.onclick = () => send("control-decision", { guest: guest.id, requestId: guest.requestId, allow });
        row.append(button);
      }
      pending.append(row);
    }
  };
}

function setupGuestControl(getSocket, video) {
  const panel = document.getElementById("remote-guest");
  if (!panel) return () => {};
  const request = document.getElementById("remote-request");
  const release = document.getElementById("remote-release");
  const login = document.getElementById("remote-login");
  let active = false;
  let retry = null;
  const send = (type, data = {}) => {
    const socket = getSocket();
    if (socket?.readyState === WebSocket.OPEN && !(data.action === "move" && socket.bufferedAmount >= 65536)) {
      socket.send(JSON.stringify({ type, ...data }));
    }
  };
  request.onclick = () => send("control-request");
  function releaseControl() {
    active = false;
    send("control-release");
  }
  release.onclick = releaseControl;
  document.addEventListener("keydown", (event) => {
    if (active && event.key === "Escape") {
      event.preventDefault();
      releaseControl();
    }
  }, true);
  login.onsubmit = (event) => {
    event.preventDefault();
    const password = document.getElementById("remote-login-password");
    send("control-login", { account: document.getElementById("remote-login-account").value.trim(), password: password.value });
    password.value = "";
  };
  let lastMove = -Infinity;
  function pointer(event, action, extra = {}) {
    if (!active || !video.videoWidth || !video.videoHeight) return;
    const box = video.getBoundingClientRect();
    if (!box.width || !box.height) return;
    const scale = Math.min(box.width / video.videoWidth, box.height / video.videoHeight);
    const width = video.videoWidth * scale;
    const height = video.videoHeight * scale;
    const x = (event.clientX - box.left - (box.width - width) / 2) / width;
    const y = (event.clientY - box.top - (box.height - height) / 2) / height;
    if (x < 0 || x > 1 || y < 0 || y > 1) return;
    event.preventDefault();
    send("control-input", { action, x, y, ...extra });
    if (action === "click") video.focus({ preventScroll: true });
  }
  video.addEventListener("pointermove", (event) => {
    if (!active || performance.now() - lastMove < 25) return;
    lastMove = performance.now();
    pointer(event, "move");
  });
  video.addEventListener("pointerup", (event) => pointer(event, "click", { button: event.button }));
  video.addEventListener("contextmenu", (event) => { if (active) event.preventDefault(); });
  video.addEventListener("wheel", (event) => {
    if (event.deltaY) pointer(event, "wheel", { delta: Math.sign(event.deltaY) });
  }, { passive: false });
  video.addEventListener("keydown", (event) => {
    if (!active || event.isComposing) return;
    if (event.ctrlKey || event.altKey || event.metaKey) return;
    if ([...event.key].length !== 1 && !/^(Arrow(Left|Right|Up|Down)|Backspace|Delete|Home|End|Page(Up|Down)|Enter)$/.test(event.key)) return;
    event.preventDefault();
    send("control-input", { action: "key", key: event.key });
  });
  return (state) => {
    clearTimeout(retry);
    active = state?.active === true;
    video.tabIndex = active ? 0 : -1;
    video.dataset.control = active ? "active" : "";
    panel.hidden = !state?.available;
    request.hidden = active || state?.awaitingApproval || !state?.request;
    login.hidden = active || !state?.direct;
    release.hidden = !active && !state?.awaitingApproval;
    release.textContent = active ? "结束控制" : "取消申请";
    setText("remote-guest-status", active ? "已获得控制权。点击画面后可使用键盘，按 Esc 结束。"
      : state?.disabled ? "房主端已停用远控。"
      : state?.locked ? "远控暂时锁定，15 分钟后可重试。"
      : state && !state.secure ? "远控需要使用 HTTPS 邀请链接。"
      : state?.busy ? "已有其他访客正在控制。"
      : state?.awaitingApproval ? "已提交申请，等待房主同意。"
      : state?.waitingForMedia ? "正在等待与房主建立媒体连接。"
      : state?.request || state?.direct ? "" : "房主尚未开放远控。");
    if (state?.locked && !state.disabled) retry = setTimeout(() => send("control-state-request"), 15000);
  };
}

async function startHost() {
  const config = await fetch("/api/host-config", { cache: "no-store" }).then((r) => r.json());
  const guestLink = document.getElementById("guest-link");
  guestLink.textContent = config.guestUrl;
  document.getElementById("copy-link").onclick = async () => {
    try {
      await navigator.clipboard.writeText(config.guestUrl);
      setText("notice", "邀请链接已复制，可以发给运行 PrivateCast 的访客。");
    } catch {
      setText("notice", "复制失败，请手动复制上方链接。", true);
    }
  };
  document.getElementById("shutdown").onclick = async () => {
    if (!window.confirm("确定退出 PrivateCast？所有访客都会断开，端口将被释放。")) return;
    const button = document.getElementById("shutdown");
    button.disabled = true;
    setText("notice", "正在退出并释放端口…");
    try {
      const response = await fetch("/api/shutdown", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: config.token }),
      });
      if (!response.ok) throw new Error("退出请求被拒绝");
    } catch (error) {
      button.disabled = false;
      setText("notice", `无法退出：${error.message}`, true);
    }
  };

  const socket = new WebSocket(config.signalingUrl);
  const receiveControl = setupHostControl(socket);
  const receiveDanmaku = setupDanmaku(() => socket);
  const peers = new Map();
  const displaySenders = new Map();
  const hostMicSenders = new Map();
  const hostCameraSenders = new Map();
  const relaySenders = new Map(); // target guest -> (source guest -> sender)
  const guestAudio = new Map();
  let displayStream = null;
  let micStream = null;
  let cameraStream = null;
  const resolutionSelect = document.getElementById("resolution");
  const frameRateSelect = document.getElementById("frame-rate");
  const bitrateSelect = document.getElementById("bitrate");
  const captureStatus = document.getElementById("capture-status");
  const shareButton = document.getElementById("share");
  const senderUpdates = new WeakMap();
  let networkBudget = null;
  let assessment = 0;
  let measuring = false;
  let captureUpdate = Promise.resolve();
  let appliedQuality = null;

  function selectedQuality() {
    // Leave headroom for audio and short drops in capacity.
    const budget = networkBudget ?? 0;
    const automaticResolution = budget >= 11 ? "2560x1440" : budget >= 4 ? "1920x1080" : "1280x720";
    const resolution = resolutionSelect.value === "auto" ? automaticResolution : resolutionSelect.value;
    const threshold = { "1280x720": 4, "1920x1080": 7, "2560x1440": 16, native: 16 };
    const frameRate = frameRateSelect.value === "auto"
      ? (budget >= threshold[resolution] ? 60 : 30) : Number(frameRateSelect.value);
    return { resolution, frameRate };
  }

  function captureVideoConstraints({ resolution, frameRate }) {
    if (resolution === "native") {
      return { frameRate: { ideal: frameRate, max: frameRate } };
    }
    const [width, height] = resolution.split("x").map(Number);
    return {
      width: { ideal: width, max: width },
      height: { ideal: height, max: height },
      frameRate: { ideal: frameRate, max: frameRate },
    };
  }

  function showCaptureSettings(track) {
    const { width, height, frameRate } = track.getSettings();
    const resolution = width && height ? ` · ${width} × ${height}` : "";
    const configured = frameRate > 0 ? ` · 采集设置 ${Math.round(frameRate)} FPS` : "";
    const auto = resolutionSelect.value === "auto" || frameRateSelect.value === "auto" || bitrateSelect.value === "auto";
    const network = !auto ? "" : measuring ? " · 正在估算连接带宽…"
      : networkBudget === null ? " · 暂无连接带宽估计" : ` · 每位观众预算约 ${networkBudget.toFixed(1)} Mbps`;
    captureStatus.textContent = `目标 ${appliedQuality.frameRate} FPS${resolution}${configured}${network}`;
  }

  function applyScreenEncoding(sender, track) {
    const update = (senderUpdates.get(sender) || Promise.resolve()).catch(() => {}).then(async () => {
      if (sender.track !== track || displayStream?.getVideoTracks()[0] !== track) return;
      const parameters = sender.getParameters();
      if (!parameters.encodings?.length) return; // Retried once negotiation is stable.
      const { width = 1920, height = 1080 } = track.getSettings();
      const autoBitrate = Math.max(2500, Math.min(12000,
        Math.round(8000 * width * height * appliedQuality.frameRate / (1920 * 1080 * 60))));
      const networkLimit = networkBudget === null ? Infinity : Math.max(300, Math.floor(networkBudget * 1000));
      const bitrate = bitrateSelect.value === "auto" ? Math.min(autoBitrate, networkLimit) : Number(bitrateSelect.value);
      parameters.degradationPreference = "maintain-resolution";
      for (const encoding of parameters.encodings) {
        encoding.maxBitrate = bitrate * 1000;
        encoding.maxFramerate = appliedQuality.frameRate;
      }
      await sender.setParameters(parameters);
    });
    senderUpdates.set(sender, update);
    return update;
  }

  async function configureVideoSenders(groups, track = displayStream?.getVideoTracks()[0]) {
    if (!track) return;
    const updates = [...groups].flat().filter((sender) => sender.track === track)
      .map((sender) => applyScreenEncoding(sender, track));
    const results = await Promise.allSettled(updates);
    if (displayStream?.getVideoTracks()[0] === track && results.some((item) => item.status === "rejected")) {
      setText("notice", "部分观众连接未能应用全部视频编码设置。", true);
    }
  }

  function updateQuality() {
    const track = displayStream?.getVideoTracks()[0];
    if (!track) return;
    captureUpdate = captureUpdate.then(async () => {
      if (displayStream?.getVideoTracks()[0] !== track) return;
      const requested = selectedQuality();
      if (requested.resolution !== appliedQuality.resolution || requested.frameRate !== appliedQuality.frameRate) {
        await track.applyConstraints(captureVideoConstraints(requested));
        if (displayStream?.getVideoTracks()[0] !== track) return;
        appliedQuality = requested;
      }
      showCaptureSettings(track);
      await configureVideoSenders(displaySenders.values(), track);
    }).catch(() => {
      if (displayStream?.getVideoTracks()[0] === track) {
        showCaptureSettings(track);
        setText("notice", "当前共享来源无法应用所选分辨率或帧率，已保留原采集设置。", true);
      }
    });
  }

  resolutionSelect.onchange = frameRateSelect.onchange = bitrateSelect.onchange = updateQuality;

  async function measureNetwork() {
    const run = ++assessment;
    const track = displayStream?.getVideoTracks()[0];
    if (!track) return;
    const connections = [...peers.values()].map(({ pc }) => pc)
      .filter((pc) => pc.connectionState === "connected");
    measuring = connections.length > 0;
    showCaptureSettings(track);
    const budgets = [];
    for (let sample = 0; measuring && sample < 3; sample += 1) {
      await new Promise((resolve) => setTimeout(resolve, 1500));
      if (run !== assessment || displayStream?.getVideoTracks()[0] !== track) return;
      const estimates = await Promise.all(connections.map(async (pc) => {
        const stats = await pc.getStats().catch(() => null);
        const transport = stats && [...stats.values()].find((item) => item.selectedCandidatePairId);
        return transport && stats.get(transport.selectedCandidatePairId)?.availableOutgoingBitrate;
      }));
      if (estimates.every((value) => Number.isFinite(value) && value > 0)) {
        budgets.push(Math.min(...estimates) * 0.75 / (connections.length * 1e6));
      }
    }
    if (run !== assessment || displayStream?.getVideoTracks()[0] !== track) return;
    measuring = false;
    budgets.sort((a, b) => a - b);
    networkBudget = budgets[Math.floor((budgets.length - 1) / 2)] ?? null;
    updateQuality();
  }

  const sendSignal = (to, data) => {
    if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: "signal", to, data }));
  };

  function sendHostState() {
    if (socket.readyState !== WebSocket.OPEN) return;
    const screen = displayStream?.getVideoTracks()[0];
    socket.send(JSON.stringify({
      type: "host-state",
      sharing: Boolean(displayStream),
      controlScreen: screen?.readyState === "live" && !screen.muted && screen.getSettings().displaySurface === "monitor",
      shareHasAudio: Boolean(displayStream?.getAudioTracks().length),
      screenTrackId: displayStream?.getVideoTracks()[0]?.id || null,
      hostCameraTrackId: cameraStream?.getVideoTracks()[0]?.id || null,
      screenStreamId: displayStream?.id || null,
      hostCameraStreamId: cameraStream?.id || null,
    }));
  }

  function addCurrentTracks(id, pc) {
    if (displayStream) {
      const senders = displayStream.getTracks().map((track) => pc.addTrack(track, displayStream));
      displaySenders.set(id, senders);
      configureVideoSenders([senders]);
    }
    if (micStream) {
      hostMicSenders.set(id, pc.addTrack(micStream.getAudioTracks()[0], micStream));
    }
    if (cameraStream) {
      hostCameraSenders.set(id, pc.addTrack(cameraStream.getVideoTracks()[0], cameraStream));
    }
    const relays = new Map();
    for (const [sourceId, entry] of guestAudio) {
      if (sourceId !== id && entry.track.readyState === "live") {
        relays.set(sourceId, pc.addTrack(entry.track, new MediaStream([entry.track])));
      }
    }
    relaySenders.set(id, relays);
  }

  function removeGuestAudio(sourceId) {
    const entry = guestAudio.get(sourceId);
    if (entry) entry.element.remove();
    guestAudio.delete(sourceId);
    for (const [targetId, senders] of relaySenders) {
      const sender = senders.get(sourceId);
      if (sender) {
        peers.get(targetId)?.pc.removeTrack(sender);
        senders.delete(sourceId);
      }
    }
  }

  function receiveGuestAudio(sourceId, track) {
    removeGuestAudio(sourceId);
    const element = document.createElement("audio");
    element.autoplay = true;
    element.srcObject = new MediaStream([track]);
    element.dataset.guest = sourceId;
    document.body.append(element);
    element.play().catch(() => setText("notice", "浏览器拦截了来宾声音，请点击“启用来宾声音”。"));
    guestAudio.set(sourceId, { track, element });
    track.onended = () => removeGuestAudio(sourceId);
    for (const [targetId, peer] of peers) {
      if (targetId !== sourceId) {
        const sender = peer.pc.addTrack(track, new MediaStream([track]));
        relaySenders.get(targetId)?.set(sourceId, sender);
      }
    }
  }

  function receiveGuestCamera(sourceId, track) {
    const container = document.getElementById("guest-cameras");
    container.querySelector(`[data-camera="${sourceId}"]`)?.remove();
    container.querySelector("p")?.remove();
    const tile = document.createElement("div");
    tile.className = "camera-tile";
    tile.dataset.camera = sourceId;
    const video = document.createElement("video");
    video.autoplay = true;
    video.playsInline = true;
    video.muted = true;
    video.srcObject = new MediaStream([track]);
    const label = document.createElement("span");
    label.textContent = "观众摄像头";
    tile.append(video, label);
    container.append(tile);
    track.onended = () => {
      tile.remove();
      if (!container.querySelector(".camera-tile")) {
        const empty = document.createElement("p");
        empty.className = "subtle";
        empty.textContent = "暂无观众画面";
        container.append(empty);
      }
    };
  }

  function createPeer(id, session) {
    if (peers.has(id)) return peers.get(id);
    const pc = new RTCPeerConnection(rtcConfig);
    const handleSignal = attachPerfectNegotiation(pc, id, false, sendSignal);
    pc.onsignalingstatechange = () => {
      if (peers.get(id)?.pc === pc && pc.signalingState === "stable") {
        configureVideoSenders([displaySenders.get(id) || []]);
      }
    };
    pc.ontrack = ({ track }) => {
      if (track.kind === "audio") receiveGuestAudio(id, track);
      else if (track.kind === "video") receiveGuestCamera(id, track);
    };
    pc.onconnectionstatechange = () => {
      if (peers.get(id)?.pc !== pc) return;
      measureNetwork();
      if (session && socket.readyState === WebSocket.OPEN) {
        socket.send(JSON.stringify({ type: "control-media", guest: id, session, connected: pc.connectionState === "connected" }));
      }
      if (["failed", "disconnected"].includes(pc.connectionState)) {
        setText("notice", `与一位访客的媒体连接${pc.connectionState === "failed" ? "失败" : "已中断"}。`, true);
      }
    };
    peers.set(id, { pc, handleSignal });
    addCurrentTracks(id, pc);
    return peers.get(id);
  }

  function removePeer(id) {
    const peer = peers.get(id);
    if (peer) peer.pc.close();
    peers.delete(id);
    displaySenders.delete(id);
    hostMicSenders.delete(id);
    hostCameraSenders.delete(id);
    relaySenders.delete(id);
    removeGuestAudio(id);
    if (peer) measureNetwork();
    document.querySelector(`[data-camera="${id}"]`)?.remove();
  }

  socket.onopen = () => socket.send(JSON.stringify({ type: "auth", role: "host", token: config.token }));
  socket.onmessage = async ({ data }) => {
    const message = JSON.parse(data);
    if (message.type === "control-state") {
      receiveControl(message);
    } else if (message.type === "control-notice") {
      setText("remote-host-status", message.text, true);
    } else if (message.type === "danmaku" || message.type === "danmaku-wait") {
      receiveDanmaku(message);
    } else if (message.type === "ready" || message.type === "members") {
      if (message.type === "ready") {
        receiveDanmaku(message);
        receiveControl(message.control);
      }
      renderMembers("members", message.members || []);
    } else if (message.type === "peer-ready") {
      if (peers.has(message.participantId)) removePeer(message.participantId);
      createPeer(message.participantId, message.session);
    } else if (message.type === "peer-left") {
      removePeer(message.participantId);
    } else if (message.type === "signal") {
      await createPeer(message.from).handleSignal(message.data);
    }
  };
  socket.onclose = () => {
    receiveControl(null);
    ++assessment;
    captureStatus.textContent = "";
    for (const id of [...peers.keys()]) removePeer(id);
    displayStream?.getTracks().forEach((track) => track.stop());
    micStream?.getTracks().forEach((track) => track.stop());
    cameraStream?.getTracks().forEach((track) => track.stop());
    displayStream = null;
    micStream = null;
    cameraStream = null;
    document.getElementById("preview").srcObject = null;
    document.getElementById("host-camera-preview").srcObject = null;
    document.getElementById("host-camera-preview").hidden = true;
    document.getElementById("host-empty").hidden = false;
    setText("notice", "PrivateCast 已停止，媒体连接和本机采集均已关闭。", true);
  };

  async function stopShare() {
    if (!displayStream) return;
    const oldStream = displayStream;
    displayStream = null;
    ++assessment;
    measuring = false;
    for (const [id, senders] of displaySenders) {
      const pc = peers.get(id)?.pc;
      if (pc) senders.forEach((sender) => pc.removeTrack(sender));
    }
    displaySenders.clear();
    oldStream.getTracks().forEach((track) => track.stop());
    document.getElementById("preview").srcObject = null;
    document.getElementById("host-empty").hidden = false;
    shareButton.textContent = "开始共享";
    captureStatus.textContent = "";
    resolutionSelect.disabled = false;
    frameRateSelect.disabled = false;
    setText("notice", "共享已停止，访客仍留在房间中。可随时重新共享。");
    sendHostState();
  }

  shareButton.onclick = async () => {
    if (displayStream) return stopShare();
    shareButton.disabled = true;
    resolutionSelect.disabled = true;
    frameRateSelect.disabled = true;
    networkBudget = null;
    const requested = selectedQuality();
    try {
      const stream = await navigator.mediaDevices.getDisplayMedia({
        video: captureVideoConstraints(requested),
        audio: true,
      });
      if (socket.readyState !== WebSocket.OPEN) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      displayStream = stream;
      appliedQuality = requested;
      const videoTrack = stream.getVideoTracks()[0];
      if (videoTrack) {
        if ("contentHint" in videoTrack) videoTrack.contentHint = "detail";
        videoTrack.onended = stopShare;
        videoTrack.onmute = sendHostState;
        videoTrack.onunmute = sendHostState;
        showCaptureSettings(videoTrack);
      }
      const preview = document.getElementById("preview");
      preview.srcObject = stream;
      document.getElementById("host-empty").hidden = true;
      shareButton.textContent = "停止共享";
      const tracks = stream.getTracks();
      for (const [id, peer] of peers) {
        const senders = tracks.map((track) => peer.pc.addTrack(track, stream));
        displaySenders.set(id, senders);
        configureVideoSenders([senders]);
      }
      if (stream.getAudioTracks().length === 0) {
        setText("notice", "画面已共享，但当前共享来源未提供声音；请尝试选择支持音频的标签页或整个屏幕。", true);
      } else {
        setText("notice", "画面与共享音轨已发送。建议佩戴耳机以避免回声。");
      }
      sendHostState();
      measureNetwork();
    } catch (error) {
      if (displayStream) await stopShare();
      if (error.name !== "NotAllowedError") setText("notice", `无法开始共享：${error.message}`, true);
      else setText("notice", screenShareHelp(), true);
    } finally {
      shareButton.disabled = false;
      resolutionSelect.disabled = false;
      frameRateSelect.disabled = false;
    }
  };

  document.getElementById("mic").onclick = async () => {
    const button = document.getElementById("mic");
    if (micStream) {
      for (const [id, sender] of hostMicSenders) peers.get(id)?.pc.removeTrack(sender);
      hostMicSenders.clear();
      micStream.getTracks().forEach((track) => track.stop());
      micStream = null;
      button.textContent = "开启麦克风";
      setText("notice", "房主麦克风已关闭。");
      return;
    }
    try {
      micStream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true }, video: false });
      const track = micStream.getAudioTracks()[0];
      for (const [id, peer] of peers) hostMicSenders.set(id, peer.pc.addTrack(track, micStream));
      button.textContent = "静音麦克风";
      setText("notice", "房主麦克风已开启。建议佩戴耳机。");
    } catch {
      setText("notice", permissionHelp("麦克风"), true);
    }
  };

  document.getElementById("host-camera-toggle").onclick = async () => {
    const button = document.getElementById("host-camera-toggle");
    const preview = document.getElementById("host-camera-preview");
    if (cameraStream) {
      for (const [id, sender] of hostCameraSenders) peers.get(id)?.pc.removeTrack(sender);
      hostCameraSenders.clear();
      cameraStream.getTracks().forEach((track) => track.stop());
      cameraStream = null;
      preview.srcObject = null;
      preview.hidden = true;
      button.textContent = "开启摄像头";
      setText("notice", "主播摄像头已关闭。");
      sendHostState();
      return;
    }
    try {
      cameraStream = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 30, max: 30 } },
        audio: false,
      });
      const track = cameraStream.getVideoTracks()[0];
      preview.srcObject = cameraStream;
      preview.hidden = false;
      for (const [id, peer] of peers) hostCameraSenders.set(id, peer.pc.addTrack(track, cameraStream));
      track.onended = () => button.click();
      button.textContent = "关闭摄像头";
      setText("notice", "主播摄像头已开启。");
      sendHostState();
    } catch {
      cameraStream = null;
      setText("notice", permissionHelp("摄像头"), true);
    }
  };

  document.getElementById("unlock-audio").onclick = async () => {
    const results = await Promise.allSettled([...guestAudio.values()].map((entry) => entry.element.play()));
    setText("notice", results.some((item) => item.status === "rejected") ? "仍无法播放来宾声音，请检查站点声音权限。" : "来宾声音已启用。", results.some((item) => item.status === "rejected"));
  };
}

async function startGuest() {
  const transport = window.privateCastTransport;
  const guestFetch = transport ? transport.request : (...args) => fetch(...args);
  if (!window.RTCPeerConnection) {
    setText("join-error", "当前浏览器不支持 WebRTC，请使用最新版 Chrome、Edge 或 Brave。", true);
    document.querySelector("#join-form button").disabled = true;
    return;
  }
  const localMediaAvailable = Boolean(window.isSecureContext && navigator.mediaDevices?.getUserMedia);
  const microphoneButton = document.getElementById("guest-mic");
  if (!localMediaAvailable) {
    microphoneButton.disabled = true;
    microphoneButton.textContent = "HTTP 模式无法开麦";
    microphoneButton.title = "远程 HTTP 页面不是安全上下文，但仍可观看和收听直播。";
  }
  const configResponse = await guestFetch("/api/config", { cache: "no-store" });
  const config = await configResponse.json();
  if (!configResponse.ok) throw new Error(config.message || "无法连接房主。");
  document.getElementById("password-field").hidden = !config.passwordRequired;
  let socket = null;
  const receiveDanmaku = setupDanmaku(() => socket);
  let pc = null;
  let handleSignal = null;
  let micStream = null;
  let micSender = null;
  let cameraStream = null;
  let cameraSender = null;
  let activeSession = null;
  let reconnectTimer = null;
  let reconnectDelay = 1500;
  let intentionalLeaving = false;
  const sessionStorageKey = "privatecast-guest-session-v1";
  const remoteStream = new MediaStream();
  const remoteVideoTracks = new Map();
  const remoteVideoStreams = new Map();
  const video = document.getElementById("remote-video");
  const receiveControl = setupGuestControl(() => socket, video);
  const hostCamera = document.getElementById("host-camera");
  const appleWebKit = /AppleWebKit/.test(navigator.userAgent) &&
    (/iPhone|iPad|iPod/.test(navigator.userAgent) ||
      (/Macintosh/.test(navigator.userAgent) && !/Chrome|Chromium|Edg/.test(navigator.userAgent)));
  video.muted = appleWebKit;
  video.srcObject = remoteStream;
  let latestHostState = { screenTrackId: null, hostCameraTrackId: null };

  function playVideo(element) {
    element.play().catch((error) => {
      if (error.name === "NotAllowedError") {
        setText("guest-notice", "请点击“播放 / 开启声音”继续观看。");
      }
    });
  }

  function renderHostVideoTracks() {
    const screenTrack = remoteVideoStreams.get(latestHostState.screenStreamId) ||
      remoteVideoTracks.get(latestHostState.screenTrackId);
    const cameraTrack = remoteVideoStreams.get(latestHostState.hostCameraStreamId) ||
      remoteVideoTracks.get(latestHostState.hostCameraTrackId);
    const [previousScreen] = remoteStream.getVideoTracks();
    if (previousScreen !== screenTrack) {
      if (previousScreen) remoteStream.removeTrack(previousScreen);
      if (screenTrack) remoteStream.addTrack(screenTrack);
    }
    if (hostCamera.srcObject?.getVideoTracks()[0] !== cameraTrack) {
      hostCamera.srcObject = cameraTrack ? new MediaStream([cameraTrack]) : null;
    }
    hostCamera.hidden = !cameraTrack;
    document.getElementById("guest-empty").hidden = Boolean(screenTrack || cameraTrack);
    if (screenTrack || remoteStream.getAudioTracks().length) playVideo(video);
    if (cameraTrack) playVideo(hostCamera);
  }

  function sendSignal(_peerId, data) {
    if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: "signal", to: "host", data }));
  }

  function createPeer() {
    pc = new RTCPeerConnection(rtcConfig);
    handleSignal = attachPerfectNegotiation(pc, "host", true, sendSignal);
    pc.ontrack = ({ track, streams }) => {
      if (track.kind === "video") {
        remoteVideoTracks.set(track.id, track);
        for (const stream of streams) remoteVideoStreams.set(stream.id, track);
        track.onended = () => {
          remoteVideoTracks.delete(track.id);
          for (const stream of streams) {
            if (remoteVideoStreams.get(stream.id) === track) remoteVideoStreams.delete(stream.id);
          }
          renderHostVideoTracks();
        };
        track.onunmute = renderHostVideoTracks;
      } else if (![...remoteStream.getTracks()].some((item) => item.id === track.id)) {
        remoteStream.addTrack(track);
      }
      renderHostVideoTracks();
    };
    pc.onconnectionstatechange = () => {
      if (pc.connectionState === "failed") setText("guest-notice", "媒体连接失败。当前网络可能无法直接建立 WebRTC 连接。", true);
      else if (pc.connectionState === "disconnected") setText("guest-notice", "媒体连接已中断，正在等待恢复…", true);
    };
  }

  function loadSavedSession() {
    try {
      const saved = JSON.parse(localStorage.getItem(sessionStorageKey));
      return saved && typeof saved.token === "string" && typeof saved.nickname === "string" ? saved : null;
    } catch {
      return null;
    }
  }

  function saveSession(session) {
    activeSession = session;
    try {
      localStorage.setItem(sessionStorageKey, JSON.stringify({
        token: session.token,
        participantId: session.participantId,
        nickname: session.nickname,
      }));
    } catch {
      // Some private browsing modes disable persistent browser storage.
    }
  }

  function clearSavedSession() {
    activeSession = null;
    try { localStorage.removeItem(sessionStorageKey); } catch {}
  }

  function stopGuestMedia() {
    pc?.close();
    micStream?.getTracks().forEach((track) => track.stop());
    cameraStream?.getTracks().forEach((track) => track.stop());
    micStream = null;
    micSender = null;
    cameraStream = null;
    cameraSender = null;
    if (localMediaAvailable) {
      document.getElementById("guest-mic").textContent = "开启麦克风";
      document.getElementById("guest-camera").textContent = "开启摄像头";
    }
    remoteVideoTracks.clear();
    remoteVideoStreams.clear();
    for (const track of remoteStream.getTracks()) remoteStream.removeTrack(track);
    hostCamera.srcObject = null;
    hostCamera.hidden = true;
  }

  function connectSession(session, restoring = false) {
    clearTimeout(reconnectTimer);
    pc?.close();
    createPeer();
    const currentPeer = pc;
    const currentSocket = transport ? transport.connect() : new WebSocket(webSocketUrl());
    socket = currentSocket;
    currentSocket.onopen = () => currentSocket.send(JSON.stringify({ type: "auth", role: "guest", token: session.token }));
    currentSocket.onmessage = async ({ data }) => {
      if (currentSocket !== socket) return;
      const message = JSON.parse(data);
      if (message.type === "control-state") {
        receiveControl(message);
      } else if (message.type === "control-notice") {
        setText("remote-guest-status", message.text, true);
      } else if (message.type === "danmaku" || message.type === "danmaku-wait") {
        receiveDanmaku(message);
      } else if (message.type === "ready") {
        receiveControl(message.control);
        receiveDanmaku(message);
        reconnectDelay = 1500;
        latestHostState = message;
        renderHostVideoTracks();
        document.getElementById("nickname").value = session.nickname;
        document.getElementById("join-card").hidden = true;
        document.getElementById("viewer").hidden = false;
        const history = document.getElementById("danmaku-history");
        history.scrollTop = history.scrollHeight;
        document.querySelector("#join-form button").disabled = false;
        if (restoring) setText("guest-notice", "已恢复上次观看，无需重新输入昵称和密码。");
        else if (message.sharing && !message.shareHasAudio) setText("guest-notice", "直播画面正在共享，但当前来源没有游戏声音。");
        else if (!localMediaAvailable) setText("guest-notice", "当前为远程 HTTP 只看只听模式：可以播放画面和共享声音，但访客不能开麦或摄像头。");
      } else if (message.type === "signal") {
        await handleSignal(message.data);
      } else if (message.type === "members") {
        renderMembers("guest-members", message.members || [], true);
      } else if (message.type === "host-state") {
        latestHostState = message;
        renderHostVideoTracks();
        if (!message.sharing) setText("guest-notice", "房主已停止共享，仍可留在房间等待重新共享。");
        else if (!message.shareHasAudio) setText("guest-notice", "画面已恢复，但当前共享来源没有游戏声音。");
        else setText("guest-notice", "直播已恢复。");
      } else if (message.type === "host-offline") {
        latestHostState = {};
        renderHostVideoTracks();
        setText("guest-notice", "房主页面已断开，正在等待房主重新连接。", true);
      }
    };
    currentSocket.onclose = (event) => {
      if (socket !== currentSocket) return;
      receiveControl(null);
      currentPeer.close();
      stopGuestMedia();
      if (intentionalLeaving) return;
      if (event.code === 4001) {
        activeSession = null;
        document.getElementById("viewer").hidden = true;
        document.getElementById("join-card").hidden = false;
        document.querySelector("#join-form button").disabled = false;
        setText("join-error", "已在另一个窗口继续观看。");
        return;
      }
      if (event.code === 4401) {
        document.querySelector("#join-form button").disabled = false;
        clearSavedSession();
        document.getElementById("viewer").hidden = true;
        document.getElementById("join-card").hidden = false;
        setText("join-error", "上次登录已失效，请重新输入昵称和房间密码。", true);
        return;
      }
      if (activeSession) {
        const notice = document.getElementById("viewer").hidden ? "join-error" : "guest-notice";
        setText(notice, "连接暂时中断，正在自动恢复…", true);
        reconnectTimer = setTimeout(() => connectSession(activeSession, true), reconnectDelay);
        reconnectDelay = Math.min(reconnectDelay * 2, 15000);
      } else {
        setText("join-error", event.reason || "连接失败，请重试。", true);
      }
    };
  }

  document.getElementById("join-form").onsubmit = async (event) => {
    event.preventDefault();
    intentionalLeaving = false;
    setText("join-error", "");
    const submit = document.querySelector("#join-form button");
    submit.disabled = true;
    try {
      const response = await guestFetch("/api/join", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          nickname: document.getElementById("nickname").value,
          password: document.getElementById("password").value,
        }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.message || "无法加入房间。");
      document.getElementById("password").value = "";
      saveSession(result);
      connectSession(result);
    } catch (error) {
      setText("join-error", error.message, true);
      submit.disabled = false;
    }
  };

  const savedSession = loadSavedSession();
  if (savedSession) {
    document.querySelector("#join-form button").disabled = true;
    activeSession = savedSession;
    document.getElementById("nickname").value = savedSession.nickname;
    setText("join-error", "正在恢复上次观看…");
    connectSession(savedSession, true);
  }

  document.getElementById("guest-mic").onclick = async () => {
    if (!localMediaAvailable) {
      setText("guest-notice", "远程 HTTP 页面不能使用麦克风；请改用可信 HTTPS 后再开麦。", true);
      return;
    }
    const button = document.getElementById("guest-mic");
    if (micStream) {
      if (micSender) pc.removeTrack(micSender);
      micStream.getTracks().forEach((track) => track.stop());
      micStream = null;
      micSender = null;
      button.textContent = "开启麦克风";
      setText("guest-notice", "麦克风已关闭。");
      return;
    }
    const peer = pc;
    if (!peer || peer.signalingState === "closed") return;
    let stream;
    button.disabled = true;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true }, video: false });
      if (pc !== peer || peer.signalingState === "closed" || (transport && document.hidden)) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      micSender = peer.addTrack(stream.getAudioTracks()[0], stream);
      micStream = stream;
      button.textContent = "静音麦克风";
      setText("guest-notice", "麦克风已开启。建议佩戴耳机。");
    } catch {
      stream?.getTracks().forEach((track) => track.stop());
      setText("guest-notice", permissionHelp("麦克风"), true);
    } finally {
      button.disabled = false;
    }
  };
  const guestCameraButton = document.getElementById("guest-camera");
  if (transport) {
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        if (micStream) microphoneButton.click();
        if (cameraStream) guestCameraButton.click();
      } else {
        renderHostVideoTracks();
      }
    });
  }
  if (!localMediaAvailable) {
    guestCameraButton.disabled = true;
    guestCameraButton.textContent = "HTTP 模式无法开摄像头";
  }
  guestCameraButton.onclick = async () => {
    if (!localMediaAvailable || !pc) return;
    if (cameraStream) {
      if (cameraSender) pc.removeTrack(cameraSender);
      cameraStream.getTracks().forEach((track) => track.stop());
      cameraStream = null;
      cameraSender = null;
      guestCameraButton.textContent = "开启摄像头";
      setText("guest-notice", "摄像头已关闭。");
      return;
    }
    const peer = pc;
    if (peer.signalingState === "closed") return;
    let stream;
    guestCameraButton.disabled = true;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 30, max: 30 } },
        audio: false,
      });
      if (pc !== peer || peer.signalingState === "closed" || (transport && document.hidden)) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      const track = stream.getVideoTracks()[0];
      cameraSender = peer.addTrack(track, stream);
      cameraStream = stream;
      track.onended = () => guestCameraButton.click();
      guestCameraButton.textContent = "关闭摄像头";
      setText("guest-notice", "摄像头已开启，仅主播可以看到。建议继续使用耳机。");
    } catch {
      stream?.getTracks().forEach((track) => track.stop());
      setText("guest-notice", permissionHelp("摄像头"), true);
    } finally {
      guestCameraButton.disabled = false;
    }
  };
  document.getElementById("play").onclick = () => {
    video.muted = false;
    if (remoteStream.getTracks().length) playVideo(video);
    if (!hostCamera.hidden) playVideo(hostCamera);
  };
  const fullscreenButton = document.getElementById("fullscreen");
  const videoStage = video.closest(".stage");
  fullscreenButton.onclick = async () => {
    try {
      if (document.fullscreenElement) await document.exitFullscreen();
      else if (videoStage.requestFullscreen) await videoStage.requestFullscreen();
      else if (video.webkitEnterFullscreen) video.webkitEnterFullscreen();
      else throw new Error("Fullscreen unavailable");
    } catch {
      setText("guest-notice", "无法进入全屏，请检查浏览器权限。", true);
    }
  };
  document.addEventListener("fullscreenchange", () => {
    fullscreenButton.textContent = document.fullscreenElement ? "退出全屏" : "全屏观看";
  });
  document.getElementById("volume").oninput = (event) => { video.volume = Number(event.target.value); };
  document.getElementById("leave").onclick = async () => {
    intentionalLeaving = true;
    clearTimeout(reconnectTimer);
    const token = activeSession?.token;
    clearSavedSession();
    if (token) {
      try {
        await guestFetch("/api/leave", {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify({ token }),
        });
      } catch {}
    }
    socket?.close(1000, "访客主动退出");
    stopGuestMedia();
    document.getElementById("viewer").hidden = true;
    document.getElementById("join-card").hidden = false;
    setText("join-error", "已退出房间，登录记录已清除。");
    try {
      const response = await guestFetch("/api/guest-shutdown", { method: "POST" });
      if (response.ok) setText("join-error", "已退出房间并清除登录记录，可以关闭此窗口。");
      else intentionalLeaving = false;
    } catch {
      intentionalLeaving = false;
    }
  };
}

(role === "host" ? startHost() : startGuest()).catch((error) => {
  console.error(error);
  setText(role === "host" ? "notice" : "join-error", `页面初始化失败：${error.message}`, true);
});
