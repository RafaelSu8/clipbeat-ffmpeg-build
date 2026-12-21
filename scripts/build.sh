#!/usr/bin/env bash
# ClipBeat trimmed FFmpeg build - runs inside MSYS2 MINGW64 on windows-latest.
# Driven entirely by VARIANT + pins.json + whitelist.json (via scripts/plan.py).
set -euo pipefail

VARIANT="${VARIANT:?VARIANT env var is required}"
cd "$(dirname "$0")/.."
REPO_ROOT="$PWD"

PYTHON_BIN="$(command -v python || command -v python3 || true)"
if [ -z "$PYTHON_BIN" ]; then
  echo "python not found in MSYS2 PATH (install the MSYS2 'python' package)" >&2
  exit 1
fi
eval "$("$PYTHON_BIN" scripts/plan.py --shell "$VARIANT")"

PKG_CONFIG_BIN="$(command -v pkg-config || command -v pkgconf || true)"
if [ -z "$PKG_CONFIG_BIN" ]; then
  echo "pkg-config/pkgconf not found" >&2
  exit 1
fi

JOBS="$(nproc)"
DIST="$REPO_ROOT/dist/$VARIANT"
WORK="$REPO_ROOT/work/$VARIANT"
SRC="$WORK/src"
PREFIX="$WORK/prefix"
PREFIX_WIN="$(cygpath -m "$PREFIX")"

rm -rf "$WORK" "$DIST"
mkdir -p "$SRC" "$PREFIX" "$DIST/pkgconfig" "$DIST/ffbuild" "$DIST/nvenc-params"

export PKG_CONFIG_LIBDIR="$PREFIX_WIN/lib/pkgconfig"
unset PKG_CONFIG_PATH || true

# MSYS2's mingw-w64 binutils does not ship every x86_64-w64-mingw32-* alias
# (observed: x86_64-w64-mingw32-strings missing, breaking x264's endian test).
# Add thin wrapper scripts for any missing prefixed tool.
TOOLBIN="$WORK/toolbin"
mkdir -p "$TOOLBIN"
for tool in gcc g++ cpp ar ranlib nm strip strings objdump ld windres dlltool gcc-ar gcc-ranlib gcc-nm; do
  if ! command -v "x86_64-w64-mingw32-$tool" >/dev/null 2>&1; then
    target="$(command -v "$tool" 2>/dev/null || true)"
    if [ -n "$target" ]; then
      printf '#!/usr/bin/env bash\nexec %q "$@"\n' "$target" > "$TOOLBIN/x86_64-w64-mingw32-$tool"
      chmod +x "$TOOLBIN/x86_64-w64-mingw32-$tool"
    fi
  fi
done
export PATH="$TOOLBIN:$PATH"

log() { printf '\n=== [%s] %s ===\n' "$VARIANT" "$*"; }

# Resolve a tool from PATH to an absolute Windows path ending in .exe (for CMake/Ninja).
winpath_exe() {
  local p
  p="$(command -v "$1")" || return 1
  p="$(cygpath -m "$p")"
  case "$p" in
    *.exe|*.cmd|*.bat) ;;
    *) p="$p.exe" ;;
  esac
  printf '%s' "$p"
}
fail_log() {
  echo "---- tail of $1 ----" >&2
  tail -n "${2:-80}" "$1" >&2 || true
  exit 1
}

fetch() {
  local url="$1" sha="$2" out="$3"
  log "fetch $(basename "$out") <- $url"
  curl -fsSL --retry 4 --retry-delay 3 --connect-timeout 30 -o "$out" "$url"
  echo "$sha  $out" | sha256sum -c -
}

extract() {
  local archive="$1" dest="$2"
  rm -rf "$dest"
  mkdir -p "$dest"
  tar -xzf "$archive" --strip-components=1 -C "$dest"
}

log "variant=$VARIANT role=$ROLE extra_version=$EXTRA_VERSION amf=$WITH_AMF qsv=$WITH_QSV nvenc=$NVENC_TAG($NVENC_COMMIT)"
log "PREFIX_WIN=$PREFIX_WIN JOBS=$JOBS"

