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
    "${APPDIR}/usr/lib/aurora-tools" \
    "${APPDIR}/usr/share/applications" \
    "${APPDIR}/usr/share/icons/hicolor/256x256/apps" \
    "${APPDIR}/usr/share/icons/hicolor/scalable/apps" \
    "${APPDIR}/usr/share/mime/packages" \
    "${APPDIR}/usr/share/ssl"

cp -a "${DIST_DIR}/." "${APPDIR}/usr/bin/AuroraBorealis/"

# Prune host-provided system libraries that must never be bundled in a portable
# Linux AppImage (prevents Fontconfig, DBus, GTK3/GLib, Mesa/libstdc++, and
# bash/libreadline clashes across newer Linux distributions).
INTERNAL_DIR="${APPDIR}/usr/bin/AuroraBorealis/_internal"
if [ -d "${INTERNAL_DIR}" ]; then
    for pat in \
        'libstdc++.so*' \
        'libgcc_s.so*' \
        'libfontconfig.so*' \
        'libfreetype.so*' \
        'libharfbuzz.so*' \
        'libexpat.so*' \
        'libdbus-1.so*' \
        'libreadline.so*' \
        'libtinfo.so*' \
        'libglib-2.0.so*' \
        'libgobject-2.0.so*' \
        'libgio-2.0.so*' \
        'libgmodule-2.0.so*' \
        'libgthread-2.0.so*' \
        'libpcre2-8.so*' \
        'libpcre.so*' \
        'libgtk-3.so*' \
        'libgdk-3.so*' \
        'libgdk_pixbuf-2.0.so*' \
        'libcairo*.so*' \
        'libpango*.so*' \
        'libatk*.so*' \
        'libatspi.so*' \
        'libpixman-1.so*' \
        'libfribidi.so*' \
        'libthai.so*' \
        'libdatrie.so*' \
        'libgraphite2.so*' \
        'libepoxy.so*' \
        'libgbm.so*' \
        'libsystemd.so*' \
        'libgcrypt.so*' \
        'libgpg-error.so*' \
        'libcap.so*' \
        'libselinux.so*' \
        'libmount.so*' \
        'libblkid.so*' \
        'libuuid.so*' \
        'libz.so*' \
        'libX11.so*' \
        'libX11-xcb.so*' \
        'libxcb.so*' \
        'libXext.so*' \
        'libXfixes.so*' \
        'libXrender.so*' \
        'libXi.so*' \
        'libXrandr.so*' \
        'libXcursor.so*' \
        'libXdamage.so*' \
        'libXcomposite.so*' \
        'libXinerama.so*' \
        'libXau.so*' \
        'libXdmcp.so*'; do
        find "${INTERNAL_DIR}" -maxdepth 1 -name "${pat}" -delete
    done
fi

_is_elf_binary() {
    local target="$1"
    [ -f "${target}" ] || return 1
    if command -v file >/dev/null 2>&1; then
        file -bL "${target}" 2>/dev/null | grep -q "ELF"
        return $?
    fi
    [ "$(head -c 4 "${target}" 2>/dev/null | od -An -tx1 | tr -d ' \n')" = "7f454c46" ]
}

