# SUBMISSION-FFMPEG-PNG：内置 FFmpeg 增补 png 编码器 + image2pipe 封装器（v9.0.3-clipbeat.2）

执行：OpenCode（deepseek-v4.1-flash）。工作目录：`D:\AI-PROJECT-HUB\clipbeat-ffmpeg-build`（基线 `aae59f6`，`main`）。
依据：`D:\AI-PROJECT-HUB\muse-supervision\recorder-ffmpeg-png-brief.md`、`D:\AI-PROJECT-HUB\clipbeat-perf-verify\FINAL-REVIEW-TRIM.md`（第三节第 1 条 / 第四节 P0-1）。

## 硬边界遵守

- 仅修改本仓文件；未修改 `D:\AI-PROJECT-HUB\screen-recorder` 任何文件。
- 未 push、未打 tag、未创建/修改 Release、未触发 `workflow_dispatch` 或 CI；未提交 commit（工作区改动留给 Muse 一审后提交）。
- 未改 FFmpeg 源钉版（仍 `n9.0.3` / commit `76c070aa…`）与 nv-codec-headers 钉版（仍 `n13.0.19.1` 主 / `n12.2.72.0` 实验，驱动地板 570.0 / 551.76）；未新增第三方依赖（`zlib` 已编入，未重复加）；未加 `bmp` 编码器。
- 未改动任何已发布 `v9.0.3-clipbeat.1` 资产哈希/历史记录（`SUBMISSION-T3A.md`、`SUBMISSION-T3A-FIX.md` 原样保留）。

## 改动文件清单与理由

1. **`whitelist.json`**（configure 白名单唯一来源，无误复制口径）
   - `additions` 新增 `{"category": "encoder", "name": "png", "when": "always", "required_capability": true, ...}` 与 `{"category": "muxer", "name": "image2pipe", "when": "always", "required_capability": true, ...}`；理由写明裁剪窗 `extract_preview_frame` 以 `-f image2pipe -c:v png pipe:1` 抽帧（`FINAL-REVIEW-TRIM.md` P0-1），并标注预计增量 < 0.1 MB、待 CI 实测、不加 `bmp`。
   - `scripts/plan.py` 已有的 `effective_whitelist` / `effective_component_whitelist` 会将其注入 `ENABLE_ENCODERS` / `ENABLE_MUXERS`，`scripts/build.sh` 据此生成 `--enable-encoder=…png` 与 `--enable-muxer=…image2pipe`；未在 `build.sh` 或 workflow 中重复写死清单。
2. **`scripts/plan.py`**
   - 新增 `required_capabilities(wl, amf, qsv)`：从 `whitelist.json → additions[required_capability=true]` 派生必需能力清单（单一来源，不再二次维护名单）。
3. **`scripts/selfcheck.py`**
   - 新增必需能力检查：`plan.required_capabilities(...)` 中每项同时核对 configure 生成列表（`codec_list.c` / `muxer_list.c`）与运行时列表（`-encoders` / `-muxers`），任一缺失记失败项 `capability.<cat>.<name>` 并使 `overall_pass=false`；结果写入 `selfcheck.json → required_capabilities`。
   - 新增 PNG/image2pipe 冒烟 `smoke.png_image2pipe_preview_frame`：`testsrc2 → -frames:v 1 -c:v png -f image2pipe pipe:1`，直接捕获 stdout 原始字节，断言 rc=0、PNG 魔数 `\x89PNG\r\n\x1a\n`、输出非空；失败写入 `smoke.txt` 与 `failures`。
   - 既有 `for enc in sorted(eff["encoder"])` 的 `-h encoder=<name>` 检查因 `png` 进入 effective whitelist 自动覆盖 `-h encoder=png`。
