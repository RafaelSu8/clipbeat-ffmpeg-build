# SUBMISSION T3-A：影脉 ClipBeat 裁剪 FFmpeg CI 流水线（Su 2026-12-18 四项拍板全实现）

执行者：OpenCode DeepSeek V4.1 Flash max（Rain-2）。工作目录：`D:\AI-PROJECT-HUB\clipbeat-ffmpeg-build`（独立构建仓 + GitHub 公开仓 `RafaelSu8/clipbeat-ffmpeg-build`）。
边界遵守：未触碰 `D:\AI-PROJECT-HUB\screen-recorder` 任何文件，未 commit/push screen-recorder；仅改独立构建仓与 GitHub 公开仓/Release。

## 1. 结论与链接

| 项 | 结果 |
| --- | --- |
| 公开构建仓 | https://github.com/RafaelSu8/clipbeat-ffmpeg-build （public，main） |
| 最终 workflow run | **success**：https://github.com/RafaelSu8/clipbeat-ffmpeg-build/actions/runs/50201833494 （run id `50201833494`，commit `64179fb1518b9add6cf8b0f1935583774ff37821`，5 个 build 矩阵 job + report 全绿） |
| Release | https://github.com/RafaelSu8/clipbeat-ffmpeg-build/releases/tag/v9.0.3-clipbeat.1 （26 个资产，2026-12-18T01:41:30Z 发布，非 draft / 非 prerelease） |
| 生产包（只含 ffmpeg.exe） | `clipbeat-ffmpeg-9.0.3-win64-nv13.0.zip`（4,942,660 B） |
| 实验包（NVENC 12.2） | `clipbeat-ffmpeg-9.0.3-win64-nv12.2-experimental.zip`（4,940,748 B） |
| ffprobe（仅集成测试，不进生产包） | `clipbeat-ffprobe-9.0.3-win64-nv13.0.zip`、`clipbeat-ffprobe-9.0.3-win64-nv12.2-experimental.zip` + 原始 exe |
| GPL Corresponding Source 落点 | 仓库 tag `v9.0.3-clipbeat.1` + Release 资产 `clipbeat-ffmpeg-sources-n9.0.3-r1.tar.gz`（33,142,425 B：7 个上游源码归档 + 构建脚本/白名单/清单 + SOURCE-MANIFEST.json） |
| 完整自检证据 | `selfcheck-evidence.zip`、`selfcheck-report.md`、`size-report.txt`、`nvenc-param-diff.txt`、`nvenc-header-api-diff.txt`、`build-manifest.json`、`BUILD-MANIFEST.md`、`checksums.sha256` |
| 全部产物 SHA256 | Release `checksums.sha256`（已本地抽查：下载 4 个原始 exe + 2 个生产/ffprobe zip + 9 个报告文件，逐一与 checksums 比对一致；zip 内 ffmpeg.exe/ffprobe.exe SHA256 与原始 exe 一致） |

Workflow 结构：`plan`（`scripts/plan.py` 从 `pins.json`+`whitelist.json` 生成矩阵）→ `build`（windows-latest + MSYS2 MINGW64，5 个变体并行：`main13`/`exp12`/`base13`/`amf13`/`qsv13`，每变体 `scripts/build.sh` + `scripts/selfcheck.py`）→ `report`（`scripts/report.py` 聚合、打包、发 Release）。

## 2. 主线钉版（全部写进 `pins.json` 与 Release `build-manifest.json` / `BUILD-MANIFEST.md`，无浮动 latest）