_resolve_real_elf() {
    local bin_path="$1"
    local real_bin
    real_bin="$(readlink -f "${bin_path}" 2>/dev/null || printf '%s' "${bin_path}")"
    if _is_elf_binary "${real_bin}"; then
        printf '%s' "${real_bin}"
        return 0
    fi
    # Follow shell wrappers such as Ubuntu's /usr/bin/7z -> /usr/lib/p7zip/7z
    local exec_target
    exec_target="$(sed -nE 's/^[[:space:]]*exec[[:space:]]+"?(\/[^"[:space:]]+)"?.*/\1/p' "${real_bin}" 2>/dev/null | head -n 1 || true)"
    if [ -n "${exec_target}" ] && [ -x "${exec_target}" ]; then
        local resolved_target
        resolved_target="$(readlink -f "${exec_target}" 2>/dev/null || printf '%s' "${exec_target}")"
        if _is_elf_binary "${resolved_target}"; then
            printf '%s' "${resolved_target}"
            return 0
        fi
    fi
    return 1
}

_copy_tool_deps() {
    local elf_path="$1"
    if ! command -v ldd >/dev/null 2>&1; then
        return 0
    fi
    while IFS= read -r lib_path; do
        [ -f "${lib_path}" ] || continue
        local lib_base
        lib_base="$(basename "${lib_path}")"
        case "${lib_base}" in
            libc.so*|libm.so*|libpthread.so*|libdl.so*|librt.so*|ld-linux*|libresolv.so*|libstdc++.so*|libgcc_s.so*|linux-vdso*)
                continue
                ;;
        esac
        cp -nL "${lib_path}" "${APPDIR}/usr/lib/aurora-tools/" 2>/dev/null || true
    done < <(ldd "${elf_path}" 2>/dev/null | awk '/=> \// {print $3} /^\// {print $1}')
}

bundle_tool_binary() {
    local tool_name="$1"
    shift
    local bin_path=""
    local cand=""
    for cand in "$tool_name" "$@"; do
        if [ -x "${cand}" ]; then
            bin_path="${cand}"
            break
        elif command -v "${cand}" >/dev/null 2>&1; then
            bin_path="$(command -v "${cand}")"
            break
        fi
    done
    if [ -z "${bin_path}" ]; then
        return 0
    fi

    local real_bin
    if ! real_bin="$(_resolve_real_elf "${bin_path}")"; then
        echo "Warning: Could not resolve ELF binary for ${tool_name} (${bin_path}); skipping." >&2
        return 0
    fi

    local real_dir
    real_dir="$(dirname "${real_bin}")"
    local exec_rel=""

    if [ -f "${real_dir}/7z.so" ] || [ -d "${real_dir}/Codecs" ]; then
        local tool_subdir="${APPDIR}/usr/lib/aurora-tools/${tool_name}"
        mkdir -p "${tool_subdir}"
        cp -fL "${real_bin}" "${tool_subdir}/${tool_name}"
        chmod +x "${tool_subdir}/${tool_name}"
        _copy_tool_deps "${real_bin}"
        if [ -f "${real_dir}/7z.so" ]; then
            cp -fL "${real_dir}/7z.so" "${tool_subdir}/7z.so"
            _copy_tool_deps "${real_dir}/7z.so"
        fi
        if [ -d "${real_dir}/Codecs" ]; then
            mkdir -p "${tool_subdir}/Codecs"
            cp -aL "${real_dir}/Codecs/." "${tool_subdir}/Codecs/" 2>/dev/null || true
            for codec in "${tool_subdir}/Codecs"/*.so; do
                [ -f "${codec}" ] && _copy_tool_deps "${codec}"
            done
        fi
        exec_rel="usr/lib/aurora-tools/${tool_name}/${tool_name}"
    else
        cp -fL "${real_bin}" "${APPDIR}/usr/lib/aurora-tools/${tool_name}.bin"
        chmod +x "${APPDIR}/usr/lib/aurora-tools/${tool_name}.bin"
        _copy_tool_deps "${real_bin}"
        exec_rel="usr/lib/aurora-tools/${tool_name}.bin"
    fi

    cat > "${APPDIR}/usr/bin/${tool_name}" <<EOF
#!/bin/sh
HERE="\$(CDPATH= cd -- "\$(dirname -- "\$0")/../.." && pwd)"
if [ -n "\${LD_LIBRARY_PATH_ORIG:-}" ]; then
    export LD_LIBRARY_PATH="\${HERE}/usr/lib/aurora-tools:\${LD_LIBRARY_PATH_ORIG}"
else
    export LD_LIBRARY_PATH="\${HERE}/usr/lib/aurora-tools"
fi
exec "\${HERE}/${exec_rel}" "\$@"
EOF
    chmod +x "${APPDIR}/usr/bin/${tool_name}"
}

bundle_tool_binary qpdf
bundle_tool_binary 7z /usr/lib/p7zip/7z /usr/lib/7zip/7z 7zz 7za

for ca_src in \
    /etc/ssl/certs/ca-certificates.crt \
    /etc/pki/tls/certs/ca-bundle.crt \
    /etc/ssl/ca-bundle.pem; do
    if [ -f "${ca_src}" ]; then
        cp -fL "${ca_src}" "${APPDIR}/usr/share/ssl/cacert.pem"
        break
    fi
done

cat > "${APPDIR}/AppRun" <<'EOF'
#!/usr/bin/env bash
set -e
HERE="$(dirname "$(readlink -f "${0}")")"

export APPDIR="${HERE}"
export AURORA_BOREALIS_APPIMAGE_MODE=1

# Preserve original user XDG paths so external apps (browser/file manager) and
# OS user-dir detection can still read the user's real desktop settings.
if [ -z "${AURORA_ORIG_XDG_SAVED:-}" ]; then
    export AURORA_ORIG_XDG_SAVED=1
    export AURORA_ORIG_XDG_DATA_HOME="${XDG_DATA_HOME:-}"
    export AURORA_ORIG_XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-}"
    export AURORA_ORIG_XDG_CACHE_HOME="${XDG_CACHE_HOME:-}"
fi

# Append bundled tools (qpdf, 7z) as self-contained fallbacks without shadowing newer host versions
export PATH="${PATH:+${PATH}:}${HERE}/usr/bin"

# Provide a valid CA bundle inside the AppImage for HTTPS content/update requests
if [ -z "${SSL_CERT_FILE:-}" ] || [ ! -f "${SSL_CERT_FILE}" ]; then
    for ca_cand in \
        "${HERE}/usr/bin/AuroraBorealis/_internal/certifi/cacert.pem" \
        "${HERE}/usr/share/ssl/cacert.pem" \
        /etc/ssl/certs/ca-certificates.crt \
        /etc/pki/tls/certs/ca-bundle.crt; do
        if [ -f "${ca_cand}" ]; then
            export SSL_CERT_FILE="${ca_cand}"
            break
        fi
    done
fi
if { [ -z "${REQUESTS_CA_BUNDLE:-}" ] || [ ! -f "${REQUESTS_CA_BUNDLE}" ]; } && [ -n "${SSL_CERT_FILE:-}" ]; then
    export REQUESTS_CA_BUNDLE="${SSL_CERT_FILE}"
fi

_aurora_can_write_dir() {
    local d="$1"
    mkdir -p "$d" 2>/dev/null || return 1
    local probe="${d}/.aurora_write_probe.$$"
    ( : > "$probe" ) 2>/dev/null || return 1
    rm -f "$probe" 2>/dev/null || true
    return 0
}

SANDBOX_ROOT=""
if [ -n "${AURORA_BOREALIS_SANDBOX_DIR:-}" ]; then
    SANDBOX_ROOT="${AURORA_BOREALIS_SANDBOX_DIR}"
elif [ -n "${APPIMAGE:-}" ] && [ -d "${APPIMAGE}.home" ] && _aurora_can_write_dir "${APPIMAGE}.home"; then
    SANDBOX_ROOT="${APPIMAGE}.home"
else
    XDG_DATA_CAND="${XDG_DATA_HOME:-${HOME}/.local/share}/aurora-borealis/appimage-sandbox"
    if _aurora_can_write_dir "${XDG_DATA_CAND}"; then
        SANDBOX_ROOT="${XDG_DATA_CAND}"
    elif [ -n "${APPIMAGE:-}" ]; then
        APPIMG_DIR="$(dirname "${APPIMAGE}")"
        APPIMG_BASE="$(basename "${APPIMAGE}" .AppImage)"
        PORTABLE_CAND="${APPIMG_DIR}/.${APPIMG_BASE}-sandbox"
        if _aurora_can_write_dir "${PORTABLE_CAND}"; then
            SANDBOX_ROOT="${PORTABLE_CAND}"
        fi
    fi
fi

if [ -z "${SANDBOX_ROOT}" ]; then
    RUNTIME_BASE="${XDG_RUNTIME_DIR:-/tmp}"
    SANDBOX_ROOT="${RUNTIME_BASE}/aurora-borealis-sandbox-$(id -u)"
    _aurora_can_write_dir "${SANDBOX_ROOT}" || SANDBOX_ROOT="/tmp/aurora-borealis-sandbox-$(id -u)"
fi

mkdir -p \
    "${SANDBOX_ROOT}/data/elements" \
    "${SANDBOX_ROOT}/data/custom" \
    "${SANDBOX_ROOT}/data/templates" \
    "${SANDBOX_ROOT}/config" \
    "${SANDBOX_ROOT}/cache" \
    "${SANDBOX_ROOT}/characters" \
    "${SANDBOX_ROOT}/tmp" \
    "${SANDBOX_ROOT}/updates" \
    "${SANDBOX_ROOT}/xdg/data" \
    "${SANDBOX_ROOT}/xdg/config" \
    "${SANDBOX_ROOT}/xdg/cache" 2>/dev/null || true

export AURORA_BOREALIS_SANDBOX_DIR="${SANDBOX_ROOT}"
export AURORA_BOREALIS_DATA_DIR="${AURORA_BOREALIS_DATA_DIR:-${SANDBOX_ROOT}/data}"
export AURORA_BOREALIS_CONFIG_PATH="${AURORA_BOREALIS_CONFIG_PATH:-${SANDBOX_ROOT}/config/config.json}"
export AURORA_BOREALIS_CACHE_DIR="${AURORA_BOREALIS_CACHE_DIR:-${SANDBOX_ROOT}/cache}"
export AURORA_BOREALIS_CHARACTERS_DIR="${AURORA_BOREALIS_CHARACTERS_DIR:-${SANDBOX_ROOT}/characters}"

# Isolate XDG directories into the sandbox so Qt/Aurora never fail on read-only local config/cache paths
export XDG_DATA_HOME="${SANDBOX_ROOT}/xdg/data"
export XDG_CONFIG_HOME="${SANDBOX_ROOT}/xdg/config"
export XDG_CACHE_HOME="${SANDBOX_ROOT}/xdg/cache"

if [ -z "${TMPDIR:-}" ] || ! _aurora_can_write_dir "${TMPDIR}"; then
    export TMPDIR="${SANDBOX_ROOT}/tmp"
fi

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
