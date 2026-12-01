#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ "$(uname -s)" != Darwin ]; then
  echo "请在 macOS 上执行此脚本。"
  exit 1
fi
.venv/bin/python -m PyInstaller --noconfirm --onefile --name PrivateCast --add-data "static:static" app.py
payload=$(mktemp -d "${TMPDIR:-/tmp}/privatecast-pkg.XXXXXXXX")
trap 'rm -rf -- "$payload"' EXIT
/usr/bin/install -d "$payload/dist"
/usr/bin/install -m 755 dist/PrivateCast "$payload/dist/PrivateCast"
/usr/bin/install -m 755 start.command stop.command "$payload/"
arch=$(.venv/bin/python -c 'import platform; print(platform.machine())')
package="dist/PrivateCast-macOS-$arch.pkg"
/usr/bin/pkgbuild --root "$payload" \
  --identifier org.privatecast.app --version 1.0.0 \
  --install-location /Applications/PrivateCast "$package"
echo "安装包已生成：$package"