| 组件 | 钉版 | commit | 归档 SHA256 | 许可 |
| --- | --- | --- | --- | --- |
| FFmpeg | tag **`n9.0.3`**（`release/9.0` 分支；构建前 `git ls-remote` + API 核验存在，annotated tag `a700dd0ffdf2a447559232e97e35043f379bb40a` → commit `76c070aa057b590b75343e848f8b98b03c496572`，2026-11-27） | `76c070aa057b590b75343e848f8b98b03c496572` | `65f6c555fca9cb5276e0d6775272b98678959786769d7cd1b151709d14aa685f` | GPL-2.0-or-later |
| x264 | commit | `0480cb05fa188d37ae87e8f4fd8f1aea3711f7ee` | `d0967a1348c85dfde363bb52610403be898171493100561efa0dd05d5fd1ae50` | GPL-2.0-or-later |
| nv-codec-headers 主线 | tag **`n13.0.19.1`**（SDK 13.0.19；`ffnvcodec.pc` Version `13.0.19.1.2`；NVENC API 13.0；Windows 驱动地板 **570.0**） | `88fee5c37318c991a8762d423530f91681e32e3a` | `a5f838f82e6208505102c2ce257673288846b18092f1f66368340b1338cd93f4` | MIT |
| nv-codec-headers 实验 | tag **`n12.2.72.0`**（SDK 12.2.72；`ffnvcodec.pc` Version `12.2.72.0`；NVENC API 12.2；Windows 驱动地板 **551.76**） | `c69278340ab1d5559c7d7bf0edf615dc33ddbba7` | `0d06ccc7410671e8ea075f29abb7c1f6c793574d8c768dc1bc96b142797b6628` | MIT |
| libvpl | **v2.17.0** | `412c5cffe3022d5ebb8a955c3b30afe7bd2e3929` | `deb2641c23f4350f8dbe965be6e424e59fa6696c7b5528ceb9d77a29244cccc4` | MIT |
| AMF 头文件 | **v1.5.3.0**（sparse `amf/public/include`，仅头文件 612 KB） | `57ee0cfb0e1a08d9041f77435653794c1b012be0` | 头文件快照 `AMF-headers-57ee0cfb.tar.gz`：已发布 Release `v9.0.3-clipbeat.1` 实际 SHA256 `b6ec567e31b8813c640bb5079b1780ef564e0a230e46782e61558daccde5b336`（该值为旧非确定性打包产出，含成员 mtime/uid 与 gzip 时间戳）；确定性打包后的新稳定 SHA256 见 `pins.json → sources.amf_headers.archive_sha256`（P2-3 修复，重发版以该值为准） | MIT |
| zlib | **v1.4** | `99623ef7097352da7993ba614161fd6a311e046e` | `f0d590dd90243a12f551ee13359bf6c634249c55b316fa2b7dbecabe7ae9a904` | Zlib |
| BtbN 参考 commit | `FFmpeg-Builds/FFmpeg-Builds`（BtbN/FFmpeg-Builds 已重定向） | `0b392d468c422feddf541738819e53fcc5a857c4`（2026-12-14） | —（仅作 x264/libvpl/AMF/zlib 钉版来源记录） | — |

- 配置：`--enable-gpl --enable-libx264`，**未开** `--enable-version3` / `--enable-nonfree`；`-L` 输出实测含 “either version 2 of the License” 且不含 version 3（自检断言）；configure 摘要 `License: GPL version 2 or later`。
- 静态链接 + `strip --strip-all`；`--extra-ldexeflags="-static -static-libgcc -static-libstdc++"`；`objdump -h` 无 `.debug*` 段。
- FFmpeg 版本串：`9.0.3-clipbeat.t3a.nv13.0`（主线）/ `9.0.3-clipbeat.t3a.nv12.2.exp`（实验）/ `9.0.3-clipbeat.t3a.base.nv13.0` / `...amf...` / `...qsv...`（体积对照），由 `--extra-version` 固定，不含日期。
- 工具链实测（写入 `toolchain-versions.txt` / `toolchain-packages.txt`，runner `win25-vs2026-20261213.340.1`）：gcc 16.2.0、binutils/ld 2.47.20260726、nasm 3.02、make 4.4.1、cmake 4.5.1、ninja 1.13.2、pkgconf 3.0.11、pacman 6.1.0。

## 3. 交付产物（Release `v9.0.3-clipbeat.1`，体积 + SHA256）

### 3.1 主线 13.0 与实验 12.2（原始 exe；zip 内 exe SHA256 相同）

