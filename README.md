# clipbeat-ffmpeg-build

Trimmed, statically linked Windows x64 **FFmpeg 9.0.3** build for **影脉 ClipBeat** (screen recorder), built reproducibly by GitHub Actions from pinned upstream sources.

This repository is the public build harness and the GPL Corresponding Source landing point for the ClipBeat `ffmpeg.exe` / test-only `ffprobe.exe` binaries. It is a standalone minimal build pipeline; dependency commit pins were taken from the BtbN/FFmpeg-Builds reference commit recorded in [`pins.json`](pins.json) (no floating `latest` refs anywhere).

## What gets built

| variant | role | nv-codec-headers | NVENC API / driver floor | AMF | QSV |
| --- | --- | --- | --- | --- | --- |
| `main13` | **production** | `n13.0.19.1` | 13.0 / **570.0** | yes | yes |
| `exp12` | experiment (NVENC parameter diff only) | `n12.2.72.0` | 12.2 / **551.76** | yes | yes |
| `base13` | size baseline (no AMF/QSV) | `n13.0.19.1` | 13.0 / 570.0 | no | no |
| `amf13` | AMF-only incremental size | `n13.0.19.1` | 13.0 / 570.0 | yes | no |
| `qsv13` | QSV-only incremental size | `n13.0.19.1` | 13.0 / 570.0 | no | yes |

All variants share the same pinned sources (`pins.json`):

- **FFmpeg** `n9.0.3` (branch `release/9.0`), commit `76c070aa057b590b75343e848f8b98b03c496572`
- **x264** commit `0480cb05fa188d37ae87e8f4fd8f1aea3711f7ee`
- **nv-codec-headers** `n13.0.19.1` (main, NVENC API 13.0, Windows driver floor 570.0) and `n12.2.72.0` (experiment, NVENC API 12.2, driver floor 551.76)
- **libvpl** `2.17.0`, commit `412c5cffe3022d5ebb8a955c3b30afe7bd2e3929`
- **AMF headers** `1.5.3.0`, commit `57ee0cfb0e1a08d9041f77435653794c1b012be0` (sparse `amf/public/include`)
- **zlib** `1.4`, commit `99623ef7097352da7993ba614161fd6a311e046e`
- **dav1d** `1.5.5` (tag object `0218c8dd014e7aafe0e96c62a8fcb32eb67b5ac7`), commit `54706fc6bc0cdecab7e9593974a4039cc038fca7` (BSD-2-Clause)

License of the binaries: **GPL version 2 or later** (`--enable-gpl --enable-libx264`, `--enable-version3` is not used, `--enable-nonfree` is not used).

## Component whitelist

`whitelist.json` contains the brief whitelist plus every addition with its reason. Summary:

- **indev**: `lavfi`, `gdigrab`
- **filter**: `ddagrab`, `hwdownload`, `format`, `scale`, `fps`, `aresample`, `color`, `buffer`/`buffersrc`, `buffersink`, `abuffer`/`abuffersrc`, `abuffersink`, `null`, `anull`, `testsrc2`, `sine`, `pan`
  - additions (always): `setparams` — production hard dependency: `build_video_filter()` always appends `setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv` (`screen-recorder/src/screen_recorder/core/ffmpeg_builder.py:89-90,684`)
  - additions (always, v9.0.3-clipbeat.5): `palettegen`, `paletteuse`, `split`, `crop`, `gblur`, `boxblur`, `overlay`, `amix` — chapter/GIF/vertical-blur/audio-mix capabilities (see the v9.0.3-clipbeat.5 section below)
  - additions (AMF/QSV): `hwupload`, `hwmap`, `vpp_amf` (AMF), `vpp_qsv`, `scale_qsv`, `deinterlace_qsv` (QSV)
  - note: the brief's `buffersrc`/`abuffersrc` map to FFmpeg filter names `buffer`/`abuffer`
