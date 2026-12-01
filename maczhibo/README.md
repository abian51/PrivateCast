# PrivateCast macOS

将整个 `maczhibo` 文件夹复制到 Mac。使用 Python 3.11 或更高版本。访客可用 Safari 打开邀请链接观看，也可通过程序的选项 3 加入。选项 3 优先用已安装的 Chrome、Edge 或 Brave 打开独立窗口。

在终端进入此目录，首次运行时执行：

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
chmod +x start.command stop.command build.command
./start.command
```

之后可双击 `start.command`。启动菜单支持公网 IPv6、虚拟局域网和访客加入。若首次共享屏幕、开麦或开摄像头失败，在「系统设置 → 隐私与安全性」里为所用浏览器开启相应权限，再重新打开浏览器。Safari 访客可点「播放 / 开启声音」。

房主可在网页点「退出程序」，也可运行 `./stop.command` 请求退出。访客点「退出房间」即可停止本地访客程序。

## 生成 macOS 安装包

完成上面的环境安装后，在 Mac 上执行：

```sh
.venv/bin/python -m pip install -r build-requirements.txt
./build.command
```

脚本在 `dist` 生成 `PrivateCast-macOS-arm64.pkg`（Apple 芯片）或 `PrivateCast-macOS-x86_64.pkg`（Intel），架构取决于打包时使用的 Python。双击安装包，安装后在 Finder 的「应用程序 → PrivateCast」里双击 `start.command`。安装版已内置 Python 和运行库。

脚本生成的安装包未签名或公证，适合在自己的 Mac 上测试。面向其他用户分发时，可用 Apple Developer ID 签名并公证。
