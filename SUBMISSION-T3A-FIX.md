# SUBMISSION T3-A-FIX：影脉 ClipBeat 裁剪 FFmpeg CI 终审 P2 机械小修

执行者：OpenCode DeepSeek V4.1 Flash（max）。工作目录：`D:\AI-PROJECT-HUB\clipbeat-ffmpeg-build`。
基线：`7949ba5cf6bbf61bc73a02df2c95b3d08c229359`（`main`）。终审依据：`D:\AI-PROJECT-HUB\clipbeat-perf-verify\FINAL-REVIEW-T3A.md`（CAN SHIP WITH FIXES，P0=0/P1=0/P2=6）。

边界遵守：仅修改 `clipbeat-ffmpeg-build` 内文件；**未修改 `screen-recorder` 任何文件**（仅只读核对 `ffmpeg_builder.py` 行号）；**未 push、未打 tag、未发/改 GitHub Release、未触发 workflow_dispatch**；未改 `pins.json → release.tag`（保持 `v9.0.3-clipbeat.1`）与任何既有钉版版本/哈希/白名单（仅按 P2-3 新增 AMF 确定性归档 `archive_sha256`）。仅做本地 commit。
本地 commit：见交卷回执与 `git log -1`（本文件与全部改动在同一 commit 内，自引用 SHA 无法写入文件自身）。

## 改动文件清单

- `.github/workflows/build.yml`
- `scripts/report.py`
- `scripts/selfcheck.py`
- `pins.json`
- `whitelist.json`
- `SUBMISSION-T3A.md`
- `SUBMISSION-T3A-FIX.md`（本交卷文件）

## P2-1 发布护栏（`.github/workflows/build.yml`）

- `.github/workflows/build.yml:4-19`：`push` 同时监听 `branches: [main]` 与 `tags: ['v*']`；`workflow_dispatch` 新增 boolean 输入 `publish_release`（默认 `false`，原为 `true`）与 `allow_clobber`（默认 `false`）。
- `.github/workflows/build.yml:131-154`：`Publish GitHub Release` 步骤 `if`（L132）收紧为：
  `(github.event_name == 'workflow_dispatch' && inputs.publish_release == true) || (github.event_name == 'push' && startsWith(github.ref, 'refs/tags/v'))`。
- 已存在 Release 处理（L141-154）：`gh release view "$TAG"` 成功且 `ALLOW_CLOBBER` 不为 `true` 时 `::error::` 并 `exit 1`；仅在显式 `allow_clobber=true` 时才 `--clobber`，并在日志打印 4 行大号 `WARNING / OVERWRITING EXISTING RELEASE` 警告。移除了原无条件 `--clobber`。
- 无 job 级 `inputs` 引用：`report` job 的 `if`（L97）仍只依赖 `!cancelled() && needs.build.result == 'success'`，tag 推送时 `inputs` 为空不会报错；`ALLOW_CLOBBER: ${{ inputs.allow_clobber }}` 在 tag 推送时为空串，脚本用 `${ALLOW_CLOBBER:-false}` 兜底为 false。

发布条件三场景结论（人工按上述表达式逐场景核对）：

| 场景 | event_name | ref | inputs | 发布结果 |
| --- | --- | --- | --- | --- |
| push 到 main | `push` | `refs/heads/main` | 空 | 第一项 false、第二项 `startsWith(..., 'refs/tags/v')` false → **不发布**（仅构建/自检/聚合产物 artifact） |
| push `v*` tag | `push` | `refs/tags/v9.0.3-clipbeat.N` | 空 | 第二项 true → **发布**（Release 已存在且未开 allow_clobber → 硬失败中止） |
| dispatch `publish_release=false`（默认） | `workflow_dispatch` | `refs/heads/main` | `publish_release=false` | 第一项 `true && false` false、第二项 false → **不发布** |
| dispatch `publish_release=true` | `workflow_dispatch` | `refs/heads/main` | `publish_release=true` | 第一项 true → **发布**；已有 Release 默认中止，`allow_clobber=true` 才大声警告并覆盖 |

## P2-2 workflow 权限与 Action 钉 SHA（`.github/workflows/build.yml`）

