#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"
cd "${ROOT_DIR}"

SKIP_PYINSTALLER=0
VERSION=""

for arg in "$@"; do
    case "${arg}" in
        --skip-pyinstaller)
            SKIP_PYINSTALLER=1
            ;;
        *)
            if [ -z "${VERSION}" ]; then
                VERSION="${arg}"
            fi
            ;;
    esac
done

if [ -z "${VERSION}" ]; then
    VERSION="$(python3 -c 'import re; from pathlib import Path; print(re.search(r"__version__\s*=\s*\"([^\"]+)\"", Path("aurora_borealis/__init__.py").read_text()).group(1))')"
fi
VERSION="${VERSION#v}"

if [ "${SKIP_PYINSTALLER}" -eq 0 ]; then
    echo "[1/4] Building PyInstaller bundle for Aurora Borealis v${VERSION}..."
    python3 -m PyInstaller --noconfirm --clean packaging/aurora_borealis.spec
fi

DIST_DIR="${ROOT_DIR}/dist/AuroraBorealis"
if [ ! -x "${DIST_DIR}/AuroraBorealis" ]; then
    echo "Error: PyInstaller binary not found at ${DIST_DIR}/AuroraBorealis" >&2
    exit 1
fi

echo "[2/4] Assembling AppDir..."
APPDIR="${ROOT_DIR}/build/AppDir"
rm -rf "${APPDIR}"
mkdir -p \
    "${APPDIR}/usr/bin/AuroraBorealis" \
    "${APPDIR}/usr/share/applications" \
    "${APPDIR}/usr/share/icons/hicolor/256x256/apps" \
    "${APPDIR}/usr/share/icons/hicolor/scalable/apps" \
    "${APPDIR}/usr/share/mime/packages"

cp -a "${DIST_DIR}/." "${APPDIR}/usr/bin/AuroraBorealis/"

cat > "${APPDIR}/AppRun" <<'EOF'
#!/usr/bin/env bash
HERE="$(dirname "$(readlink -f "${0}")")"
exec "${HERE}/usr/bin/AuroraBorealis/AuroraBorealis" "$@"
EOF
chmod +x "${APPDIR}/AppRun"

cat > "${APPDIR}/aurora-borealis.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=Aurora Borealis
GenericName=D&D 5e / 5.5e Character Builder
Comment=Native D&D 5e / 5.5e Character & Companion Builder
Exec=AuroraBorealis %f
Icon=aurora-borealis
Terminal=false
Categories=Game;RolePlaying;
MimeType=application/x-dnd5e;application/x-dnd55e;application/x-dndcomp;application/x-aurorapack;
StartupWMClass=aurora-borealis
EOF
cp "${APPDIR}/aurora-borealis.desktop" "${APPDIR}/usr/share/applications/aurora-borealis.desktop"

cat > "${APPDIR}/usr/share/mime/packages/aurora-borealis.xml" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">
  <mime-type type="application/x-dnd5e">
    <comment>Aurora Borealis D&amp;D 5e Character</comment>
    <glob pattern="*.dnd5e"/>
  </mime-type>
  <mime-type type="application/x-dnd55e">
    <comment>Aurora Borealis D&amp;D 5.5e Character</comment>
    <glob pattern="*.dnd55e"/>
  </mime-type>
  <mime-type type="application/x-dndcomp">
    <comment>Aurora Borealis Companion Sheet</comment>
    <glob pattern="*.dndcomp"/>
  </mime-type>
  <mime-type type="application/x-aurorapack">
    <comment>Aurora Borealis Character Bundle</comment>
    <glob pattern="*.aurorapack"/>
  </mime-type>
</mime-info>
EOF

cp "${ROOT_DIR}/aurora_borealis/assets/aurora-borealis.png" "${APPDIR}/aurora-borealis.png"
cp "${ROOT_DIR}/aurora_borealis/assets/aurora-borealis.png" "${APPDIR}/.DirIcon"
cp "${ROOT_DIR}/aurora_borealis/assets/aurora-borealis.png" "${APPDIR}/usr/share/icons/hicolor/256x256/apps/aurora-borealis.png"
cp "${ROOT_DIR}/aurora_borealis/assets/aurora-borealis.svg" "${APPDIR}/usr/share/icons/hicolor/scalable/apps/aurora-borealis.svg"

TOOLS_DIR="${ROOT_DIR}/build/tools"
mkdir -p "${TOOLS_DIR}" "${ROOT_DIR}/dist"
APPIMAGETOOL="${TOOLS_DIR}/appimagetool-x86_64.AppImage"
if [ ! -x "${APPIMAGETOOL}" ]; then
    echo "[3/4] Downloading appimagetool..."
    curl -fsSL -L -o "${APPIMAGETOOL}" \
        "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage"
    chmod +x "${APPIMAGETOOL}"
fi

OUT_APPIMAGE="${ROOT_DIR}/dist/Aurora-Borealis-${VERSION}-x86_64.AppImage"
rm -f "${OUT_APPIMAGE}"
echo "[4/4] Building AppImage ${OUT_APPIMAGE}..."
ARCH=x86_64 "${APPIMAGETOOL}" --appimage-extract-and-run "${APPDIR}" "${OUT_APPIMAGE}"
chmod +x "${OUT_APPIMAGE}"
echo "Successfully built: ${OUT_APPIMAGE}"