| 变体 | 文件 | 字节 | MB | SHA256 |
| --- | --- | ---: | ---: | --- |
| main13（生产） | `ffmpeg-9.0.3-win64-nv13.0.exe` | 13,123,072 | 12.52 | `9b101c24a988cec0b3568fd870652a8f3de632b51dde1a3cdfd2429b411e13d8` |
| main13（生产） | `ffprobe-9.0.3-win64-nv13.0.exe` | 12,925,952 | 12.33 | `3f74f3963b3d7c0caa226b1b27d8986de15d4043744317926026feb74ff107ee` |
| exp12（实验） | `ffmpeg-9.0.3-win64-nv12.2-experimental.exe` | 13,116,928 | 12.51 | `2f3bc414da7cee097c2aeb2b90f2fab4eede8e3a32479f45f3e0c386ef3cf2ff` |
| exp12（实验） | `ffprobe-9.0.3-win64-nv12.2-experimental.exe` | 12,918,784 | 12.32 | `717b34f7bd2fa62be5e5e3e0b4aaf5f2c1f0afa3f5c21e5d4d05585d44c2d37b` |

- 生产 zip `clipbeat-ffmpeg-9.0.3-win64-nv13.0.zip` 内容仅：`ffmpeg.exe`、`LICENSE.txt`（FFmpeg `COPYING.GPLv2`）、`README.txt`（GPL 声明 + Corresponding Source 指引 + 本文件 SHA256）、`BUILD-MANIFEST.json`；**不含 ffprobe.exe**。
- `ffprobe.exe` 单独发布（`clipbeat-ffprobe-9.0.3-win64-nv13.0.zip` / `...nv12.2-experimental.zip` 及原始 exe），供集成测试；与生产同组件集，含 `mov/mpegts/s16le/concat` demuxer 与 `h264/hevc/av1/aac` parser。
- 体积对照变体（用于增量实测）：`base13` ffmpeg.exe 11,471,872 B（10.94 MB，SHA256 `5e222d7c65eed4e0d9322d650a02ef174d6e56726e0cb834a3ae217c4b04d9ad`）；`amf13` 11,598,336 B（11.06 MB，`e2b1a37a485a74411790c6b835c58ba7508ce6bf43a1e1e6f41e2e9a154a41b7`）；`qsv13` 13,002,752 B（12.40 MB，`d91848b8b4e349ab14de200138969d9e5dc04faa2508f9aec6faf3f23360e4e3`）。三者 ffprobe 及 zip 均见 `size-report.txt` / `checksums.sha256`。
- 主线 ffmpeg.exe 12.52 MB，低于验收口径 ≤18 MB。

### 3.2 自检结果（5 个变体全部 PASS，0 failures / 0 warnings；完整证据在 `selfcheck-evidence.zip`）

**`-buildconf` 断言（每变体）**：含 `--enable-gpl`、`--enable-libx264`、`--disable-everything`、`--disable-autodetect`、`--enable-ffnvcodec`、`--enable-nvenc`、`--enable-d3d11va`、`--enable-zlib`、`--enable-swscale`、`--enable-swresample`、`--enable-amf`（AMF 变体）、`--enable-libvpl`（QSV 变体）、`--enable-indev=lavfi,gdigrab`；`--enable-version3`/`--enable-nonfree` 不存在；`--enable-filter/encoder/decoder/demuxer/muxer/protocol/parser/bsf=` 列表与白名单组件名逐项相等。

**白名单 diff（main13；`whitelist-diff.txt`）**：0 missing / 0 unexpected extra。