- **encoder**: `h264_nvenc`, `hevc_nvenc`, `av1_nvenc`, `h264_amf`, `hevc_amf`, `av1_amf`, `h264_qsv`, `hevc_qsv`, `av1_qsv`, `libx264`, `aac`, `png` (trim dialog preview frame extraction), `gif` (one-click GIF export, v9.0.3-clipbeat.5), plus `wrapped_avframe` (null-muxer default video codec; shares `wrapped_avframe.o` with the whitelisted decoder)
- **decoder**: `wrapped_avframe`, `pcm_s16le`, `rawvideo`, `bmp`, `aac`, `h264`, `hevc`, `av1`, `libdav1d` (v9.0.3-clipbeat.4 AV1 software decoding; the native `av1` decoder is kept for the hardware path)
- **demuxer**: `s16le`, `mpegts`, `concat`, `mov`, `ffmetadata` (MP4 chapter injection remux, v9.0.3-clipbeat.5) (note: FFmpeg's configure/component name for the raw PCM demuxer is `pcm_s16le`, symbol `ff_pcm_s16le_demuxer`, while its runtime format name is `s16le`; the build enables `pcm_s16le` and the whitelist diff keeps the runtime name `s16le`)
- **muxer**: `mpegts`, `segment`, `mp4`, `null`, `image2pipe` (pipe raw PNG preview frames for the trim dialog), `gif` (animated GIF output), `ffmetadata` (chapter/metadata text), both v9.0.3-clipbeat.5
- **protocol**: `file`, `pipe`
- **parser**: `h264`, `hevc`, `av1`, `aac`
- **bsf**: `aac_adtstoasc`, `extract_extradata`, `null`
- **hwaccel / libs**: `d3d11va`, `ffnvcodec`, `zlib`, `swscale`, `swresample` (+ `amf` / `libvpl` when enabled)

### Trim preview additions (v9.0.3-clipbeat.2, P0-1)

- `--enable-encoder=png` and `--enable-muxer=image2pipe` are enabled in `whitelist.json` (`additions` with `required_capability: true`) and flow into FFmpeg configure through `scripts/plan.py`; both are required runtime capabilities for ClipBeat trim dialog frame extraction (`-f image2pipe -c:v png pipe:1`). Missing either capability fails `scripts/selfcheck.py` and blocks `report.py`'s `overall_pass` gate.
- The `bmp` encoder is intentionally **not** added (minimal increment). `--enable-zlib` was already present, so the expected stripped-binary size increment is **< 0.1 MB** (final size to be measured by CI; see `size-report.txt`).

### AV1 software decoding addition (v9.0.3-clipbeat.4, Su decision A)

- `dav1d` 1.5.5 is pinned in `pins.json` (exact tag object, commit, archive URL, SHA256, size, BSD-2-Clause) and built statically with Meson (MinGW cross file, `--default-library=static`, asm enabled via nasm, tools/tests/examples/docs disabled) into the shared prefix for `pkg-config --static`.
- `whitelist.json` adds decoder `libdav1d` (`required_capability: true`); it flows into FFmpeg configure via `scripts/plan.py` as `--enable-decoder=libdav1d`, and `scripts/build.sh` enables the external library with `--enable-libdav1d`. The native `av1` decoder is kept for the hardware decode path (`d3d11va`/`cuda`).
- Purpose: ClipBeat play-and-trim preview frames and filmstrip thumbnails render real AV1 images on machines where hardware AV1 decoding is unavailable, instead of stopping at the Chinese hint state. Expected stripped-binary increment is about **1 MB**; exact sizes are measured by CI in `size-report.txt`.
- `scripts/selfcheck.py` hard-checks `decoder:libdav1d` in both the configure-generated and runtime decoder lists (`capability.decoder.libdav1d`), plus `--enable-libdav1d` in `-buildconf` and `CONFIG_LIBDAV1D=1` in `config.h`; missing any of these fails the build.

### Chapter / GIF / vertical-blur additions (v9.0.3-clipbeat.5)

- Single upgrade covers all upcoming ClipBeat export/chapter needs with **zero new external libraries**; the license composition is unchanged (GPL-2.0-or-later binaries, same bundled third-party components: libvpl MIT, zlib Zlib, nv-codec-headers MIT, AMF MIT, x264 GPL-2.0-or-later, dav1d BSD-2-Clause).
- `whitelist.json` additions (all `when: always`, `required_capability: true`):
  - demuxer + muxer `ffmetadata` — #4B chapter marks: remux recordings with an ffmetadata input and/or write chapter metadata text for standard MP4 chapters.
  - muxer + encoder `gif`, filters `palettegen`/`paletteuse`/`split` — #9 one-click GIF export: two-pass high-quality palette pipeline.
  - filters `crop`/`gblur`/`boxblur`/`overlay` — #10 vertical 9:16 blurred-background export (`crop` was previously only implicitly selected by the ffmpeg program and is now explicitly whitelisted; removed from `transitive_expected`).
  - filter `amix` — audio post-processing fallback (mixing multiple audio inputs).
- FFmpeg native configure dependencies: only `boxblur_filter_deps="gpl"` (already satisfied by `--enable-gpl`); the `gif` encoder builds `lzwenc.o` as part of its own object list and the `gif` muxer has no encoder select at configure level, so no extra configure components are pulled in. AMF/QSV/NVENC/libdav1d/png/image2pipe are all retained.
- `scripts/selfcheck.py` hard-checks every new component in both the configure-generated and runtime lists (`capability.<category>.<name>`, driven by `required_capability: true` in `whitelist.json`); missing any of them fails the build. Expected stripped-binary increment is < 0.6 MB total; exact size measured by CI in `size-report.txt`.

Components that FFmpeg's configure selects implicitly (`ffmpeg` program filters, `mov`/`adts`/`latm` muxers, `ac3` parser, `*_mp4toannexb`/`vp9_superframe` bsfs, `cuda`) are listed with their origin in `whitelist.json` → `transitive_expected`; anything else unexpected fails the self-check. Intentionally excluded items (`scale_d3d11`, `sr_amf`/`frc_amf`, `overlay_qsv`/stack filters, CUDA filters) are listed under `excluded_on_purpose`.

## Pipeline

`.github/workflows/build.yml`:

1. **plan** — `scripts/plan.py --matrix` turns `pins.json` + `whitelist.json` into the GitHub Actions matrix (single source of truth; no duplicated version strings).
2. **build** (matrix, `windows-latest`, MSYS2 MINGW64) — `scripts/build.sh <VARIANT>`:
   - downloads every source archive from its pinned URL and verifies its pinned SHA256 (AMF headers via pinned sparse git checkout);
   - builds nv-codec-headers, zlib, x264, dav1d (static, Meson MinGW cross, asm via nasm), libvpl (QSV variants, static, `-lstdc++` in `vpl.pc`), installs AMF headers;
   - configures FFmpeg with `--disable-everything --disable-autodetect --disable-network --enable-gpl --enable-libx264 --enable-libdav1d`, the whitelist enables, `--extra-ldexeflags="-static -static-libgcc -static-libstdc++"` and `--extra-version=<variant>`;
   - builds `ffmpeg.exe` + `ffprobe.exe`, strips them, records `objdump -p` imports / sections, toolchain versions and `pacman -Q`;
   - runs `scripts/selfcheck.py --variant <VARIANT>`.
3. **report** — `scripts/report.py` aggregates all variants, computes incremental sizes, produces the NVENC parameter diff (main13 vs exp12), packages release assets and publishes the GitHub Release.

### Self-check (`scripts/selfcheck.py`)

- `ffmpeg -version` contains `9.0.3-<extra_version>`; `-L` shows GPLv2-or-later text; `-buildconf` has the required flags and no `--enable-version3` / `--enable-nonfree`, and its `--enable-*=...` lists equal the whitelist.
- Runtime lists (`-encoders`, `-decoders`, `-filters`, `-demuxers`, `-muxers`, `-protocols`, `-bsfs`, `-hwaccels`) are cross-checked against the configure-generated lists (`filter_list.c`, `codec_list.c`, `parser_list.c`, `bsf_list.c`, `demuxer_list.c`, `muxer_list.c`, `indev_list.c`, `protocol_list.c`).
- Whitelist diff: every expected component present; extras must be in `transitive_expected`; unexpected extras fail. Required capabilities (`required_capability: true` in `whitelist.json`: encoder `png` + muxer `image2pipe` + demuxer `rawvideo` + filters `pad`/`setsar` + decoder `libdav1d` + demuxer/muxer `ffmetadata` + muxer/encoder `gif` + filters `palettegen`/`paletteuse`/`split`/`crop`/`gblur`/`boxblur`/`overlay`/`amix`) are checked in both the configure-generated and runtime lists and fail the self-check if absent.
- `config.h` / `config_components.h` feature assertions (`gpl`, `libx264`, `libdav1d`, `d3d11va`, `ffnvcodec`, `nvenc`, `zlib`, `swscale`, `swresample`, `w32threads`, plus `amf` / `libvpl`+`libmfx`+`qsv` per variant; `version3`/`nonfree` forbidden).
- `objdump -p` imports: only Windows system DLLs allowed, MinGW runtime DLL patterns (`libgcc*`, `libstdc++*`, `libwinpthread*`, `libssp*`, `msys-*`, …) rejected; no `.debug*` sections (stripped).
- Driver-floor assertion: header tag/commit/`ffnvcodec.pc` version/`NVENCAPI_MAJOR.MINOR` must match the pin; both binaries must contain the nvenc requirement format string and the exact floor string (`570.0` for 13.0, `551.76` for 12.2) and must not contain the other floor.
- `-h encoder=<name>` for every whitelisted encoder, `-h filter=<name>` for every whitelisted filter, and `-h encoder=h264_nvenc|hevc_nvenc|av1_nvenc` parameter dumps (`nvenc-params/*.txt`).
- lavfi smoke tests mirroring the ClipBeat integration-test command shapes: `testsrc2`+`sine`+`pan` graph → `scale`/`format`/`setparams`/`fps` → `libx264` + `aac` + `aresample` → `mpegts`; `segment` muxer; `concat` demuxer `-c copy` → `mp4`; `mpegts` `pipe:0` remux → `mp4`; `color` → `null` (default `wrapped_avframe` encoder); `s16le` pipe → `aac`; `testsrc2` → `png` encoder → `image2pipe` muxer → `pipe:1` (asserts PNG signature and non-empty stdout); `ffprobe -show_format -show_streams -of json` checks. (No GPU is required or used.)

## Release assets

Published on the GitHub Release (next release tag `v9.0.3-clipbeat.5`, which adds `ffmetadata` demuxer/muxer, `gif` muxer/encoder, `palettegen`/`paletteuse`/`split`/`crop`/`gblur`/`boxblur`/`overlay`/`amix` filters on top of `v9.0.3-clipbeat.4`'s `libdav1d` AV1 software decoder with zero new external libraries and unchanged license composition; the previously published `v9.0.3-clipbeat.1`–`v9.0.3-clipbeat.4` releases and their asset hashes remain unchanged):

- `clipbeat-ffmpeg-9.0.3-win64-nv13.0.zip` — **production package**: `ffmpeg.exe`, `LICENSE.txt` (GPLv2), `README.txt`, `BUILD-MANIFEST.json`. **No `ffprobe.exe`** (production package excludes it).
- `clipbeat-ffmpeg-9.0.3-win64-nv12.2-experimental.zip` — experimental NVENC 12.2 build (same config, floor 551.76).
- `clipbeat-ffprobe-9.0.3-win64-nv13.0.zip` and `clipbeat-ffprobe-9.0.3-win64-nv12.2-experimental.zip` — trimmed `ffprobe.exe` for integration tests only (not in the production package).
- `clipbeat-ffmpeg-9.0.3-win64-nv13.0-{baseline-noamfqsv,amf-only,qsv-only}.zip` — size-measurement variants.
- raw `ffmpeg-*.exe` / `ffprobe-*.exe` for the two main variants.
- `build-manifest.json`, `BUILD-MANIFEST.md`, `SOURCE-MANIFEST.json`, `checksums.sha256`, `size-report.txt`, `nvenc-param-diff.txt`, `selfcheck-report.md`, `selfcheck-evidence.zip`, `toolchain-versions.txt`, `toolchain-packages.txt`, `configure-args.txt`.
- `clipbeat-ffmpeg-sources-n9.0.3-r1.tar.gz` — **GPL Corresponding Source bundle**: exact upstream source archives + build harness + manifests.

## GPL compliance

Because the binaries link `libx264` under `--enable-gpl`, the distributed `ffmpeg.exe`/`ffprobe.exe` are GPL version 2 or later. The Corresponding Source is provided by:

1. this public repository at the release tag (build scripts, whitelist, `pins.json`, configure arguments), and
2. the `clipbeat-ffmpeg-sources-n9.0.3-r1.tar.gz` release asset containing the exact upstream source archives (FFmpeg `n9.0.3`, x264, nv-codec-headers `n13.0.19.1` + `n12.2.72.0`, libvpl, AMF headers, zlib, dav1d `1.5.5`), the build harness and `SOURCE-MANIFEST.json`.

The production zip bundles `LICENSE.txt` (FFmpeg `COPYING.GPLv2`) and a `README.txt` pointing to the source location.

## License

- Build scripts and configuration in this repository: MIT (see [`LICENSE`](LICENSE)).
- Built binaries: GPL-2.0-or-later, as described above.
- Upstream sources retain their own licenses (see `SOURCE-MANIFEST.json`).
