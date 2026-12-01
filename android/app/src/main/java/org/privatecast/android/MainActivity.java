package org.privatecast.android;

import android.Manifest;
import android.app.Activity;
import android.app.AlertDialog;
import android.content.pm.PackageManager;
import android.os.Bundle;
import android.text.InputType;
import android.view.View;
import android.view.WindowManager;
import android.webkit.PermissionRequest;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import android.widget.Button;
import android.widget.EditText;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.TextView;

import androidx.webkit.JavaScriptReplyProxy;
import androidx.webkit.WebViewCompat;
import androidx.webkit.WebViewFeature;

import org.json.JSONException;
import org.json.JSONObject;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.TimeUnit;

import okhttp3.Call;
import okhttp3.Callback;
import okhttp3.HttpUrl;
import okhttp3.MediaType;
import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.RequestBody;
import okhttp3.Response;
import okhttp3.WebSocket;
import okhttp3.WebSocketListener;

public final class MainActivity extends Activity {
    private static final int MEDIA_PERMISSIONS = 1;
    private static final MediaType JSON = MediaType.get("application/json; charset=utf-8");
    private final OkHttpClient client = new OkHttpClient.Builder()
            .followRedirects(false).followSslRedirects(false)
            .callTimeout(15, TimeUnit.SECONDS).pingInterval(20, TimeUnit.SECONDS).build();
    private final FrameLayout.LayoutParams fill = new FrameLayout.LayoutParams(-1, -1);
    private FrameLayout root;
    private WebView webView;
    private RoomTransport transport;
    private PermissionRequest pendingPermission;
    private View fullscreen;
    private WebChromeClient.CustomViewCallback fullscreenCallback;

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        root = new FrameLayout(this);
        setContentView(root);
        showJoin();
    }

    private void showJoin() {
        closeRoom();
        LinearLayout form = new LinearLayout(this);
        form.setOrientation(LinearLayout.VERTICAL);
        int padding = Math.round(24 * getResources().getDisplayMetrics().density);
        form.setPadding(padding, padding, padding, padding);
        TextView title = new TextView(this);
        title.setText("PrivateCast");
        title.setTextSize(28);
        EditText link = new EditText(this);
        link.setSingleLine(true);
        link.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_URI);
        link.setHint("粘贴房主的邀请链接");
        link.setText(getPreferences(MODE_PRIVATE).getString("invite", ""));
        Button join = new Button(this);
        join.setText("打开直播间");
        form.addView(title);
        form.addView(link);
        form.addView(join);
        root.addView(form, fill);
        join.setOnClickListener(view -> {
            String value = link.getText().toString().trim();
            HttpUrl url = HttpUrl.parse(value);
            if (url == null || !value.matches("(?i)^https?://(?:\\[[^\\]]+\\]|[^/:?#@\\s]+):[0-9]+/?$")
                    || !url.encodedPath().equals("/")) {
                link.setError("请输入带端口的完整 HTTP 或 HTTPS 邀请链接。");
                return;
            }
            if (!WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) {
                link.setError("请更新手机的 Android System WebView 后再试。");
                return;
            }
            getPreferences(MODE_PRIVATE).edit().putString("invite", value).apply();
            ((android.view.inputmethod.InputMethodManager) getSystemService(INPUT_METHOD_SERVICE))
                    .hideSoftInputFromWindow(link.getWindowToken(), 0);
            openRoom(url);
        });
    }

    private void openRoom(HttpUrl invite) {
        root.removeAllViews();
        getWindow().addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
        String roomId = UUID.nameUUIDFromBytes(invite.toString().getBytes(StandardCharsets.UTF_8)).toString();
        String origin = "https://" + roomId + ".privatecast.invalid";
        WebView view = new WebView(this);
        webView = view;
        RoomTransport room = new RoomTransport(invite);
        transport = room;
        view.getSettings().setJavaScriptEnabled(true);
        view.getSettings().setDomStorageEnabled(true);
        view.getSettings().setAllowFileAccess(false);
        view.getSettings().setAllowContentAccess(false);
        view.getSettings().setMediaPlaybackRequiresUserGesture(false);
        view.setWebViewClient(new WebViewClient() {
            @Override public boolean shouldOverrideUrlLoading(WebView ignored, WebResourceRequest request) {
                return true;
            }
            @Override public WebResourceResponse shouldInterceptRequest(WebView ignored, WebResourceRequest request) {
                return localAsset(origin, request);
            }
            @Override public boolean onRenderProcessGone(WebView ignored, android.webkit.RenderProcessGoneDetail detail) {
                showJoin();
                return true;
            }
        });
        view.setWebChromeClient(new WebChromeClient() {
            @Override public void onPermissionRequest(PermissionRequest request) {
                if (webView != view || !origin.equals(request.getOrigin().toString().replaceFirst("/$", ""))
                        || pendingPermission != null || !view.isShown()) {
                    request.deny();
                    return;
                }
                ArrayList<String> missing = new ArrayList<>();
                for (String resource : request.getResources()) {
                    String permission = androidPermission(resource);
                    if (permission == null) {
                        request.deny();
                        return;
                    }
                    if (checkSelfPermission(permission) != PackageManager.PERMISSION_GRANTED) missing.add(permission);
                }
                if (missing.isEmpty()) request.grant(request.getResources());
                else {
                    pendingPermission = request;
                    requestPermissions(missing.toArray(new String[0]), MEDIA_PERMISSIONS);
                }
            }
            @Override public void onPermissionRequestCanceled(PermissionRequest request) {
                if (pendingPermission == request) pendingPermission = null;
            }
            @Override public void onShowCustomView(View custom, CustomViewCallback callback) {
                if (fullscreen != null) {
                    callback.onCustomViewHidden();
                    return;
                }
                fullscreen = custom;
                fullscreenCallback = callback;
                root.addView(custom, new FrameLayout.LayoutParams(-1, -1));
                root.setSystemUiVisibility(View.SYSTEM_UI_FLAG_FULLSCREEN
                        | View.SYSTEM_UI_FLAG_HIDE_NAVIGATION | View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY);
            }
            @Override public void onHideCustomView() { exitFullscreen(); }
        });
        WebViewCompat.addWebMessageListener(view, "PrivateCastNative", Set.of(origin),
                (source, message, sourceOrigin, mainFrame, reply) -> {
                    if (source == webView && mainFrame
                            && origin.equals(sourceOrigin.toString().replaceFirst("/$", ""))) {
                        room.receive(message.getData(), reply);
                    }
                });
        root.addView(view, fill);
        view.loadUrl(origin + "/");
    }

    private WebResourceResponse localAsset(String origin, WebResourceRequest request) {
        String url = request.getUrl().toString();
        if (!request.getMethod().equals("GET") || !url.startsWith(origin + "/")) return missing();
        String path = url.substring(origin.length());
        String asset;
        String mime;
        switch (path) {
            case "/": asset = "guest.html"; mime = "text/html"; break;
            case "/static/style.css": asset = "style.css"; mime = "text/css"; break;
            case "/static/rtc.js": asset = "rtc.js"; mime = "application/javascript"; break;
            case "/android-transport.js": asset = "android-transport.js"; mime = "application/javascript"; break;
            default: return missing();
        }
        try (InputStream input = getAssets().open(asset)) {
            byte[] bytes = input.readAllBytes();
            if (path.equals("/")) {
                String page = new String(bytes, StandardCharsets.UTF_8)
                        .replace("</head>", "<script src=\"/android-transport.js\"></script></head>");
                bytes = page.getBytes(StandardCharsets.UTF_8);
            }
            return new WebResourceResponse(mime, "UTF-8", 200, "OK", Map.of(
                    "Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; media-src 'self' blob:; frame-ancestors 'none'; form-action 'none'",
                    "X-Content-Type-Options", "nosniff"), new ByteArrayInputStream(bytes));
        } catch (IOException error) {
            return missing();
        }
    }

    private static WebResourceResponse missing() {
        return new WebResourceResponse("text/plain", "UTF-8", 404, "Not Found",
                Map.of(), new ByteArrayInputStream(new byte[0]));
    }

    private static String androidPermission(String resource) {
        if (PermissionRequest.RESOURCE_AUDIO_CAPTURE.equals(resource)) return Manifest.permission.RECORD_AUDIO;
        if (PermissionRequest.RESOURCE_VIDEO_CAPTURE.equals(resource)) return Manifest.permission.CAMERA;
        return null;
    }

    @Override public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] results) {
        super.onRequestPermissionsResult(requestCode, permissions, results);
        if (requestCode != MEDIA_PERMISSIONS || pendingPermission == null) return;
        PermissionRequest request = pendingPermission;
        pendingPermission = null;
        for (String resource : request.getResources()) {
            if (checkSelfPermission(androidPermission(resource)) != PackageManager.PERMISSION_GRANTED) {
                request.deny();
                return;
            }
        }
        request.grant(request.getResources());
    }

    @Override protected void onPause() {
        if (webView != null) webView.onPause();
        super.onPause();
    }

    @Override protected void onResume() {
        super.onResume();
        if (webView != null) webView.onResume();
    }

    @Override public void onBackPressed() {
        if (fullscreen != null) exitFullscreen();
        else if (webView == null) super.onBackPressed();
        else new AlertDialog.Builder(this).setMessage("返回邀请链接页面？")
                .setNegativeButton("继续观看", null)
                .setPositiveButton("返回", (dialog, which) -> showJoin()).show();
    }

    private void exitFullscreen() {
        if (fullscreen == null) return;
        root.removeView(fullscreen);
        fullscreen = null;
        root.setSystemUiVisibility(0);
        WebChromeClient.CustomViewCallback callback = fullscreenCallback;
        fullscreenCallback = null;
        callback.onCustomViewHidden();
    }

    private void closeRoom() {
        exitFullscreen();
        if (pendingPermission != null) {
            pendingPermission.deny();
            pendingPermission = null;
        }
        if (transport != null) transport.close();
        transport = null;
        root.removeAllViews();
        if (webView != null) webView.destroy();
        webView = null;
        getWindow().clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);
    }

    @Override protected void onDestroy() {
        closeRoom();
        super.onDestroy();
    }

    private final class RoomTransport {
        private final HttpUrl invite;
        private final Map<Integer, WebSocket> sockets = new ConcurrentHashMap<>();
        private final Set<Call> calls = ConcurrentHashMap.newKeySet();

        RoomTransport(HttpUrl invite) { this.invite = invite; }

        void receive(String raw, JavaScriptReplyProxy reply) {
            if (raw == null || raw.length() > 262144) return;
            try {
                JSONObject message = new JSONObject(raw);
                int id = message.getInt("id");
                String body = message.optString("body");
                switch (message.getString("kind")) {
                    case "request": request(id, message.getString("path"), body, reply); break;
                    case "connect": connect(id, reply); break;
                    case "send":
                        WebSocket outbound = sockets.get(id);
                        if (outbound != null && isViewerMessage(new JSONObject(body))) outbound.send(body);
                        break;
                    case "close":
                        WebSocket closing = sockets.get(id);
                        if (closing != null) closing.close(1000, null);
                        break;
                    default: break;
                }
            } catch (JSONException ignored) {
                // Ignore malformed messages from the page.
            }
        }

        private boolean isViewerMessage(JSONObject message) {
            return switch (message.optString("type")) {
                case "auth" -> "guest".equals(message.optString("role"));
                case "signal" -> "host".equals(message.optString("to"));
                case "danmaku" -> true;
                default -> false;
            };
        }

        private void request(int id, String path, String body, JavaScriptReplyProxy reply) {
            if (path.equals("/api/guest-shutdown")) {
                showJoin();
                return;
            }
            Request.Builder builder = new Request.Builder();
            if (path.equals("/api/config")) builder.get();
            else if (path.equals("/api/join") || path.equals("/api/leave")) {
                builder.post(RequestBody.create(body, JSON));
            } else return;
            Call call = client.newCall(builder.url(invite.newBuilder().encodedPath(path).build()).build());
            calls.add(call);
            call.enqueue(new Callback() {
                @Override public void onFailure(Call call, IOException error) {
                    calls.remove(call);
                    respond(reply, id, "response", 502, "{\"message\":\"无法连接房主，请检查邀请链接和网络。\"}");
                }
                @Override public void onResponse(Call call, Response response) {
                    try (response) {
                        String text = response.peekBody(65536).string();
                        respond(reply, id, "response", response.code(), text);
                    } catch (IOException error) {
                        onFailure(call, error);
                    } finally {
                        calls.remove(call);
                    }
                }
            });
        }

        private void connect(int id, JavaScriptReplyProxy reply) {
            Request request = new Request.Builder().url(invite.newBuilder().encodedPath("/ws").build()).build();
            WebSocket socket = client.newWebSocket(request, new WebSocketListener() {
                @Override public void onOpen(WebSocket ws, Response response) {
                    respond(reply, id, "open", 0, "");
                }
                @Override public void onMessage(WebSocket ws, String message) {
                    respond(reply, id, "message", 0, message);
                }
                @Override public void onClosing(WebSocket ws, int code, String reason) {
                    // 1005 represents a received close without a status code.
                    ws.close(code == 1005 ? 1000 : code, null);
                    finish(ws, code, reason);
                }
                @Override public void onClosed(WebSocket ws, int code, String reason) {
                    finish(ws, code, reason);
                }
                @Override public void onFailure(WebSocket ws, Throwable error, Response response) {
                    finish(ws, 1006, "房主连接中断");
                }
                private void finish(WebSocket ws, int code, String reason) {
                    runOnUiThread(() -> {
                        if (sockets.remove(id, ws)) respond(reply, id, "close", code, reason);
                    });
                }
            });
            sockets.put(id, socket);
        }

        private void respond(JavaScriptReplyProxy reply, int id, String kind, int code, String body) {
            runOnUiThread(() -> {
                if (transport != this) return;
                try {
                    reply.postMessage(new JSONObject().put("id", id).put("kind", kind)
                            .put("code", code).put("body", body).toString());
                } catch (JSONException ignored) {
                    // The message only contains JSON-compatible values.
                }
            });
        }

        void close() {
            for (Call call : calls) call.cancel();
            for (WebSocket socket : sockets.values()) socket.cancel();
            sockets.clear();
        }
    }
}
