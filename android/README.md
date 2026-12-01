# PrivateCast Android

安卓应用是观众端。使用 Windows 或 macOS 房主提供的完整邀请链接加入房间，支持 IPv6、虚拟局域网、全屏、麦克风、摄像头、弹幕和本场历史记录。开播和远程控制请使用相应的桌面端或浏览器。

最低 Android 13。打开电视式全屏时可用系统返回键退出全屏。观看时应用保持屏幕常亮，切到后台时关闭自己的麦克风和摄像头。返回后会尝试恢复播放，信令断开时沿用房间自动重连。

每个邀请地址有独立的本地登录状态。应用内页面来自安装包，HTTP 和 HTTPS 邀请链接只用于和房主交换数据。HTTPS 使用系统证书校验。麦克风和摄像头在观众主动开启时才请求系统授权。

## 构建 APK

安装 JDK 17、Gradle 8.11.1 和 Android SDK Platform 35。将 SDK 路径放入 `ANDROID_HOME`，或在本目录创建 `local.properties` 并设置 `sdk.dir`。

```powershell
cd android
gradle :app:assembleDebug
```

输出文件是 `app/build/outputs/apk/debug/app-debug.apk`。构建时会从项目根目录的 `static` 复制当前访客页面。