# ---------------------------------------------------------------- downloads
fetch "$FFMPEG_URL" "$FFMPEG_SHA256" "$SRC/ffmpeg.tar.gz"
fetch "$NVENC_URL" "$NVENC_SHA256" "$SRC/nvcodec.tar.gz"
fetch "$X264_URL" "$X264_SHA256" "$SRC/x264.tar.gz"
fetch "$ZLIB_URL" "$ZLIB_SHA256" "$SRC/zlib.tar.gz"
fetch "$DAV1D_URL" "$DAV1D_SHA256" "$SRC/dav1d.tar.gz"
if [ "$WITH_QSV" = "1" ]; then
  fetch "$LIBVPL_URL" "$LIBVPL_SHA256" "$SRC/libvpl.tar.gz"
fi

extract "$SRC/ffmpeg.tar.gz" "$SRC/ffmpeg"
# The extracted source lives inside the build-harness git worktree; without this
# VERSION file ffbuild/version.sh would run `git describe` and pick up the
# harness commit instead of the pinned FFmpeg release version.
printf '%s\n' "${FFMPEG_TAG#n}" > "$SRC/ffmpeg/VERSION"
extract "$SRC/nvcodec.tar.gz" "$SRC/nvcodec"
extract "$SRC/x264.tar.gz" "$SRC/x264"
extract "$SRC/zlib.tar.gz" "$SRC/zlib"
extract "$SRC/dav1d.tar.gz" "$SRC/dav1d"
if [ "$WITH_QSV" = "1" ]; then
  extract "$SRC/libvpl.tar.gz" "$SRC/libvpl"
fi

# ---------------------------------------------------------------- nv-codec-headers
log "nv-codec-headers $NVENC_TAG ($NVENC_COMMIT)"
( cd "$SRC/nvcodec" && make PREFIX="$PREFIX_WIN" install ) >"$DIST/log-nvcodec.txt" 2>&1 || fail_log "$DIST/log-nvcodec.txt" 60

FFNV_PC="$PREFIX/lib/pkgconfig/ffnvcodec.pc"
test -f "$FFNV_PC" || { echo "missing $FFNV_PC" >&2; exit 1; }
FFNV_PC_VER="$(sed -n 's/^Version: //p' "$FFNV_PC" | tr -d '\r')"
if [ "$FFNV_PC_VER" != "$NVENC_PC_VERSION" ]; then
  echo "ffnvcodec.pc version mismatch: got '$FFNV_PC_VER' expected '$NVENC_PC_VERSION'" >&2
  exit 1
fi
NVENC_MAJOR="$(sed -n 's/^#define NVENCAPI_MAJOR_VERSION //p' "$PREFIX/include/ffnvcodec/nvEncodeAPI.h" | tr -d '\r')"
NVENC_MINOR="$(sed -n 's/^#define NVENCAPI_MINOR_VERSION //p' "$PREFIX/include/ffnvcodec/nvEncodeAPI.h" | tr -d '\r')"
if [ "${NVENC_MAJOR}.${NVENC_MINOR}" != "$NVENC_API" ]; then
  echo "NVENC API version mismatch: got '${NVENC_MAJOR}.${NVENC_MINOR}' expected '$NVENC_API'" >&2
  exit 1
fi
{
  echo "tag=$NVENC_TAG"
  echo "commit=$NVENC_COMMIT"
  echo "ffnvcodec_pc_version=$FFNV_PC_VER"
  echo "nvenc_api=${NVENC_MAJOR}.${NVENC_MINOR}"
  echo "driver_floor=$DRIVER_FLOOR"
} > "$DIST/nvenc-header-check.txt"
cp "$FFNV_PC" "$DIST/pkgconfig/ffnvcodec.pc"

# ---------------------------------------------------------------- zlib
log "zlib"
( cd "$SRC/zlib" && ./configure --prefix="$PREFIX_WIN" --static && make -j"$JOBS" && make install ) >"$DIST/log-zlib.txt" 2>&1 || fail_log "$DIST/log-zlib.txt" 80
cp "$PREFIX/lib/pkgconfig/zlib.pc" "$DIST/pkgconfig/zlib.pc" 2>/dev/null || true