| 类别 | 白名单 | 实际 | 缺失 | 额外（全部为 configure 传递选择，已在 `whitelist.json` 记录来源） |
| --- | ---: | ---: | --- | --- |
| indev | 2 | 2 | — | — |
| filter | 23 | 31 | — | `aformat atrim crop hflip rotate transpose trim vflip`（configure `ffmpeg_select`，ffmpeg 程序强制选中） |
| encoder | 12 | 12 | — | — |
| decoder | 8 | 8 | — | — |
| demuxer | 4 | 4 | — | — |
| muxer | 4 | 7 | — | `mov`（mp4_muxer_select）、`adts`/`latm`（mpegts_muxer_select） |
| protocol | 2 | 2 | — | — |
| parser | 4 | 5 | — | `ac3`（mpegts_muxer/mov_muxer select） |
| bsf | 3 | 7 | — | `h264_mp4toannexb` `hevc_mp4toannexb` `vvc_mp4toannexb`（mpegts_muxer_select）、`vp9_superframe`（mov_muxer_select） |
| hwaccel | d3d11va(+amf/qsv) | d3d11va+amf+qsv+cuda | — | `cuda`（configure `enabled ffnvcodec && enable cuda`） |

- 运行时 `-encoders/-decoders/-filters/-demuxers/-muxers/-protocols/-bsfs/-hwaccels` 与 configure 生成的 `codec_list.c/filter_list.c/demuxer_list.c/muxer_list.c/protocol_list.c/bsf_list.c/indev_list.c/parser_list.c` 逐类交叉校验一致（`-demuxers` 中的设备项 `gdigrab/lavfi` 已扣除）。
- `config.h`/`config_components.h` 断言：`gpl=libx264=d3d11va=ffnvcodec=nvenc=zlib=swscale=swresample=1`，`HAVE_THREADS=HAVE_W32THREADS=1`；`version3=0 nonfree=0`；AMF 变体 `amf=1` 且 `libvpl=libmfx=qsv=0`；QSV 变体 `libvpl=libmfx=qsv=qsvenc=qsvvpp=1` 且 `amf=0`；`base13` 四者均 0。

**objdump DLL（零 MinGW 运行时 DLL）**：
- main13/exp12/qsv13 的 ffmpeg.exe 与 ffprobe.exe 导入表仅：`ADVAPI32.dll, bcrypt.dll, GDI32.dll, KERNEL32.dll, msvcrt.dll, ole32.dll, SHELL32.dll, USER32.dll`（ADVAPI32/ole32 来自静态 libvpl 的注册表/COM 调用）。
- base13/amf13：`bcrypt.dll, GDI32.dll, KERNEL32.dll, msvcrt.dll, SHELL32.dll, USER32.dll`。
- 无 `libgcc*` / `libstdc++*` / `libwinpthread*` / `libssp*` / `msys-*` / `libvpl*` / `libx264*` 等任何非系统 DLL；无 `.debug*` 段。

**驱动地板断言（header + 二进制字符串双重）**：
- main13/exp12 之外的所有 nv13 变体：`nvenc-header-check.txt` = tag `n13.0.19.1`、commit `88fee5c…`、`ffnvcodec.pc` `13.0.19.1.2`、NVENC API `13.0`、地板 `570.0`；ffmpeg.exe 与 ffprobe.exe 均含格式串 `The minimum required Nvidia driver for nvenc is %s or newer` 与 `570.0\0`，且**不含** `551.76\0`。
- exp12：header = `n12.2.72.0` / `12.2.72.0` / API `12.2` / 地板 `551.76`；两个 exe 均含 `551.76\0` 且不含 `570.0\0`。
- 真实 GPU 冒烟（Rain-2，RTX 4070 Ti SUPER，驱动 621.47，下载 Release 原始 exe 执行 lavfi testsrc2 640x360@30 1s → null）：main13 `h264_nvenc` rc=0、`hevc_nvenc` rc=0、`av1_nvenc` rc=0；exp12 `h264_nvenc` rc=0。`h264_amf` 在本机报 `DLL amfrt64.dll failed to open`、`h264_qsv` 报 `Error creating a MFX session: -9`（NVIDIA 单卡机预期，证明 AMF/QSV 编码器与静态 libvpl 调度器已编入并可被调用）。