- `.github/workflows/build.yml:21-22`：顶层 `permissions: contents: read`。
- `.github/workflows/build.yml:99-100`：仅 `report` job 声明 `permissions: contents: write`；`plan`/`build` job 继承只读。
- 9 处 `uses:` 全部钉到完整 40 位 commit SHA 并保留行尾版本注释：
  - `actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7`（L36/L46/L102）
  - `msys2/setup-msys2@44f5200f40cc9c28b5d3fdc83540783f92d61f5e # v2`（L52）
  - `actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0 # v7`（L70/L104）
  - `actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9 # v7`（L88/L124）
  - `actions/download-artifact@9000827ccba6bdab643e8b6fd33ac0654aef8333 # v8`（L109）

SHA 来源核法（2026-12-18，经代理 `http://127.0.0.1:7892`）：

1. GitHub REST API `GET https://api.github.com/repos/<owner>/<repo>/git/ref/tags/<tag>`：5 个标签的 `object.type` 均为 `commit`（轻量标签，无需 annotated tag 解引用），`object.sha` 即上表 40 位值。
2. 交叉核验 `git ls-remote https://github.com/<owner>/<repo>.git refs/tags/<tag>`：5 个标签返回的 SHA 与 API 完全一致（`refs/tags/v7` checkout `3d3c42e5…`、`v2` setup-msys2 `44f5200f…`、`v7` setup-python `6d4fd22b…`、`v7` upload-artifact `cf430e03…`、`v8` download-artifact `9000827c…`）。

## P2-3 AMF 归档确定性 + 文档口径（`report.py` / `SUBMISSION-T3A.md` / `whitelist.json` / `pins.json`）

- `scripts/report.py:108-139`：新增 `deterministic_tar_gz()`：`gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0)`（压缩级别默认 9）、`tarfile.GNU_FORMAT`、按归档名排序、每个成员 `mtime=0, uid=0, gid=0, uname="", gname="", mode=0o644`，先写 `.tmp` 再替换。
- `scripts/report.py:303-342`：AMF sparse checkout 增加 `git config core.autocrlf false`（跨平台字节一致）与 `/LICENSE.txt`（P2-4 用）；每次从真实 `amf/public/include` 57 个文件重建 `AMF-headers-57ee0cfb.tar.gz`（L329-336）；L337-342 读取 `pins.json → sources.amf_headers.archive_sha256`，不一致即 `raise SystemExit(...)` 硬失败。
- `scripts/report.py:695-728`：外层 `clipbeat-ffmpeg-sources-n9.0.3-r1.tar.gz` 改用同一 `deterministic_tar_gz()` 打包（L728），成员排序 + 元数据归零 + gzip mtime=0。
- `pins.json:91-93`：`sources.amf_headers.archive_sha256 = "4e7afc3ae79e740e855981391cd4bcc04fd2a2866b31e52771a9ee4f22722f49"`，并加 `archive_name`、`archive_note` 说明确定性规则与硬校验。
- `SUBMISSION-T3A.md:31`：AMF 归档 SHA 修正为已发布 Release 实际值 `b6ec567e31b8813c640bb5079b1780ef564e0a230e46782e61558daccde5b336`，并明确注明该值是旧非确定性打包的 Release 实际值，确定性打包后的新稳定值以 `pins.json → sources.amf_headers.archive_sha256` 为准（避免口径再分裂）。
- `SUBMISSION-T3A.md:115`、`whitelist.json:35`：`ffmpeg_builder.py:89-90,684` → `89-90,707`。已只读核对 `screen-recorder/src/screen_recorder/core/ffmpeg_builder.py` 当前第 707 行为 `parts.append(_BT709_SETPARAMS)`（`_BT709_SETPARAMS` 定义在 L89-90 为 `setparams=...`），行号核对成立。

AMF 新稳定 SHA256（真实 AMF 头文件目录实测，`work/report-sources/amf/amf/public/include`，57 文件 612,668 B，pinned commit `57ee0cfb0e1a08d9041f77435653794c1b012be0`，无 CRLF 文件）：**`4e7afc3ae79e740e855981391cd4bcc04fd2a2866b31e52771a9ee4f22722f49`**（两次打包一致，gzip header `1f8b08000000000002ff` 即 MTIME=0，57 成员元数据全部 mtime=0/uid=gid=0/uname=gname=""）。