# ---------------------------------------------------------------- x264
log "x264 $X264_COMMIT"
( cd "$SRC/x264" && \
  PKGCONFIG="$PKG_CONFIG_BIN" ./configure \
    --host=x86_64-w64-mingw32 \
    --cross-prefix=x86_64-w64-mingw32- \
    --disable-cli \
    --enable-static \
    --enable-pic \
    --disable-lavf \
    --disable-swscale \
    --disable-bashcompletion \
    --prefix="$PREFIX_WIN" && \
  make -j"$JOBS" && make install ) >"$DIST/log-x264.txt" 2>&1 || fail_log "$DIST/log-x264.txt" 100
test -f "$PREFIX/lib/pkgconfig/x264.pc" || { echo "missing x264.pc" >&2; ls -R "$PREFIX/lib" >&2 || true; exit 1; }
cp "$PREFIX/lib/pkgconfig/x264.pc" "$DIST/pkgconfig/x264.pc"

# ---------------------------------------------------------------- dav1d (AV1 software decoder)
log "dav1d $DAV1D_TAG ($DAV1D_COMMIT)"
MESON_BIN="$(command -v meson || true)"
if [ -z "$MESON_BIN" ]; then
  echo "meson not found in MSYS2 PATH (install mingw-w64-x86_64-meson)" >&2
  exit 1
fi
DAV1D_CC="$(winpath_exe gcc)"
DAV1D_AR="$(winpath_exe ar)"
DAV1D_STRIP="$(winpath_exe strip)"
DAV1D_WINDRES="$(winpath_exe windres 2>/dev/null || true)"
DAV1D_NASM="$(winpath_exe nasm)"
DAV1D_CROSS="$WORK/dav1d-cross.meson"
{
  echo "[binaries]"
  echo "c = '$DAV1D_CC'"
  echo "ar = '$DAV1D_AR'"
  echo "strip = '$DAV1D_STRIP'"
  if [ -n "$DAV1D_WINDRES" ]; then echo "windres = '$DAV1D_WINDRES'"; fi
  echo "nasm = '$DAV1D_NASM'"
  echo "[properties]"
  echo "c_link_args = ['-static-libgcc']"
  echo "[host_machine]"
  echo "system = 'windows'"
  echo "cpu_family = 'x86_64'"
  echo "cpu = 'x86_64'"
  echo "endian = 'little'"
} > "$DAV1D_CROSS"
DAV1D_CROSS_WIN="$(cygpath -m "$DAV1D_CROSS")"
( cd "$SRC/dav1d" && \
  "$MESON_BIN" setup build \
    --cross-file="$DAV1D_CROSS_WIN" \
    --prefix="$PREFIX_WIN" \
    --libdir=lib \
    --includedir=include \
    --bindir=bin \
    --default-library=static \
    --buildtype=release \
    -Denable_asm=true \
    -Denable_tools=false \
    -Denable_tests=false \
    -Denable_examples=false \
    -Denable_docs=false && \
  ninja -C build -j"$JOBS" && \
  ninja -C build install ) >"$DIST/log-dav1d.txt" 2>&1 || fail_log "$DIST/log-dav1d.txt" 120
DAV1D_PC="$PREFIX/lib/pkgconfig/dav1d.pc"
if [ ! -f "$DAV1D_PC" ]; then
  echo "missing $DAV1D_PC; prefix tree:" >&2
  find "$PREFIX" -maxdepth 4 >&2 || true
  exit 1
fi
test -f "$PREFIX/lib/libdav1d.a" || { echo "missing $PREFIX/lib/libdav1d.a" >&2; ls -l "$PREFIX/lib" >&2 || true; exit 1; }
DAV1D_PC_VER="$(sed -n 's/^Version: //p' "$DAV1D_PC" | tr -d '\r')"
if [ "$DAV1D_PC_VER" != "$DAV1D_TAG" ]; then
  echo "dav1d.pc version mismatch: got '$DAV1D_PC_VER' expected '$DAV1D_TAG'" >&2
  exit 1
fi
{
  echo "tag=$DAV1D_TAG"
  echo "commit=$DAV1D_COMMIT"
  echo "dav1d_pc_version=$DAV1D_PC_VER"
  echo "libs=$($PKG_CONFIG_BIN --libs --static dav1d 2>&1 | tr -d '\r')"
} > "$DIST/dav1d-info.txt"
cp "$DAV1D_PC" "$DIST/pkgconfig/dav1d.pc"
ls -l "$PREFIX/lib"/libdav1d* > "$DIST/dav1d-libs.txt" 2>&1 || true

