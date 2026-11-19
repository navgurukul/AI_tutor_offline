#!/usr/bin/env bash
# Builds the macOS test installer, AITutor-Setup-<version>-<commit>-macos.pkg (Apple silicon) or
# -macos-intel.pkg, from a payload that backend/tools/payload/build_payload.py --target macos or
# --target macos-intel made. Needs a Mac (pkgbuild, productbuild, sips, iconutil).
#
#   packaging/macos/build_pkg.sh build/payload-macos build/installer/macos
#
# The pkg installs for the current user only, with no administrator's password, as the Windows
# installer does: "AI Tutor (test build).app" in ~/Applications with the whole payload inside it
# (Python, Ollama and the UI). Its postinstall, which runs as that user, puts the textbook library
# in ~/Library/Application Support/AITutor-Test and runs the launcher's --check. It carries no
# models: as on Windows, the first start downloads them into that folder's models/. Files an
# installer copies are not quarantined, which is why this is a .pkg and not a .dmg: the bundled
# python3 and ollama would otherwise each be stopped by Gatekeeper.
#
# The payload is moved into the app while the pkg is built, and moved back afterwards, so it is
# never on disk twice.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
payload="$(cd "${1:?usage: build_pkg.sh <payload> <out-dir>}" && pwd)"
mkdir -p "${2:?usage: build_pkg.sh <payload> <out-dir>}"
out="$(cd "$2" && pwd)"

[[ "$(uname -s)" == "Darwin" ]] || { echo "build_pkg.sh needs macOS." >&2; exit 1; }
[[ -x "$payload/python/bin/python3" && -x "$payload/ollama/ollama" ]] \
  || { echo "$payload is not a macOS payload; build it with --target macos or macos-intel." >&2; exit 1; }

build_value() { /usr/bin/python3 -c 'import json, sys; print(json.load(open(sys.argv[1]))[sys.argv[2]])' \
  "$payload/config/build.json" "$1"; }
version="$(build_value app_version)"
build_id="$(build_value commit)"
# --target macos is Apple silicon; --target macos-intel is an Intel Mac.
case "$(build_value target)" in
  macos) arch="arm64"; suffix="macos" ;;
  macos-intel) arch="x86_64"; suffix="macos-intel" ;;
  *) echo "$payload is not a macOS payload; build it with --target macos or macos-intel." >&2; exit 1 ;;
esac
display_name="AI Tutor (test build)"
macos_min="14.0"
identifier="org.navgurukul.aitutor.test"

work="$(mktemp -d "${TMPDIR:-/tmp}/aitutor-pkg.XXXXXX")"
app="$work/root/Applications/$display_name.app"
resources="$app/Contents/Resources"
mkdir -p "$app/Contents/MacOS" "$resources" "$work/scripts"

restore() {
  if [[ -d "$resources/app" ]]; then
    mv "$resources/app" "$payload"
    [[ -d "$work/library" ]] && mv "$work/library" "$payload/library"
  fi
  rm -rf "$work"
}
trap restore EXIT

fill() {  # template, destination
  sed -e "s|@DISPLAY_NAME@|$display_name|g" -e "s|@VERSION@|$version|g" \
      -e "s|@BUILD_ID@|$build_id|g" -e "s|@MACOS_MIN@|$macos_min|g" -e "s|@ARCH@|$arch|g" \
      "$1" > "$2"
}

echo "==> App bundle"
fill "$here/Info.plist" "$app/Contents/Info.plist"
install -m 755 "$here/AITutor.sh" "$app/Contents/MacOS/AITutor"

# The icon: the largest picture in the Windows .ico (a PNG), at the sizes macOS wants.
make_icon() {
  local iconset="$work/AITutor.iconset" size double
  mkdir -p "$iconset"
  /usr/bin/python3 - "$here/../installer/aitutor.ico" "$work/icon.png" <<'PY' || return 1
import struct, sys
data = open(sys.argv[1], "rb").read()
count = struct.unpack("<HHH", data[:6])[2]
entries = [struct.unpack("<BBBBHHII", data[6 + 16 * i:22 + 16 * i]) for i in range(count)]
*_, size, offset = max(entries, key=lambda entry: entry[0] or 256)  # width 0 means 256
image = data[offset:offset + size]
if not image.startswith(b"\x89PNG"):
    sys.exit("the largest icon in the .ico is not a PNG")
open(sys.argv[2], "wb").write(image)
PY
  for size in 16 32 128 256; do
    double=$((size * 2 > 256 ? 256 : size * 2))
    sips -z "$size" "$size" "$work/icon.png" --out "$iconset/icon_${size}x${size}.png" >/dev/null || return 1
    sips -z "$double" "$double" "$work/icon.png" --out "$iconset/icon_${size}x${size}@2x.png" >/dev/null || return 1
  done
  iconutil -c icns "$iconset" -o "$resources/AITutor.icns"
}
if make_icon; then
  echo "    icon made"
else
  echo "    warning: could not make the icon; the app gets the generic one" >&2
fi

# The payload becomes the app's Resources/app; the library goes to the installer's scripts, so
# postinstall can copy it to the shared data folder without it also sitting in the app.
mv "$payload" "$resources/app"
if [[ -d "$resources/app/library" ]]; then
  mv "$resources/app/library" "$work/library"
  cp "$work/library/user-library.db" "$work/scripts/user-library.db"
fi
rm -rf "$resources/app/redist"
xattr -cr "$app" 2>/dev/null || true
# Every file readable and every folder openable, whatever modes the build tools left.
chmod -R a+rX "$app"
unreadable="$(find "$app" ! -perm -a+r -print -quit)"
[[ -z "$unreadable" ]] || { echo "Students could not read $unreadable." >&2; exit 1; }
install -m 755 "$here/scripts/preinstall" "$here/scripts/postinstall" "$work/scripts/"

echo "==> Component package"
pkgbuild --analyze --root "$work/root" "$work/component.plist"
# Install exactly at ~/Applications, even if another copy of the bundle id exists elsewhere.
plutil -replace 0.BundleIsRelocatable -bool NO "$work/component.plist"
pkgbuild --root "$work/root" --component-plist "$work/component.plist" --scripts "$work/scripts" \
  --identifier "$identifier" --version "$version" --install-location / \
  "$work/AITutor-component.pkg"

echo "==> Installer"
fill "$here/distribution.xml" "$work/distribution.xml"
name="AITutor-Setup-$version-$build_id-$suffix.pkg"
productbuild --distribution "$work/distribution.xml" --package-path "$work" "$out/$name"
rm "$work/AITutor-component.pkg"
ls -lh "$out/$name"