**冒烟测试（CI 无 GPU，纯 lavfi，每变体 10/10 PASS，`smoke.txt`）**：ClipBeat 同形管线（`testsrc2`+`sine`+`pan` 图 → `scale`/`format`/`setparams`/`fps` → `libx264`+`aac`+`aresample` → `mpegts`）→ ffprobe JSON（h264+aac+duration）→ `segment` muxer（≥2 段 + csv）→ `concat` demuxer `-c copy` → `mp4` → ffprobe → `mpegts` `pipe:0` `-c copy -avoid_negative_ts make_zero -movflags +faststart` → `mp4` → ffprobe → `color`→`null`（默认 `wrapped_avframe` 编码器）→ 模拟 `encoder_probe`（`color`+`-c:v libx264 -f null -`）→ `s16le pipe:0`+`aresample`+`aac`。

### 3.3 AMF/QSV 增量体积（同流水线实测，`size-report.txt`）

| 增量 | ffmpeg.exe | ffprobe.exe |
| --- | --- | --- |
| AMF only（amf13 − base13） | **+126,464 B（+0.121 MB，+1.10%）** | +126,464 B（+0.121 MB，+1.12%） |
| QSV only（qsv13 − base13） | **+1,530,880 B（+1.460 MB，+13.34%）** | +1,530,880 B（+1.460 MB，+13.58%） |
| AMF+QSV 合计（main13 − base13） | **+1,651,200 B（+1.575 MB，+14.39%）** | +1,652,736 B（+1.576 MB，+14.66%） |
| exp12 − main13（仅换 nv12.2 头） | −6,144 B（−0.05%） | −7,168 B（−0.06%） |

说明：amf13 与 qsv13 各自都含通用 hw 滤镜 `hwupload`/`hwmap`；合计增量中只计一次。QSV 增量主体为静态 libvpl（约 1.4 MB）+ QSV 编码器/滤镜；AMF 为纯头文件依赖（运行时动态加载 `amfrt64.dll`），增量很小。

### 3.4 12.2 加宽实验与 NVENC 参数面 diff（不阻塞主线）

`exp12` 与 `main13` 同流水线、同白名单、同配置，仅 nv-codec-headers 换 `n12.2.72.0`；规范化 `-buildconf` 与全部组件列表 diff 均为 `(identical)`（`nvenc-param-diff.txt`）。差异集中在 NVENC：

- `h264_nvenc`：选项面 main13 **47** vs exp12 **45**；13.0 新增 `-highbitdepth`（10bit for 8bit input）、`-tf_level`（temporal filtering）；profile 增 `high10`、`high422`；像素格式增 `nv16/p210le/p212le/p216le` 等。
- `hevc_nvenc`：选项数 49 vs 49；13.0 新增 profile `mv`（MV-HEVC）、split-encode 模式 `4`；像素格式增 `nv16/p210le/p212le/p216le`。
- `av1_nvenc`：选项面 **43** vs **42**；13.0 新增 `-tf_level`、`-tune uhq`、像素格式增 `nv16/p210le/p212le/p216le`。
- `nvEncodeAPI.h`：13.0.19.1 4667 行 vs 12.2.72.0 4529 行；13.0 新增 7 个 `NV_ENC_*` 标识符（`NV_ENC_BUFFER_FORMAT_NV16/P210`、`NV_ENC_CAPS_SUPPORT_YUV422_ENCODE/MVHEVC_ENCODE`、`NV_ENC_H264_PROFILE_HIGH_10_GUID/HIGH_422_GUID`、`NV_ENC_SPLIT_FOUR_FORCED_MODE`），无移除；完整 unified diff 见 `nvenc-header-api-diff.txt`。
- 结论：主线 13.0 在参数面为超集（新增 10bit/422/MV-HEVC/temporal filter/uhq 等），无参数回退；12.2 实验仅作对照，不进入生产包。

## 4. 白名单实现与相对 brief 的补充（全部有据、写入 `whitelist.json`）

brief 白名单全部启用；以下为 brief 未列但实测必需/预留的补充（`whitelist.json → additions` 附理由）：