# ---------------------------------------------------------------- libvpl (QSV)
if [ "$WITH_QSV" = "1" ]; then
  log "libvpl $LIBVPL_VERSION ($LIBVPL_COMMIT)"
  mkdir -p "$SRC/libvpl/build"
  # Use the real (unprefixed) MSYS2 mingw-w64 binaries: CMake/Ninja invoke the
  # archiver through cmd.exe, which cannot run the bash wrapper scripts above.
  VPL_CC="$(winpath_exe gcc)"
  VPL_CXX="$(winpath_exe g++)"
  VPL_AR="$(winpath_exe ar)"
  VPL_RANLIB="$(winpath_exe ranlib)"
  VPL_RC="$(winpath_exe windres 2>/dev/null || true)"
  VPL_RC_WIN="$VPL_RC"
  VPL_CMAKE=(
    -GNinja
    -DCMAKE_BUILD_TYPE=Release
    "-DCMAKE_C_COMPILER=$VPL_CC"
    "-DCMAKE_CXX_COMPILER=$VPL_CXX"
    "-DCMAKE_AR=$VPL_AR"
    "-DCMAKE_RANLIB=$VPL_RANLIB"
    "-DCMAKE_INSTALL_PREFIX=$PREFIX_WIN"
    -DCMAKE_INSTALL_BINDIR=bin
    -DCMAKE_INSTALL_LIBDIR=lib
    -DCMAKE_INSTALL_INCLUDEDIR=include
    -DBUILD_SHARED_LIBS=OFF
    -DBUILD_TESTS=OFF
    -DBUILD_EXAMPLES=OFF
    -DBUILD_EXPERIMENTAL=ON
    -DINSTALL_DEV=ON
    -DINSTALL_LIB=ON
    -DINSTALL_EXAMPLES=OFF
  )
  if [ -n "$VPL_RC_WIN" ]; then VPL_CMAKE+=("-DCMAKE_RC_COMPILER=$VPL_RC_WIN"); fi
  ( cd "$SRC/libvpl/build" && cmake "${VPL_CMAKE[@]}" .. && ninja -j"$JOBS" && ninja install ) >"$DIST/log-libvpl.txt" 2>&1 || fail_log "$DIST/log-libvpl.txt" 120

  VPL_PC="$PREFIX/lib/pkgconfig/vpl.pc"
  if [ ! -f "$VPL_PC" ]; then
    echo "missing $VPL_PC; prefix tree:" >&2
    find "$PREFIX" -maxdepth 4 >&2 || true
    exit 1
  fi
  if ! grep -q -- '-lstdc++' "$VPL_PC"; then
    echo 'Libs.private: -lstdc++' >> "$VPL_PC"
  fi
  VPL_PC_VER="$(sed -n 's/^Version: //p' "$VPL_PC" | tr -d '\r')"
  {
    echo "commit=$LIBVPL_COMMIT"
    echo "version=$LIBVPL_VERSION"
    echo "vpl_pc_version=$VPL_PC_VER"
    echo "libs=$($PKG_CONFIG_BIN --libs --static vpl 2>&1 | tr -d '\r')"
  } > "$DIST/vpl-info.txt"
  cp "$VPL_PC" "$DIST/pkgconfig/vpl.pc"
  ls -l "$PREFIX/lib"/libvpl* > "$DIST/vpl-libs.txt" 2>&1 || true
fi

# ---------------------------------------------------------------- AMF headers
if [ "$WITH_AMF" = "1" ]; then
  log "AMF headers $AMF_VERSION ($AMF_COMMIT)"
  ( mkdir -p "$SRC/amf" && cd "$SRC/amf" && \
    git init -q && \
    git remote add origin "$AMF_REPO" && \
    git fetch -q --depth 1 --filter=blob:none origin "$AMF_COMMIT" && \
    git sparse-checkout init --no-cone && \
    git sparse-checkout set "/$AMF_SPARSE_PATH/" && \
    git checkout -q FETCH_HEAD && \
    test "$(git rev-parse HEAD)" = "$AMF_COMMIT" && \
    mkdir -p "$PREFIX/include/AMF" && \
    cp -R "$AMF_SPARSE_PATH/." "$PREFIX/include/AMF/" ) >"$DIST/log-amf.txt" 2>&1 || fail_log "$DIST/log-amf.txt" 80
  test -f "$PREFIX/include/AMF/core/Version.h" || { echo "AMF headers missing after checkout" >&2; exit 1; }
  grep -E '^#define AMF_VERSION_(MAJOR|MINOR|RELEASE|BUILD_NUM)' "$PREFIX/include/AMF/core/Version.h" | tr -d '\r' > "$DIST/amf-version.txt"