## P2-4 分发 zip 附第三方许可（`scripts/report.py`）

- `scripts/report.py:344-401`：从本次构建实际下载/签出的上游源码提取并拼装 `THIRD-PARTY-LICENSES.txt`（每段含 Component、Version、License、Source、Extracted from）：
  - libvpl v2.17.0（MIT）：`libvpl.tar.gz` 顶层 `LICENSE`（1,074 B，原文）；
  - zlib v1.4（Zlib）：`zlib.tar.gz` 顶层 `LICENSE`（1,002 B，原文）；
  - nv-codec-headers main `n13.0.19.1` 与 exp `n12.2.72.0`（MIT）：源码归档内 `include/ffnvcodec/nvEncodeAPI.h` 头部许可证注释块（各 1,198 B，原文；该归档无独立 LICENSE 文件，未凭记忆默写）；
  - AMD AMF v1.5.3.0（MIT）：pinned sparse checkout 根 `LICENSE.txt`（含 AMD 标准声明 + MIT 全文；已加入 sparse-checkout 路径）。
- `scripts/report.py:687-693`：全部 7 个分发 zip（生产/实验/ffprobe/体积对照）新增 `THIRD-PARTY-LICENSES.txt`；既有 `ffmpeg.exe`/`LICENSE.txt`/`README.txt`/`BUILD-MANIFEST.json` 命名不变；README 增加一行指引（L648-649），RELEASE-NOTES 资产表内容列同步（L739）。
- 提取失败会 `raise SystemExit(...)` 硬失败（`archive_member_bytes`/`top_level_member`/AMF LICENSE 检查），不存在静默缺口。

## P2-5 report.py 自检阻断门与证据归档（`scripts/report.py`）

- `scripts/report.py:142-151`：新增 `load_selfcheck()`，要求 `sc.get("overall_pass") is True`，否则 `raise SystemExit("selfcheck overall_pass is not True for variant ...")`（带变体名与 failures）；L220-222 汇总循环改为调用它。
- `scripts/report.py:524-527`：`selfcheck-evidence.zip` 追加收集存在的 `dlls-*.txt`、`objdump-*.txt`、`sections-*.txt`（按现有 `build.sh` 实际文件名模式：`dlls-ffmpeg.txt`/`dlls-ffprobe.txt`/`objdump-ffmpeg.txt`/`objdump-ffprobe.txt`/`sections-ffmpeg.txt`/`sections-ffprobe.txt`；不存在不报错）。
- `scripts/report.py:720`：源码包 `HARNESS/` 增加 `toolchain-packages.txt`（生成于 L246，始终存在）。

## P2-6 selfcheck 加固（`scripts/selfcheck.py`）

- `scripts/selfcheck.py:683-695`：`segment_muxer` 改为双输出 lavfi 图（`testsrc2 320x180@30 1.5s` + `sine 1000Hz 48kHz 1.5s, pan=stereo`），`-map 0:v -map 0:a`，`libx264 + aac 128k` 分段 mpegts。
- `scripts/selfcheck.py:706-717`：多段 `concat` → mp4 改用 `-c copy -bsf:a aac_adtstoasc` 显式覆盖 ADTS→MP4 路径，ffprobe 增加断言音频为 `aac`（video 仍断言 `h264`）。
- `scripts/selfcheck.py:719-752`：新增 `ffprobe -v error -select_streams v:0 -show_frames -read_intervals %+#1 -of json smoke.ts` 冒烟，断言 rc=0 且 `frames >= 1`；`ffprobe.exe` 不存在时记录 `{"ok": null, "skipped": true, "reason": ...}` 与 `[SKIP]` 行、不 `chk.add`（不假绿）；`smoke.ts` 未产出同样记录 skip 原因。
- `scripts/selfcheck.py:558-560`：`other_floors` 固定并入 `{"610.00", "570.0", "551.76"} - {floor}`，任何变体二进制含有其他地板串（尤其 `610.00\0`）即失败。

## 验证命令与结果