4. **`scripts/report.py`**
   - `load_selfcheck()` 的 `overall_pass` 硬门之外再加强制门：读取 `whitelist.json` 必需能力，要求 `selfcheck.json → required_capabilities.<cat>.<name>` 同时 `configured=true` 且 `runtime=true`，否则 `SystemExit` 阻断聚合/打包。
   - `selfcheck-report.md` 每个变体输出 required capabilities 结果（缺任一显示 `MISSING`）。
   - `BUILD-MANIFEST.md` 新增 “Required runtime capabilities” 节（png / image2pipe 用途与体积预计 < 0.1 MB 待 CI）；分发包 `README.txt` 与 `RELEASE-NOTES.md` 同步能力与用途口径。
5. **`pins.json`**
   - `release.tag`：`v9.0.3-clipbeat.1` → **`v9.0.3-clipbeat.2`**（下一版发布标识）。
6. **`README.md`**
   - 能力清单补 `png`（encoder，裁剪窗预览抽帧）与 `image2pipe`（muxer，管道输出 PNG 预览帧）；新增 “Trim preview additions (v9.0.3-clipbeat.2, P0-1)” 小节说明用途、`bmp` 未加、预计增量 < 0.1 MB 待 CI 实测。
   - Self-check 小节补充必需能力双列表核对与 png/image2pipe 冒烟；Release assets 标题注明下一发布 tag 为 `v9.0.3-clipbeat.2`、`.1` 已发布资产哈希不变。
7. **`SUBMISSION-FFMPEG-PNG.md`**（本文件，新增）

## 版本标识逐处说明

- **`pins.json → release.tag`**：唯一随构建走的发布版本号来源，已改为 `v9.0.3-clipbeat.2`。`scripts/plan.py --matrix` 据此输出 `release_tag=v9.0.3-clipbeat.2`；workflow 的 `plan` job 输出给 `report` job；`report.py` 的 `tag`/`rel_url`/manifest/release notes 均取自该值或 `RELEASE_TAG` 环境变量。因此 CI 下次运行将面向 `.2`，不会误覆盖 `.1`（且 workflow 既有护栏在 Release 已存在且未显式 `allow_clobber=true` 时硬失败）。
- **`.github/workflows/build.yml`**：无硬编码发布 tag，仅通过 `needs.plan.outputs.release_tag` 注入；错误提示文案中本就有示例 `v9.0.3-clipbeat.2`，未改。tag 推送本身是发布触发条件，本地未打 tag / 未改触发逻辑。
- **`pins.json → variants.*.extra_version`**（`clipbeat.t3a.nv13.0` 等）：是写入 `ffmpeg -version` 的 FFmpeg 构建后缀，与发布 tag 的 `.N` 计数器相互独立、不含 `.1`，本次保留不动（`selfcheck.py` / `report.py` / `build.sh` 既有校验口径不变）。
- **`report.py` 资产文件名**（`clipbeat-ffmpeg-9.0.3-…`、raw exe、源码包 `clipbeat-ffmpeg-sources-n9.0.3-r1.tar.gz`）：不含 `.1` release 标识；源码包 `r1` 是源码归档集修订号，本次未变更上游源钉版，保留不动（其内容会自动包含新版 harness）。
- **历史文档**：`SUBMISSION-T3A.md` / `SUBMISSION-T3A-FIX.md` 中 `v9.0.3-clipbeat.1` 发布记录与资产 SHA256 原样保留，未触碰。
- **`release.name`**：仍为 `ClipBeat FFmpeg 9.0.3 trimmed build (T3-A)`（无 `.1`，未改）。

## 本地校验命令与结果（可跑项全跑）

1. Python 语法编译：
   `python -m py_compile scripts/plan.py scripts/selfcheck.py scripts/report.py` → `py_compile OK`
2. JSON / YAML 语法：
   - `json.load` 解析 `pins.json`、`whitelist.json` → `json OK`
   - PyYAML `yaml.safe_load('.github/workflows/build.yml')` → `yaml OK jobs= ['plan', 'build', 'report']`
