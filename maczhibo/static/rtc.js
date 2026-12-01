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

  function captureVideoConstraints() {
    const frameRate = Number(frameRateSelect.value);
    if (resolutionSelect.value === "native") {
      return { frameRate: { ideal: frameRate, max: frameRate } };
    }
    const [width, height] = resolutionSelect.value.split("x").map(Number);
    return {
      width: { ideal: width, max: width },
      height: { ideal: height, max: height },
      frameRate: { ideal: frameRate, max: frameRate },
    };
  }

  async function applyVideoBitrate(sender) {
    if (sender.track?.kind !== "video") return;
    const parameters = sender.getParameters();
    if (!parameters.encodings?.length) parameters.encodings = [{}];
    const maxBitrate = Number(bitrateSelect.value) * 1000;
    for (const encoding of parameters.encodings) encoding.maxBitrate = maxBitrate;
    await sender.setParameters(parameters);
  }

  function configureVideoSenders(senders) {
    for (const sender of senders) {
      applyVideoBitrate(sender).catch((error) => console.warn("设置视频码率失败", error));
    }
  }

  bitrateSelect.onchange = async () => {
    const tasks = [];
    for (const senders of displaySenders.values()) {
      for (const sender of senders) tasks.push(applyVideoBitrate(sender));
    }
    const results = await Promise.allSettled(tasks);
    const failed = results.some((item) => item.status === "rejected");
    setText("notice", failed ? "部分连接未能应用新码率。" : `视频码率已调整为 ${bitrateSelect.selectedOptions[0].textContent}。`, failed);
  };

  const sendSignal = (to, data) => {
    if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: "signal", to, data }));
  };

  function sendHostState() {
    if (socket.readyState !== WebSocket.OPEN) return;
    socket.send(JSON.stringify({
      type: "host-state",
      sharing: Boolean(displayStream),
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
      configureVideoSenders(senders);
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

  function createPeer(id) {
    if (peers.has(id)) return peers.get(id);
    const pc = new RTCPeerConnection(rtcConfig);
    const handleSignal = attachPerfectNegotiation(pc, id, false, sendSignal);
    pc.ontrack = ({ track }) => {
      if (track.kind === "audio") receiveGuestAudio(id, track);
      else if (track.kind === "video") receiveGuestCamera(id, track);
    };
    pc.onconnectionstatechange = () => {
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
    document.querySelector(`[data-camera="${id}"]`)?.remove();
  }

  socket.onopen = () => socket.send(JSON.stringify({ type: "auth", role: "host", token: config.token }));
  socket.onmessage = async ({ data }) => {
    const message = JSON.parse(data);
    if (message.type === "ready" || message.type === "members") {
      renderMembers("members", message.members || []);
    } else if (message.type === "peer-ready") {
      if (peers.has(message.participantId)) removePeer(message.participantId);
      createPeer(message.participantId);
    } else if (message.type === "peer-left") {
      removePeer(message.participantId);
    } else if (message.type === "signal") {
      await createPeer(message.from).handleSignal(message.data);
    }
  };
  socket.onclose = () => {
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
    for (const [id, senders] of displaySenders) {
      const pc = peers.get(id)?.pc;
      if (pc) senders.forEach((sender) => pc.removeTrack(sender));
    }
    displaySenders.clear();
    oldStream.getTracks().forEach((track) => track.stop());
    document.getElementById("preview").srcObject = null;
    document.getElementById("host-empty").hidden = false;
    document.getElementById("share").textContent = "开始共享";
    resolutionSelect.disabled = false;
    frameRateSelect.disabled = false;
    setText("notice", "共享已停止，访客仍留在房间中。可随时重新共享。");
    sendHostState();
  }

  document.getElementById("share").onclick = async () => {
    if (displayStream) return stopShare();
    try {
      const stream = await navigator.mediaDevices.getDisplayMedia({
        video: captureVideoConstraints(),
        audio: true,
      });
      displayStream = stream;
      const preview = document.getElementById("preview");
      preview.srcObject = stream;
      document.getElementById("host-empty").hidden = true;
      document.getElementById("share").textContent = "停止共享";
      resolutionSelect.disabled = true;
      frameRateSelect.disabled = true;
      const tracks = stream.getTracks();
      for (const [id, peer] of peers) {
        const senders = tracks.map((track) => peer.pc.addTrack(track, stream));
        displaySenders.set(id, senders);
        configureVideoSenders(senders);
      }
      const videoTrack = stream.getVideoTracks()[0];
      if (videoTrack) videoTrack.onended = stopShare;
      if (stream.getAudioTracks().length === 0) {
        setText("notice", "画面已共享，但当前共享来源未提供声音；请尝试选择支持音频的标签页或整个屏幕。", true);
      } else {
        setText("notice", "画面与共享音轨已发送。建议佩戴耳机以避免回声。");
      }
      sendHostState();
    } catch (error) {
      if (error.name !== "NotAllowedError") setText("notice", `无法开始共享：${error.message}`, true);
      else setText("notice", screenShareHelp(), true);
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
  const config = await fetch("/api/config", { cache: "no-store" }).then((r) => r.json());
  document.getElementById("password-field").hidden = !config.passwordRequired;
  let socket = null;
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
    const currentSocket = new WebSocket(webSocketUrl());
    socket = currentSocket;
    currentSocket.onopen = () => currentSocket.send(JSON.stringify({ type: "auth", role: "guest", token: session.token }));
    currentSocket.onmessage = async ({ data }) => {
      const message = JSON.parse(data);
      if (message.type === "ready") {
        reconnectDelay = 1500;
        latestHostState = message;
        renderHostVideoTracks();
        document.getElementById("nickname").value = session.nickname;
        document.getElementById("join-card").hidden = true;
        document.getElementById("viewer").hidden = false;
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
      const response = await fetch("/api/join", {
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
    try {
      micStream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true }, video: false });
      micSender = pc.addTrack(micStream.getAudioTracks()[0], micStream);
      button.textContent = "静音麦克风";
      setText("guest-notice", "麦克风已开启。建议佩戴耳机。");
    } catch {
      setText("guest-notice", permissionHelp("麦克风"), true);
    }
  };
  const guestCameraButton = document.getElementById("guest-camera");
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
    try {
      cameraStream = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 1280 }, height: { ideal: 720 }, frameRate: { ideal: 30, max: 30 } },
        audio: false,
      });
      const track = cameraStream.getVideoTracks()[0];
      cameraSender = pc.addTrack(track, cameraStream);
      track.onended = () => guestCameraButton.click();
      guestCameraButton.textContent = "关闭摄像头";
      setText("guest-notice", "摄像头已开启，仅主播可以看到。建议继续使用耳机。");
    } catch {
      cameraStream = null;
      setText("guest-notice", permissionHelp("摄像头"), true);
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
        await fetch("/api/leave", {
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
      const response = await fetch("/api/guest-shutdown", { method: "POST" });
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
