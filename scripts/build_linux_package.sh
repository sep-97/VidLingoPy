#!/usr/bin/env bash
set -euo pipefail

if [[ "$(uname -s)" != "Linux" ]]; then
    echo "This script must run on Linux." >&2
    exit 1
fi

project_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
python_path="${1:-python3}"
build_dir="$project_root/build-linux"
dist_dir="$project_root/dist-linux"
package_root="$build_dir/deb-root"
output_dir="$project_root/installer-output"
package_path="$output_dir/VidLingoStudio_1.0.0_amd64.deb"

rm -rf "$build_dir" "$dist_dir"
mkdir -p "$package_root/DEBIAN" \
    "$package_root/opt/vidlingo-studio" \
    "$package_root/usr/bin" \
    "$package_root/usr/share/applications" \
    "$package_root/usr/share/doc/vidlingo-studio" \
    "$output_dir"

"$python_path" -m PyInstaller "$project_root/main.spec" \
    --noconfirm \
    --clean \
    --workpath "$build_dir/pyinstaller" \
    --distpath "$dist_dir"

cp -a "$dist_dir/vidlingo-studio/." "$package_root/opt/vidlingo-studio/"
install -m 0644 "$project_root/packaging/linux/control" "$package_root/DEBIAN/control"
install -m 0644 "$project_root/packaging/linux/vidlingo-studio.desktop" \
    "$package_root/usr/share/applications/vidlingo-studio.desktop"
install -m 0644 "$project_root/README.md" \
    "$package_root/usr/share/doc/vidlingo-studio/README.md"
ln -s /opt/vidlingo-studio/vidlingo-studio "$package_root/usr/bin/vidlingo-studio"

dpkg-deb --build --root-owner-group "$package_root" "$package_path"
echo "Linux installer created: $package_path"