3. `python scripts/plan.py --matrix` → `release_tag=v9.0.3-clipbeat.2`（5 变体矩阵正常输出）。
4. `python scripts/plan.py --shell main13` → `ENABLE_ENCODERS=…,libx264,aac,wrapped_avframe,png`；`ENABLE_MUXERS=mpegts,segment,mp4,null,image2pipe`；`EXTRA_VERSION=clipbeat.t3a.nv13.0`。
5. `python scripts/plan.py --json main13` → `enc png: True`、`mux image2pipe: True`、`enc bmp: False`；全量 encoders 含 `png`、muxers 含 `image2pipe`，无 `bmp`。
6. `plan.required_capabilities(wl)` → `{'encoder': ['png'], 'muxer': ['image2pipe']}`。
7. 解析器与报告门实测（临时目录构造 `selfcheck.json`，未写入仓库产物）：
   - 用真实 `ffmpeg -hide_banner -encoders/-muxers` 输出样本验证 `parse_codec_list` 识别 `png`、`parse_formats(..., "E")` 识别 `image2pipe` → 均 True。
   - `report.load_selfcheck` 五种场景：
     - `overall_pass=false` → `FAIL: selfcheck overall_pass is not True …`
     - `overall_pass=true` 但缺 `required_capabilities` → `FAIL: selfcheck required_capabilities missing …`
     - `encoder:png` 缺失 → `FAIL: required capability encoder:png missing …`
     - `muxer:image2pipe` runtime 缺失 → `FAIL: required capability muxer:image2pipe missing …`
     - 两项 configured/runtime 全 True → `PASS`
8. `git status --short`：仅上述 6 个已跟踪文件修改 + 本交卷新文件；无 `screen-recorder` 改动，无未跟踪临时文件（`work/` 已在 `.gitignore`）。

## CI 待验证项（本地无法真构建 Windows ffmpeg，未假报已验证产物）

- 新版本构建产出 `third_party/ffmpeg/ffmpeg.exe` / `ffprobe.exe` 的 `-encoders` 含 `png`、`-muxers` 含 `image2pipe`；`selfcheck.py` 不得新增 `missing` / `unexpected_extras`（若 FFmpeg configure 因 `png` / `image2pipe` 隐式选中额外组件，需按实际输出补 `transitive_expected` 或调整，当前本地无法预知生成列表）。
- `selfcheck.py` 的 `capability.encoder.png` / `capability.muxer.image2pipe` 与 `smoke.png_image2pipe_preview_frame`（PNG 魔数 + 非空 stdout）通过；`selfcheck.json → overall_pass=true`；`report.py` 聚合门通过。
- 去掉 `png`/`image2pipe` 的反例应使 `selfcheck.py` 失败并由 `report.py` `load_selfcheck` 硬阻断（本地已用合成 `selfcheck.json` 验证门逻辑）。
- 体积增量实测：预计 `ffmpeg.exe` / `ffprobe.exe` 裸体积增量 < 0.1 MB，`size-report.txt` 与发布包体积以 CI 实测为准。
- `.1` 资产不受影响：已发布 `v9.0.3-clipbeat.1` Release 与资产哈希未被修改；workflow 不覆盖既有 Release（除非显式 `allow_clobber=true`）。

## 已知限制

- 未在本地运行 `scripts/build.sh` / `scripts/report.py` 全量流程（需要 Windows MSYS2 下载源码并编译 FFmpeg，且边界禁止 push/CI 触发）；上述仅为脚本级/静态/门逻辑校验，真实二进制产物待 CI 实跑。
- CI 未跑前，`png`/`image2pipe` 是否触发 configure 隐式附加组件未知；若出现 `unexpected_extras`，`selfcheck.py` 会如实判 fail，需按 CI 输出补登记后再放行。
- 裁剪窗侧的预览代码修复与 `test_real_preview_frame_extraction` 禁用系统回退断言属 `screen-recorder` 仓库范围，按边界未改。