fi

# ---------------------------------------------------------------- FFmpeg configure
log "FFmpeg configure ($EXTRA_VERSION)"
cd "$SRC/ffmpeg"
CONF=(
  "--prefix=$PREFIX_WIN"
  "--arch=x86_64"
  "--target-os=mingw32"
  "--cross-prefix=x86_64-w64-mingw32-"
  "--cc=x86_64-w64-mingw32-gcc"
  "--cxx=x86_64-w64-mingw32-g++"
  "--ar=x86_64-w64-mingw32-ar"
  "--ranlib=x86_64-w64-mingw32-ranlib"
  "--nm=x86_64-w64-mingw32-nm"
  "--pkg-config=$PKG_CONFIG_BIN"
  "--pkg-config-flags=--static"
  "--extra-cflags=-I$PREFIX_WIN/include"
  "--extra-ldflags=-L$PREFIX_WIN/lib"
  "--extra-ldexeflags=-static -static-libgcc -static-libstdc++"
  "--extra-version=$EXTRA_VERSION"
  "--enable-gpl"
  "--enable-libx264"
  "--enable-libdav1d"
  "--disable-everything"
  "--disable-autodetect"
  "--disable-network"
  "--disable-debug"
  "--disable-doc"
  "--disable-ffplay"
  "--enable-swscale"
  "--enable-swresample"
  "--enable-zlib"
  "--enable-d3d11va"
  "--enable-ffnvcodec"
  "--enable-nvenc"
  "--enable-indev=$ENABLE_INDEVS"
  "--enable-filter=$ENABLE_FILTERS"
  "--enable-encoder=$ENABLE_ENCODERS"
  "--enable-decoder=$ENABLE_DECODERS"
  "--enable-demuxer=$ENABLE_DEMUXERS"
  "--enable-muxer=$ENABLE_MUXERS"
  "--enable-protocol=$ENABLE_PROTOCOLS"
  "--enable-parser=$ENABLE_PARSERS"
  "--enable-bsf=$ENABLE_BSFS"
)
if [ "$WITH_AMF" = "1" ]; then
  CONF+=("--enable-amf")
fi
if [ "$WITH_QSV" = "1" ]; then
  CONF+=("--enable-libvpl")
fi
printf '%s\n' "${CONF[@]}" > "$DIST/configure-args.txt"
printf './configure'; printf ' %q' "${CONF[@]}"; printf '\n' >> "$DIST/configure-args.txt"

if ! ./configure "${CONF[@]}" >"$DIST/configure.log" 2>&1; then
  echo "FFmpeg configure FAILED" >&2
  tail -n 80 "$DIST/configure.log" >&2 || true
  echo "---- ffbuild/config.log tail ----" >&2
  tail -n 150 ffbuild/config.log >&2 || true
  exit 1
fi
sed -n '/^License:/,$p' "$DIST/configure.log" || true

# ---------------------------------------------------------------- FFmpeg build
log "FFmpeg make -j$JOBS"
if ! make -j"$JOBS" >"$DIST/make.log" 2>&1; then
  echo "FFmpeg make FAILED" >&2
  grep -n -i -m 30 'error' "$DIST/make.log" >&2 || true
  tail -n 100 "$DIST/make.log" >&2 || true
  exit 1
fi
test -f ffmpeg.exe || { echo "ffmpeg.exe not produced" >&2; exit 1; }
test -f ffprobe.exe || { echo "ffprobe.exe not produced" >&2; exit 1; }

cp ffmpeg.exe ffprobe.exe "$DIST/"
x86_64-w64-mingw32-strip --strip-all "$DIST/ffmpeg.exe" "$DIST/ffprobe.exe"