1. **filter `setparams`**（所有变体）：生产硬依赖。`screen-recorder/src/screen_recorder/core/ffmpeg_builder.py:89-90,707` 的 `build_video_filter()` 恒追加 `setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv`；brief 滤镜清单遗漏它，不开则 Tier2/Tier3/libx264 所有非零拷贝录制报 `No such filter: setparams`。
2. **encoder `wrapped_avframe`**（所有变体）：`libavformat/nullenc.c:34` null muxer 默认视频编码器为 `AV_CODEC_ID_WRAPPED_AVFRAME`，使 `ffmpeg -f lavfi … -f null -` 不带 `-c:v` 可用；与白名单 decoder `wrapped_avframe` 共用 `wrapped_avframe.o`，零额外代码体积。
3. **filter `hwupload`、`hwmap`**（AMF/QSV 变体）：brief 点名 `hwupload`；`hwmap` 为 EVAL.md 第 67 行 QSV 零拷贝路径 `hwmap=derive_device=qsv,vpp_qsv=format=nv12` 所需（D3D11 ddagrab 帧映射到 QSV 设备，无 CPU 往返）。
4. **filter `vpp_qsv`、`scale_qsv`**（QSV 变体，brief 点名）+ **`deinterlace_qsv`**（与 vpp_qsv/scale_qsv 共用 `vf_vpp_qsv.o`，零额外对象体积，补齐 QSV VPP 滤镜族）。
5. **filter `vpp_amf`**（AMF 变体）：AMF VPP 滤镜（`vf_vpp_amf.o`），与 vpp_qsv 对称的 GPU 侧缩放/格式转换预留。
6. **别名映射**（非新增组件）：brief 的 `buffersrc`/`abuffersrc` 对应 FFmpeg 实际滤镜名 `buffer`/`abuffer`（`buffersink`/`abuffersink` 同名；四者均为 avfilter 内置）；brief demuxer `s16le` 在 configure/组件表中名为 `pcm_s16le`（符号 `ff_pcm_s16le_demuxer`，运行时格式名 `s16le`），构建传 `--enable-demuxer=pcm_s16le`，diff 仍按运行时名 `s16le`。
7. **明确不编入**（`excluded_on_purpose`）：`scale_d3d11`（不在 brief 白名单；EVAL.md 第 53 行实测在 4070TiS 上报 E_INVALIDARG）、`sr_amf`/`frc_amf`/`amf_capture`、`overlay_qsv`/`hstack_qsv`/`vstack_qsv`/`xstack_qsv`、CUDA 系滤镜（NVENC 零拷贝直接吃 ddagrab 的 D3D11 帧）。
8. 变体裁剪：`base13` 不含 AMF/QSV 组件与 hw 滤镜；`amf13` = base + AMF 编码器 + `hwupload/hwmap/vpp_amf`；`qsv13` = base + QSV 编码器 + `hwupload/hwmap/vpp_qsv/scale_qsv/deinterlace_qsv`；`main13`/`exp12` 为二者并集。

## 5. 关键实现决策与偏差说明

