"use strict";

(() => {
  const bridge = window.PrivateCastNative;
  if (!bridge || window.top !== window) return;
  let nextId = 0;
  const requests = new Map();
  const sockets = new Map();
  const send = (message) => bridge.postMessage(JSON.stringify(message));

  bridge.onmessage = ({ data }) => {
    const message = JSON.parse(data);
    const { id, kind } = message;
    if (kind === "response") {
      requests.get(id)?.(message);
      requests.delete(id);
      return;
    }
    const socket = sockets.get(id);
    if (!socket) return;
    if (kind === "open") {
      socket.readyState = WebSocket.OPEN;
      socket.onopen?.();
    } else if (kind === "message") {
      const incoming = JSON.parse(message.body);
      if (incoming.type.startsWith("control-")) return;
      if (incoming.type === "ready") delete incoming.control;
      socket.onmessage?.({ data: JSON.stringify(incoming) });
    } else if (kind === "close") {
      sockets.delete(id);
      socket.readyState = WebSocket.CLOSED;
      socket.onclose?.({ code: message.code, reason: message.body });
    }
  };

  window.privateCastTransport = {
    request(path, options = {}) {
      const id = ++nextId;
      return new Promise((resolve, reject) => {
        const timeout = setTimeout(() => {
          requests.delete(id);
          reject(new Error("房主连接超时，请检查网络后重试。"));
        }, 18000);
        requests.set(id, ({ code, body }) => {
          clearTimeout(timeout);
          resolve({ ok: code >= 200 && code < 300, json: async () => JSON.parse(body) });
        });
        send({ kind: "request", id, path, body: options.body || "" });
      });
    },
    connect() {
      const id = ++nextId;
      const socket = {
        readyState: WebSocket.CONNECTING,
        send(body) { send({ kind: "send", id, body }); },
        close() {
          if (socket.readyState >= WebSocket.CLOSING) return;
          socket.readyState = WebSocket.CLOSING;
          send({ kind: "close", id });
        },
      };
      sockets.set(id, socket);
      send({ kind: "connect", id });
      return socket;
    },
  };
})();