# generated build metadata for selfcheck.py
cp config.h config_components.h "$DIST/ffbuild/"
for f in \
  libavfilter/filter_list.c \
  libavcodec/codec_list.c \
  libavcodec/parser_list.c \
  libavcodec/bsf_list.c \
  libavformat/demuxer_list.c \
  libavformat/muxer_list.c \
  libavdevice/indev_list.c \
  libavformat/protocol_list.c; do
  cp "$f" "$DIST/ffbuild/$(basename "$f")"
done
cp ffbuild/config.mak "$DIST/ffbuild/config.mak" 2>/dev/null || true

# ---------------------------------------------------------------- evidence
x86_64-w64-mingw32-objdump -p "$DIST/ffmpeg.exe" | tr -d '\r' > "$DIST/objdump-ffmpeg.txt"
x86_64-w64-mingw32-objdump -p "$DIST/ffprobe.exe" | tr -d '\r' > "$DIST/objdump-ffprobe.txt"
grep 'DLL Name' "$DIST/objdump-ffmpeg.txt" | sed 's/.*DLL Name: //' | sort -u > "$DIST/dlls-ffmpeg.txt"
grep 'DLL Name' "$DIST/objdump-ffprobe.txt" | sed 's/.*DLL Name: //' | sort -u > "$DIST/dlls-ffprobe.txt"
x86_64-w64-mingw32-objdump -h "$DIST/ffmpeg.exe" | tr -d '\r' > "$DIST/sections-ffmpeg.txt"
x86_64-w64-mingw32-objdump -h "$DIST/ffprobe.exe" | tr -d '\r' > "$DIST/sections-ffprobe.txt"

( cd "$DIST" && sha256sum ffmpeg.exe ffprobe.exe > checksums.txt && stat -c '%s %n' ffmpeg.exe ffprobe.exe > sizes.txt )

"$DIST/ffmpeg.exe" -hide_banner -version > "$DIST/version-ffmpeg.txt" 2>&1 || true
"$DIST/ffprobe.exe" -hide_banner -version > "$DIST/version-ffprobe.txt" 2>&1 || true
if ! grep -q "$EXTRA_VERSION" "$DIST/version-ffmpeg.txt"; then
  echo "ffmpeg -version does not contain expected extra version $EXTRA_VERSION" >&2
  cat "$DIST/version-ffmpeg.txt" >&2 || true
  exit 1
fi

{
  echo "variant=$VARIANT"
  echo "role=$ROLE"
  echo "extra_version=$EXTRA_VERSION"
  echo "with_amf=$WITH_AMF"
  echo "with_qsv=$WITH_QSV"
  echo "nvenc_tag=$NVENC_TAG"
  echo "nvenc_commit=$NVENC_COMMIT"
  echo "driver_floor=$DRIVER_FLOOR"
  echo "github_sha=${GITHUB_SHA:-local}"
  echo "github_run_id=${GITHUB_RUN_ID:-local}"
  echo "github_run_attempt=${GITHUB_RUN_ATTEMPT:-local}"
  echo "github_workflow=${GITHUB_WORKFLOW:-local}"
  echo "runner_image=${ImageOS:-unknown}-${ImageVersion:-unknown}"
  echo "gcc=$(x86_64-w64-mingw32-gcc --version | head -1 | tr -d '\r')"
  echo "ld=$(x86_64-w64-mingw32-ld --version | head -1 | tr -d '\r')"
  echo "strip=$(x86_64-w64-mingw32-strip --version | head -1 | tr -d '\r')"
  echo "nasm=$(nasm -v | tr -d '\r')"
  echo "meson=$("$MESON_BIN" --version | head -1 | tr -d '\r')"
  echo "dav1d=$DAV1D_TAG"
  echo "make=$(make --version | head -1 | tr -d '\r')"
  echo "cmake=$(cmake --version | head -1 | tr -d '\r')"
  echo "ninja=$(ninja --version | tr -d '\r')"
  echo "pkgconf=$("$PKG_CONFIG_BIN" --version | tr -d '\r')"
  echo "msys2_pacman=$(pacman --version 2>&1 | grep -m1 -E 'Pacman v' | tr -d '\r')"
} > "$DIST/tool-versions.txt"
pacman -Q > "$DIST/pacman-packages.txt" 2>/dev/null || true

log "DONE $VARIANT: $(cat "$DIST/sizes.txt" | tr '\n' ' ')"
cat "$DIST/checksums.txt"