1. 语法编译：
   - `python -m py_compile scripts/plan.py scripts/report.py scripts/selfcheck.py` → 通过（`py_compile OK`）。
2. `build.yml` YAML 解析（PyYAML）：
   - 解析通过；`jobs = ['plan','build','report']`；顶层 `permissions = {'contents':'read'}`；`report.permissions = {'contents':'write'}`；`push = {'branches':['main'],'tags':['v*'],'paths-ignore':['**.md']}`；`workflow_dispatch.inputs.publish_release.default = False`、`allow_clobber.default = False`。
   - 9 处 `uses:` 正则核验全部匹配 `@[0-9a-f]{40}`。
   - 发布步骤 `if` 三个场景结论见 P2-1 表格（push main 不发布 / push v* tag 发布 / dispatch publish_release=false 不发布、true 发布）。
3. AMF 确定性打包实测（真实 pinned AMF 头文件目录，`work/report-sources/amf`，`work/verify_p2.py`）：
   - `AMF entries: 57`
   - 第 1 次 SHA256：`4e7afc3ae79e740e855981391cd4bcc04fd2a2866b31e52771a9ee4f22722f49`
   - 第 2 次 SHA256：`4e7afc3ae79e740e855981391cd4bcc04fd2a2866b31e52771a9ee4f22722f49`
   - `AMF deterministic equal: True`；`pins AMF sha matches: True`；gzip header `1f8b08000000000002ff`（mtime=0）；57 成员 `mtime/uid/gid/uname/gname` 异常数 0。
   - 外层样本打包两次也一致（`6937e307cdc0d0c9f33f7401fccd71cd9ac9786bb2153123754340c9eeb668af`）。
4. `report.py` `overall_pass` 断言最小复现（`work/verify_p2.py` 构造临时 `selfcheck.json`，不跑全量 report）：
   - `overall_pass=false` 且 `failures=["boom"]` → `SystemExit: selfcheck overall_pass is not True for variant 'fake' (...); failures=['boom']`（硬失败）。
   - `overall_pass=true` → 正常加载返回 `True`。
5. 第三方许可提取实测（真实本地归档/签出）：libvpl LICENSE 1,074 B（以 `MIT License` 开头）；zlib LICENSE 1,002 B（含 `Permission is granted`）；nv-codec-headers main/exp 许可证注释块各 1,198 B（含 `Permission is hereby granted`）；AMF `LICENSE.txt` 含 `MIT license` 与 MIT 全文。
6. `git diff --stat`（提交前）：4 个修改文件 + 交卷文件；`git status` 无未跟踪临时文件（`work/` 已 gitignore）。完整文件清单：
   - 修改：`.github/workflows/build.yml`、`scripts/report.py`、`scripts/selfcheck.py`、`pins.json`、`whitelist.json`、`SUBMISSION-T3A.md`
   - 新增：`SUBMISSION-T3A-FIX.md`
   - `screen-recorder`：本会话未写入任何文件；未 push。

## 已知限制

- 本单只做本地静态/脚本级验证；未在 GitHub Actions 重跑构建（边界禁止 push/tag/dispatch）。`segment_muxer` 含音频、`concat -bsf:a aac_adtstoasc`、`ffprobe -show_frames` 三项冒烟需下一次受控 CI 运行实跑确认。
- 按边界未改 `pins.json → release.tag`；`v9.0.3-clipbeat.1` 已发布 Release 仍含旧非确定性 AMF 归档（`b6ec567e…`）与不含 `THIRD-PARTY-LICENSES.txt` 的旧 zip。Muse 复核后若要重新发布，应递增 tag 到 `v9.0.3-clipbeat.2`（P2-1 护栏也会阻止未经 `allow_clobber=true` 的覆盖）。
- AMF 新稳定 SHA 由本地 Windows + 真实 AMF commit sparse checkout 计算；report.py 已强制 `core.autocrlf=false`、固定成员排序/元数据/模式，CI Linux 环境应得到同一 SHA，并由 report.py 硬校验兜底。
- nv-codec-headers 上游归档无独立 LICENSE 文件，许可全文取自归档内 `nvEncodeAPI.h` 头部 MIT 注释（原文提取，未默写）；如后续该头文件许可注释变化，拼装文本随之变化。