1. **新建仓而非 fork**（brief 允许“fork BtbN/FFmpeg-Builds 或新建仓放定制 variant/workflow”）：BtbN/FFmpeg-Builds 已重定向到 `FFmpeg-Builds/FFmpeg-Builds`，其上游 workflow 带定时/推送全量构建；为避免 fork 后误触发上游重型构建，采用独立公开仓 + 定制 workflow，并把上游参考 commit `0b392d46…` 钉在 `pins.json → upstream_reference`（x264/libvpl/AMF/zlib 钉版取自该 commit 的 `scripts.d/`）。
2. **Windows 原生 MSYS2 MINGW64 构建**而非 BtbN Docker 交叉编译：构建在 `windows-latest` + `msys2/setup-msys2@v2`（MINGW64）完成，单变体约 6–10 分钟，全部 5 变体并行；实测 ffmpeg.exe 12.52 MB、零 MinGW 运行时 DLL，满足验收口径。踩坑记录：MSYS2 binutils 缺 `x86_64-w64-mingw32-strings` 等前缀别名（已在 `build.sh` 生成 bash wrapper 补齐，供 x264/FFmpeg configure 使用）；CMake/Ninja 经 `cmd.exe` 调用工具，libvpl 构建改用真实非前缀工具绝对路径。
3. **x264 归档源**：`code.videolan.org` 的 archive 下载端点对 CI 返回反爬 HTML 页；改用其官方 GitHub 镜像 `mirror/x264` 同 commit SHA `0480cb05…` 归档，SHA256 已钉死；规范上游 URL 仍记录在 `pins.json`。
4. **AMF 头文件**：完整 AMF 归档约 275 MB；构建与报告用 `git fetch --depth 1 --filter=blob:none` + `sparse-checkout` 仅取 `amf/public/include`（612 KB，57 文件），校验 `rev-parse HEAD` 等于钉死 commit。
5. **FFmpeg 版本串**：源码解压在构建仓 worktree 内，若无干预 `ffbuild/version.sh` 的 `git describe` 会取到构建仓 commit；`build.sh` 在解压后写入 `VERSION=9.0.3`（与 tag 一致）使 `-version` 为 `9.0.3-clipbeat.t3a.*`。
6. **可复现性说明**：上游源码全部钉 commit/tag + 归档 SHA256；MSYS2 包为滚动仓库（无法像源码那样钉死版本），构建时完整记录 `pacman -Q`（`toolchain-packages.txt`）与工具版本/runner 镜像；PE 链接时间戳使 exe SHA256 逐次运行可能不同（体积一致），源码与配置完全一致。
7. **CI 无 GPU**：AMF/QSV/NVENC 的运行时初始化无法在 GitHub runner 验证；自检覆盖 `-h encoder=` 注册、header/pc 版本、二进制驱动地板串、`config.h` 特性、DLL 导入、静态 libvpl 链接；NVENC 已在 Rain-2 真机（4070Ti SUPER 621.47）用下载产物实测三编码器通过；AMF/QSV 真机初始化待有 AMD/Intel GPU 的机器（T3-B/后续）验证。

## 6. 迭代记录（如实）

| run id | 结果 | 失败原因 → 修复 |
| --- | --- | --- |
| 50194894333 | failure | x264 configure 缺 `x86_64-w64-mingw32-strings` → `build.sh` 生成缺失前缀工具 wrapper |
| 50195614270 | failure | libvpl CMake 把 `CMAKE_AR=x86_64-w64-mingw32-ar` 当相对路径 → 改绝对路径；同时发现 s16le demuxer 组件名应为 `pcm_s16le`、buildconf 引号、版本串取到 harness commit、`w32threads` 是 HAVE_ 宏 → 一并修复 |
| 50197314417 | failure | libvpl 链接时 CMAKE_AR 指向 bash wrapper（cmd.exe 不可执行）→ 改用真实非前缀工具绝对路径；`base13`/`amf13` 已 PASS |
| 50198469478 | failure（仅 report job） | 5 个 build 全 PASS；report 的 `find_variant_dirs` 把 `dist-<variant>` 目录名当变体名 → 改读 `selfcheck.json.variant` |
| **50201833494** | **success** | 5 build + report + Release 发布全绿（最终交付，commit `64179fb`） |

## 7. 已知限制 / 后续（不在本单范围）

- 未改 `screen-recorder`（T3-B 对接：`scripts/fetch_ffmpeg.ps1`、`scripts/build.ps1`、`screen_recorder.spec`、`THIRD_PARTY_NOTICES.md` 由后续单处理；生产包 URL/SHA256 以 Release `checksums.sha256` 为准）。
- AMF/QSV 真机编码未在本机/CI 验证（本机仅 NVIDIA GPU）；构建与注册已实测，静态 libvpl 调度器可加载（QSV 报 MFX session -9 = 无 Intel 设备/驱动）。
- 生产包不含 ffprobe.exe；集成测试请用 `clipbeat-ffprobe-9.0.3-win64-nv13.0.zip` 或原始 `ffprobe-9.0.3-win64-nv13.0.exe`（设置 `CLIPBEAT_FFMPEG_DIR` 指向同目录 ffmpeg.exe/ffprobe.exe）。
