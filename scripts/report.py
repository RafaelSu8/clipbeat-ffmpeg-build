#!/usr/bin/env python3
"""Aggregate per-variant artifacts into release assets + reports.

Runs on ubuntu-latest after all build jobs. Inputs:
  artifacts/dist-<variant>/...   (uploaded by build jobs)
  pins.json, whitelist.json, scripts/, README.md, LICENSE, .github/...
Outputs (in release-assets/):
  clipbeat-ffmpeg-*.zip, clipbeat-ffprobe-*.zip, raw exes, checksums.sha256,
  build-manifest.json, BUILD-MANIFEST.md, size-report.txt, nvenc-param-diff.txt,
  selfcheck-report.md, selfcheck-evidence.zip, toolchain-versions.txt,
  toolchain-packages.txt, configure-args.txt, RELEASE-NOTES.md, SUMMARY.md,
  clipbeat-ffmpeg-sources-*.tar.gz, SOURCE-MANIFEST.json
"""
from __future__ import annotations

import datetime
import difflib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import plan  # noqa: E402

OUT = ROOT / "release-assets"
META = ROOT / "release-meta"
ART = ROOT / "artifacts"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def mb(n: int) -> str:
    return f"{n / (1024 * 1024):.2f} MB"


def find_variant_dirs():
    found = {}
    if not ART.exists():
        return found
    for sc in ART.rglob("selfcheck.json"):
        d = sc.parent
        if not (d / "ffmpeg.exe").exists():
            continue
        variant = None
        try:
            variant = json.loads(sc.read_text(encoding="utf-8")).get("variant")
        except Exception:  # noqa: BLE001
            variant = None
        if not variant:
            variant = d.name[5:] if d.name.startswith("dist-") else d.name
        found[variant] = d
    return found


def download(url: str, dest: Path, sha256: str | None = None, attempts: int = 4):
    if dest.exists() and sha256 and sha256_file(dest) == sha256:
        return dest
    last = None
    for i in range(attempts):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "clipbeat-ffmpeg-build-report/1.0"})
            with urllib.request.urlopen(req, timeout=180) as r, dest.open("wb") as f:
                shutil.copyfileobj(r, f)
            if sha256 and sha256_file(dest) != sha256:
                raise RuntimeError(f"sha256 mismatch for {url}")
            return dest
        except Exception as exc:  # noqa: BLE001
            last = exc
            time.sleep(2 + i * 2)
    raise RuntimeError(f"download failed: {url}: {last}")


def make_zip(zip_path: Path, entries: dict):
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for arcname, (path_or_bytes, mode) in entries.items():
            if isinstance(path_or_bytes, (bytes, bytearray)):
                data = bytes(path_or_bytes)
                zi = zipfile.ZipInfo(arcname)
                zi.compress_type = zipfile.ZIP_DEFLATED
                zi.external_attr = (mode & 0xFFFF) << 16
                zf.writestr(zi, data)
            else:
                zf.write(path_or_bytes, arcname)


def norm_buildconf(text: str, variant: str, pins) -> list:
    out = []
    extra = pins["variants"][variant]["extra_version"]
    for ln in text.splitlines():
        s = ln.strip()
        if not s:
            continue
        s = s.replace(extra, "clipbeat.t3a.<EXTRA>")
        s = s.replace(f"work/{variant}/", "work/<VARIANT>/")
        s = s.replace(f"/{variant}/", "/<VARIANT>/")
        s = s.replace(variant, "<VARIANT>")
        out.append(s)
    return out


def unified(a_lines, b_lines, fromfile, tofile):
    return list(difflib.unified_diff(a_lines, b_lines, fromfile=fromfile, tofile=tofile, lineterm=""))


def nvenc_option_names(text: str):
    return sorted(set(re.findall(r"^\s{2,}-([A-Za-z0-9_]+)\b", text, re.M)))


def main():
    pins = json.loads((ROOT / "pins.json").read_text(encoding="utf-8"))
    wl = json.loads((ROOT / "whitelist.json").read_text(encoding="utf-8"))
    release = pins["release"]
    tag = os.environ.get("RELEASE_TAG") or release["tag"]
    title = release["name"]
    repo = os.environ.get("GITHUB_REPOSITORY", "RafaelSu8/clipbeat-ffmpeg-build")
    sha = os.environ.get("GITHUB_SHA", "local")
    run_id = os.environ.get("GITHUB_RUN_ID", "local")
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    run_url = f"{server}/{repo}/actions/runs/{run_id}" if run_id != "local" else "local"
    repo_url = f"{server}/{repo}"
    rel_url = f"{repo_url}/releases/tag/{tag}"
    generated_at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    if META.exists():
        shutil.rmtree(META)
    META.mkdir(parents=True)

    vdirs = find_variant_dirs()
    missing = [v for v in pins["variants"] if v not in vdirs]
    if missing:
        raise SystemExit(f"missing variant artifacts: {missing}; found={sorted(vdirs)}")

    selfchecks = {}
    for v in pins["variants"]:
        sc = json.loads((vdirs[v] / "selfcheck.json").read_text(encoding="utf-8"))
        selfchecks[v] = sc

    # ------------------------------------------------------------ toolchain files
    tv_lines, pkg_lines, conf_lines = [], [], []
    tool_versions = {}
    for v in pins["variants"]:
        d = vdirs[v]
        tvp = d / "tool-versions.txt"
        tv = tvp.read_text(encoding="utf-8", errors="replace").strip() if tvp.exists() else ""
        tool_versions[v] = dict(
            (ln.split("=", 1)[0], ln.split("=", 1)[1]) for ln in tv.splitlines() if "=" in ln
        )
        tv_lines.append(f"===== {v} =====")
        tv_lines.append(tv)
        tv_lines.append("")
        pkp = d / "pacman-packages.txt"
        pkg_lines.append(f"===== {v} =====")
        pkg_lines.append(pkp.read_text(encoding="utf-8", errors="replace").strip() if pkp.exists() else "(missing)")
        pkg_lines.append("")
        cfp = d / "configure-args.txt"
        conf_lines.append(f"===== {v} =====")
        conf_lines.append(cfp.read_text(encoding="utf-8", errors="replace").strip() if cfp.exists() else "(missing)")
        conf_lines.append("")
    (OUT / "toolchain-versions.txt").write_text("\n".join(tv_lines) + "\n", encoding="utf-8")
    (OUT / "toolchain-packages.txt").write_text("\n".join(pkg_lines) + "\n", encoding="utf-8")
    (OUT / "configure-args.txt").write_text("\n".join(conf_lines) + "\n", encoding="utf-8")

    # ------------------------------------------------------------ binaries table
    binaries = {}
    for v in pins["variants"]:
        d = vdirs[v]
        binaries[v] = {}
        for exe in ("ffmpeg.exe", "ffprobe.exe"):
            p = d / exe
            binaries[v][exe] = {"size": p.stat().st_size, "sha256": sha256_file(p)}

    # ------------------------------------------------------------ size report
    size_lines = ["ClipBeat FFmpeg 9.0.3 trimmed build - size report", ""]
    size_lines.append("Per-variant binaries (stripped, static):")
    for v in pins["variants"]:
        b = binaries[v]
        size_lines.append(f"  {v:7s} ({pins['variants'][v]['role']})")
        size_lines.append(f"    ffmpeg.exe  {b['ffmpeg.exe']['size']:>10d} bytes  {mb(b['ffmpeg.exe']['size']):>10s}  sha256={b['ffmpeg.exe']['sha256']}")
        size_lines.append(f"    ffprobe.exe {b['ffprobe.exe']['size']:>10d} bytes  {mb(b['ffprobe.exe']['size']):>10s}  sha256={b['ffprobe.exe']['sha256']}")
    size_lines.append("")
    size_lines.append("Incremental size (AMF / QSV reservation), measured on this pipeline:")
    pairs = [
        ("AMF only        (amf13 - base13)", "amf13", "base13"),
        ("QSV only        (qsv13 - base13)", "qsv13", "base13"),
        ("AMF+QSV combined (main13 - base13)", "main13", "base13"),
        ("exp12 vs main13 (nv12.2 headers)", "exp12", "main13"),
    ]
    deltas = {}
    for label, a, b in pairs:
        for exe in ("ffmpeg.exe", "ffprobe.exe"):
            da = binaries[a][exe]["size"] - binaries[b][exe]["size"]
            pct = (da / binaries[b][exe]["size"] * 100.0) if binaries[b][exe]["size"] else 0.0
            size_lines.append(f"  {label}  {exe}: {da:+d} bytes ({da / (1024 * 1024):+.3f} MB, {pct:+.2f}%)")
            deltas[f"{a}-{b}:{exe}"] = {"delta_bytes": da, "delta_mb": round(da / (1024 * 1024), 4), "pct": round(pct, 3)}
    size_lines.append("")
    size_lines.append("Note: amf13 and qsv13 each include the generic hw filters (hwupload, hwmap); in the combined main13 delta they are counted once.")
    (OUT / "size-report.txt").write_text("\n".join(size_lines) + "\n", encoding="utf-8")

    # ------------------------------------------------------------ sources download
    src = pins["sources"]
    src_cache = ROOT / "work" / "report-sources"
    src_cache.mkdir(parents=True, exist_ok=True)
    ff_archive = download(src["ffmpeg"]["url"], src_cache / "ffmpeg.tar.gz", src["ffmpeg"]["sha256"])
    license_txt = b""
    with tarfile.open(ff_archive, "r:gz") as tf:
        for m in tf.getmembers():
            if m.name.endswith("/COPYING.GPLv2"):
                license_txt = tf.extractfile(m).read()
                break
    if not license_txt:
        raise SystemExit("COPYING.GPLv2 not found in FFmpeg archive")
    (OUT / "LICENSE.txt").write_bytes(license_txt)

    downloaded = {"ffmpeg": ff_archive}
    for key in ("x264", "libvpl", "zlib", "nv_codec_headers_main", "nv_codec_headers_exp"):
        s = src[key]
        downloaded[key] = download(s["url"], src_cache / f"{key}.tar.gz", s["sha256"])

    # AMF headers snapshot (sparse checkout at pinned commit)
    amf = src["amf_headers"]
    amf_dir = src_cache / "amf"
    amf_tar = src_cache / f"AMF-headers-{amf['commit'][:8]}.tar.gz"
    if not amf_tar.exists():
        if amf_dir.exists():
            shutil.rmtree(amf_dir)
        amf_dir.mkdir(parents=True)
        cmds = [
            ["git", "init", "-q"],
            ["git", "remote", "add", "origin", amf["repo"]],
            ["git", "fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", amf["commit"]],
            ["git", "sparse-checkout", "init", "--no-cone"],
            ["git", "sparse-checkout", "set", f"/{amf['sparse_path']}/"],
            ["git", "checkout", "-q", "FETCH_HEAD"],
        ]
        for c in cmds:
            subprocess.run(c, cwd=amf_dir, check=True)
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=amf_dir, check=True, capture_output=True, text=True).stdout.strip()
        if head != amf["commit"]:
            raise SystemExit(f"AMF checkout mismatch: {head}")
        with tarfile.open(amf_tar, "w:gz") as tf:
            tf.add(amf_dir / amf["sparse_path"], arcname=f"AMF-headers-{amf['commit'][:8]}/{amf['sparse_path']}")
    amf_sha = sha256_file(amf_tar)

    # ------------------------------------------------------------ NVENC parameter diff
    diff_lines = ["ClipBeat FFmpeg 9.0.3 - NVENC parameter-surface diff: main13 (nv-codec-headers n13.0.19.1) vs exp12 (n12.2.72.0)", ""]
    diff_summary = {}

    def header_text(archive_path, suffix):
        with tarfile.open(archive_path, "r:gz") as tf:
            for m in tf.getmembers():
                if m.name.endswith(suffix):
                    return tf.extractfile(m).read().decode("utf-8", errors="replace")
        raise SystemExit(f"{suffix} not found in {archive_path}")

    hdr_main = header_text(downloaded["nv_codec_headers_main"], "/include/ffnvcodec/nvEncodeAPI.h")
    hdr_exp = header_text(downloaded["nv_codec_headers_exp"], "/include/ffnvcodec/nvEncodeAPI.h")
    ids_main = set(re.findall(r"\bNV(?:ENCAPI)?_[A-Z0-9_]+\b", hdr_main))
    ids_exp = set(re.findall(r"\bNV(?:ENCAPI)?_[A-Z0-9_]+\b", hdr_exp))
    hdr_added = sorted(ids_main - ids_exp)
    hdr_removed = sorted(ids_exp - ids_main)
    hdr_diff = unified(hdr_exp.splitlines(), hdr_main.splitlines(),
                       "nv12.2.72.0/include/ffnvcodec/nvEncodeAPI.h", "nv13.0.19.1/include/ffnvcodec/nvEncodeAPI.h")
    (OUT / "nvenc-header-api-diff.txt").write_text("\n".join(hdr_diff) + "\n", encoding="utf-8")
    diff_summary["_header_api"] = {
        "nv13_sha256": sha256_bytes(hdr_main.encode("utf-8")),
        "nv12_sha256": sha256_bytes(hdr_exp.encode("utf-8")),
        "nv13_lines": len(hdr_main.splitlines()),
        "nv12_lines": len(hdr_exp.splitlines()),
        "identifiers_added_in_13_0": len(hdr_added),
        "identifiers_removed_in_13_0": len(hdr_removed),
        "identifiers_added_sample": hdr_added[:80],
        "identifiers_removed_sample": hdr_removed[:80],
        "diff_file": "nvenc-header-api-diff.txt",
    }
    diff_lines.append(f"===== nvEncodeAPI.h API surface: n13.0.19.1 lines={len(hdr_main.splitlines())} vs n12.2.72.0 lines={len(hdr_exp.splitlines())}; "
                      f"identifiers added in 13.0={len(hdr_added)}, removed in 13.0={len(hdr_removed)} =====")
    diff_lines.append("added in 13.0 (sample): " + ", ".join(hdr_added[:60]))
    diff_lines.append("removed in 13.0 (sample): " + ", ".join(hdr_removed[:60]))
    diff_lines.append("full header diff: nvenc-header-api-diff.txt")
    diff_lines.append("")
    for codec in ("h264_nvenc", "hevc_nvenc", "av1_nvenc"):
        a = (vdirs["main13"] / "nvenc-params" / f"{codec}.txt").read_text(encoding="utf-8", errors="replace").splitlines()
        b = (vdirs["exp12"] / "nvenc-params" / f"{codec}.txt").read_text(encoding="utf-8", errors="replace").splitlines()
        oa, ob = nvenc_option_names("\n".join(a)), nvenc_option_names("\n".join(b))
        added = sorted(set(oa) - set(ob))
        removed = sorted(set(ob) - set(oa))
        diff_summary[codec] = {"main13_options": len(oa), "exp12_options": len(ob), "added_in_13_0": added, "removed_in_13_0": removed}
        diff_lines.append(f"===== {codec}: option surface main13={len(oa)} exp12={len(ob)} added_in_13.0={added} removed_in_13.0={removed} =====")
        diff_lines.extend(unified(b, a, f"exp12/{codec}.txt", f"main13/{codec}.txt"))
        diff_lines.append("")

    # normalized buildconf diff
    bc_main = norm_buildconf((vdirs["main13"] / "buildconf.txt").read_text(encoding="utf-8", errors="replace"), "main13", pins)
    bc_exp = norm_buildconf((vdirs["exp12"] / "buildconf.txt").read_text(encoding="utf-8", errors="replace"), "exp12", pins)
    bc_diff = unified(bc_exp, bc_main, "exp12/buildconf(normalized)", "main13/buildconf(normalized)")
    diff_lines.append("===== buildconf diff (normalized: paths and extra-version masked) =====")
    diff_lines.extend(bc_diff if bc_diff else ["(identical)"])
    diff_lines.append("")

    list_diffs = {}
    for lst in ("encoders", "decoders", "filters", "demuxers", "muxers", "protocols", "bsfs", "hwaccels"):
        pa, pb = vdirs["main13"] / "lists" / f"{lst}.txt", vdirs["exp12"] / "lists" / f"{lst}.txt"
        la = pa.read_text(encoding="utf-8", errors="replace").splitlines() if pa.exists() else []
        lb = pb.read_text(encoding="utf-8", errors="replace").splitlines() if pb.exists() else []
        d = unified(lb, la, f"exp12/lists/{lst}.txt", f"main13/lists/{lst}.txt")
        list_diffs[lst] = len(d)
        diff_lines.append(f"===== list diff: {lst} =====")
        diff_lines.extend(d if d else ["(identical)"])
        diff_lines.append("")
    (OUT / "nvenc-param-diff.txt").write_text("\n".join(diff_lines) + "\n", encoding="utf-8")

    # ------------------------------------------------------------ selfcheck report
    sc_lines = ["# Self-check report", "",
                f"Run: {run_url}  Commit: `{sha}`", "",
                "| variant | role | pass | failures | warnings | ffmpeg.exe | ffprobe.exe |",
                "| --- | --- | --- | --- | --- | --- | --- |"]
    for v in pins["variants"]:
        sc = selfchecks[v]
        b = binaries[v]
        sc_lines.append(
            f"| {v} | {sc.get('role')} | {'PASS' if sc.get('overall_pass') else 'FAIL'} | "
            f"{len(sc.get('failures', []))} | {len(sc.get('warnings', []))} | "
            f"{b['ffmpeg.exe']['size']} B / `{b['ffmpeg.exe']['sha256'][:16]}…` | "
            f"{b['ffprobe.exe']['size']} B / `{b['ffprobe.exe']['sha256'][:16]}…` |"
        )
    sc_lines += ["", "## Whitelist diff summary", ""]
    for v in pins["variants"]:
        sc = selfchecks[v]
        wd = sc.get("whitelist_diff", {})
        sc_lines.append(f"### {v}")
        for cat in ("indev", "filter", "encoder", "decoder", "demuxer", "muxer", "protocol", "parser", "bsf", "hwaccel"):
            if cat not in wd:
                continue
            e = wd[cat]
            if cat == "hwaccel":
                sc_lines.append(f"- {cat}: expected={e['expected']} actual={e['actual']} missing={e['missing']} unexpected={e['extras_unexpected']}")
            else:
                sc_lines.append(f"- {cat}: whitelist={e['whitelist_count']} actual={e['actual_count']} missing={e['missing']} "
                                f"extras_expected={sorted(e['extras_expected'])} extras_unexpected={e['extras_unexpected']}")
        sc_lines.append(f"- dlls ffmpeg.exe: {', '.join(sc.get('dlls', {}).get('ffmpeg.exe', []))}")
        sc_lines.append(f"- dlls ffprobe.exe: {', '.join(sc.get('dlls', {}).get('ffprobe.exe', []))}")
        df = sc.get("driver_floor", {})
        sc_lines.append(f"- driver floor expected: {df.get('expected')} (others checked absent: {df.get('other_floors_checked')})")
        smoke = sc.get("smoke", [])
        sc_lines.append(f"- smoke: {sum(1 for s in smoke if s.get('ok'))}/{len(smoke)} passed")
        sc_lines.append("")
    (OUT / "selfcheck-report.md").write_text("\n".join(sc_lines) + "\n", encoding="utf-8")

    # ------------------------------------------------------------ evidence zip
    ev_path = OUT / "selfcheck-evidence.zip"
    with zipfile.ZipFile(ev_path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for v in pins["variants"]:
            d = vdirs[v]
            for rel in ["selfcheck.json", "selfcheck.txt", "whitelist-diff.txt", "driver-floor.txt", "smoke.txt",
                        "buildconf.txt", "version-ffmpeg.txt", "version-ffprobe.txt", "nvenc-header-check.txt",
                        "tool-versions.txt", "pacman-packages.txt", "configure-args.txt", "license.txt",
                        "nvenc-params/h264_nvenc.txt", "nvenc-params/hevc_nvenc.txt", "nvenc-params/av1_nvenc.txt",
                        "lists/encoders.txt", "lists/decoders.txt", "lists/filters.txt", "lists/demuxers.txt",
                        "lists/muxers.txt", "lists/protocols.txt", "lists/bsfs.txt", "lists/hwaccels.txt",
                        "lists/devices.txt", "pkgconfig/ffnvcodec.pc", "pkgconfig/x264.pc", "pkgconfig/vpl.pc",
                        "pkgconfig/zlib.pc", "amf-version.txt", "vpl-info.txt"]:
                p = d / rel
                if p.exists():
                    zf.write(p, f"{v}/{rel}")

    # ------------------------------------------------------------ sources manifest
    source_manifest = {
        "schema": 1,
        "generated_at": generated_at,
        "upstream_reference": pins["upstream_reference"],
        "sources": {
            "ffmpeg": {**src["ffmpeg"], "archive_name": "ffmpeg-n9.0.3.tar.gz"},
            "nv_codec_headers_main": {**src["nv_codec_headers_main"], "archive_name": "nv-codec-headers-n13.0.19.1.tar.gz"},
            "nv_codec_headers_exp": {**src["nv_codec_headers_exp"], "archive_name": "nv-codec-headers-n12.2.72.0.tar.gz"},
            "x264": {**src["x264"], "archive_name": "x264-0480cb05.tar.gz"},
            "libvpl": {**src["libvpl"], "archive_name": "libvpl-412c5cff.tar.gz"},
            "amf_headers": {**amf, "archive_name": f"AMF-headers-{amf['commit'][:8]}.tar.gz", "archive_sha256": amf_sha},
            "zlib": {**src["zlib"], "archive_name": "zlib-99623ef7.tar.gz"},
        },
        "build_harness": {
            "repo": repo_url,
            "commit": sha,
            "files": ["pins.json", "whitelist.json", "scripts/plan.py", "scripts/build.sh",
                      "scripts/selfcheck.py", "scripts/report.py", ".github/workflows/build.yml"],
            "configure_args_per_variant": "see configure-args.txt",
        },
        "license_note": "Binaries are GPL version 2 or later (FFmpeg --enable-gpl --enable-libx264, no --enable-version3). Corresponding Source = this source bundle + build harness files in the public repo at the pinned commit.",
    }

    # ------------------------------------------------------------ build manifest
    manifest = {
        "schema": 1,
        "project": pins["project"],
        "release": {"tag": tag, "title": title, "url": rel_url},
        "run": {"repo": repo, "commit": sha, "run_id": run_id, "run_url": run_url, "generated_at": generated_at},
        "upstream_reference": pins["upstream_reference"],
        "pins": {
            "ffmpeg": src["ffmpeg"],
            "x264": src["x264"],
            "nv_codec_headers_main": src["nv_codec_headers_main"],
            "nv_codec_headers_exp": src["nv_codec_headers_exp"],
            "libvpl": src["libvpl"],
            "amf_headers": {**amf, "archive_sha256": amf_sha},
            "zlib": src["zlib"],
        },
        "variants": {},
        "incremental_size": deltas,
        "nvenc_param_diff": diff_summary,
        "list_diffs_main13_vs_exp12": list_diffs,
        "source_bundle": "clipbeat-ffmpeg-sources-n9.0.3-r1.tar.gz",
    }
    for v in pins["variants"]:
        vp = plan.variant_plan(pins, wl, v)
        manifest["variants"][v] = {
            "role": vp["role"],
            "description": vp["description"],
            "extra_version": vp["extra_version"],
            "amf": vp["amf"],
            "qsv": vp["qsv"],
            "nvenc_tag": vp["nvenc_tag"],
            "nvenc_commit": vp["nvenc_commit"],
            "nvenc_api": vp["nvenc_api"],
            "driver_floor": vp["driver_floor"],
            "effective_whitelist": vp["effective_whitelist"],
            "binaries": binaries[v],
            "selfcheck_pass": selfchecks[v].get("overall_pass"),
            "selfcheck_failures": selfchecks[v].get("failures", []),
            "selfcheck_warnings": selfchecks[v].get("warnings", []),
            "tool_versions": tool_versions[v],
        }
    manifest["build_harness"] = source_manifest["build_harness"]
    (OUT / "build-manifest.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # BUILD-MANIFEST.md
    ml = ["# ClipBeat FFmpeg 9.0.3 trimmed build - build manifest", "",
          f"- Release: `{tag}` ({title})",
          f"- Repo commit: `{sha}`",
          f"- Workflow run: {run_url}",
          f"- Generated: {generated_at}", "",
          "## Pinned sources (no floating refs)", "",
          "| source | pin | commit | archive sha256 | license |", "| --- | --- | --- | --- | --- |"]
    rows = [
        ("FFmpeg", f"tag `{src['ffmpeg']['tag']}` (branch `{src['ffmpeg']['branch']}`)", src["ffmpeg"]["commit"], src["ffmpeg"]["sha256"], "GPL-2.0-or-later"),
        ("x264", "commit", src["x264"]["commit"], src["x264"]["sha256"], "GPL-2.0-or-later"),
        ("nv-codec-headers (main)", f"tag `{src['nv_codec_headers_main']['tag']}` (SDK {src['nv_codec_headers_main']['sdk']}, floor {src['nv_codec_headers_main']['driver_floor_windows']})", src["nv_codec_headers_main"]["commit"], src["nv_codec_headers_main"]["sha256"], "MIT"),
        ("nv-codec-headers (exp)", f"tag `{src['nv_codec_headers_exp']['tag']}` (SDK {src['nv_codec_headers_exp']['sdk']}, floor {src['nv_codec_headers_exp']['driver_floor_windows']})", src["nv_codec_headers_exp"]["commit"], src["nv_codec_headers_exp"]["sha256"], "MIT"),
        ("libvpl", f"v{src['libvpl']['version']}", src["libvpl"]["commit"], src["libvpl"]["sha256"], "MIT"),
        ("AMF headers", f"v{amf['version']} (sparse `{amf['sparse_path']}`)", amf["commit"], amf_sha, "MIT"),
        ("zlib", f"v{src['zlib']['version']}", src["zlib"]["commit"], src["zlib"]["sha256"], "Zlib"),
    ]
    for r in rows:
        ml.append(f"| {r[0]} | {r[1]} | `{r[2]}` | `{r[3]}` | {r[4]} |")
    ml += ["",
           f"BtbN/FFmpeg-Builds reference commit (pin provenance): `{pins['upstream_reference']['commit']}` ({pins['upstream_reference']['repo']}, {pins['upstream_reference']['commit_date']})",
           "", "## Variants and binaries", "",
           "| variant | role | ffmpeg.exe bytes | ffmpeg.exe sha256 | ffprobe.exe bytes | ffprobe.exe sha256 | selfcheck |",
           "| --- | --- | --- | --- | --- | --- | --- |"]
    for v in pins["variants"]:
        b = binaries[v]
        ml.append(f"| {v} | {pins['variants'][v]['role']} | {b['ffmpeg.exe']['size']} | `{b['ffmpeg.exe']['sha256']}` | "
                  f"{b['ffprobe.exe']['size']} | `{b['ffprobe.exe']['sha256']}` | {'PASS' if selfchecks[v].get('overall_pass') else 'FAIL'} |")
    ml += ["", "## Incremental size (AMF / QSV)", ""]
    ml += ["- " + ln.strip() for ln in size_lines if ln.startswith("  ") and ("(amf13" in ln or "(qsv13" in ln or "(main13" in ln or "(exp12" in ln)]
    ml += ["", "## NVENC parameter surface diff (main13 n13.0.19.1 vs exp12 n12.2.72.0)", ""]
    for codec in ("h264_nvenc", "hevc_nvenc", "av1_nvenc"):
        s = diff_summary[codec]
        ml.append(f"- {codec}: main13 options={s['main13_options']}, exp12 options={s['exp12_options']}, added in 13.0={s['added_in_13_0']}, removed in 13.0={s['removed_in_13_0']}")
    ha = diff_summary["_header_api"]
    ml.append(f"- nvEncodeAPI.h identifiers: added in 13.0={ha['identifiers_added_in_13_0']}, removed in 13.0={ha['identifiers_removed_in_13_0']} (full diff in nvenc-header-api-diff.txt)")
    ml += ["", "## Toolchain (first variant; full list in toolchain-versions.txt / toolchain-packages.txt)", ""]
    for k, val in tool_versions["main13"].items():
        ml.append(f"- {k}: {val}")
    ml += ["", "## Configure arguments (main13)", "", "```"] + \
          (vdirs["main13"] / "configure-args.txt").read_text(encoding="utf-8", errors="replace").strip().splitlines() + ["```", ""]
    (OUT / "BUILD-MANIFEST.md").write_text("\n".join(ml) + "\n", encoding="utf-8")
    (OUT / "SOURCE-MANIFEST.json").write_text(json.dumps(source_manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    # ------------------------------------------------------------ packages
    manifest_bytes = (OUT / "build-manifest.json").read_bytes()
    readme_common = (
        "ClipBeat FFmpeg 9.0.3 trimmed build (T3-A)\n"
        "==========================================\n\n"
        "License: GPL version 2 or later (FFmpeg configured with --enable-gpl --enable-libx264, without --enable-version3).\n"
        "See LICENSE.txt (GPLv2) in this archive.\n\n"
        "Corresponding Source (GPLv2):\n"
        f"  Repository: {repo_url}/tree/{tag}\n"
        f"  Release:    {rel_url}\n"
        "  Source bundle asset: clipbeat-ffmpeg-sources-n9.0.3-r1.tar.gz\n"
        "  (contains exact upstream archives + build harness + SOURCE-MANIFEST.json)\n\n"
    )
    pkg_specs = [
        ("clipbeat-ffmpeg-9.0.3-win64-nv13.0.zip", "main13", "ffmpeg.exe",
         "Production package (mainline nv-codec-headers n13.0.19.1, NVENC driver floor 570.0).\n"
         "Contains ffmpeg.exe only; ffprobe.exe is intentionally NOT in this production package.\n"),
        ("clipbeat-ffmpeg-9.0.3-win64-nv12.2-experimental.zip", "exp12", "ffmpeg.exe",
         "Experimental package (nv-codec-headers n12.2.72.0, NVENC driver floor 551.76).\n"
         "For NVENC parameter-surface comparison; does not replace the mainline package.\n"),
        ("clipbeat-ffprobe-9.0.3-win64-nv13.0.zip", "main13", "ffprobe.exe",
         "ffprobe.exe for integration tests only (same trimmed component set as production main13).\n"
         "NOT part of the production package.\n"),
        ("clipbeat-ffprobe-9.0.3-win64-nv12.2-experimental.zip", "exp12", "ffprobe.exe",
         "ffprobe.exe for integration tests only (experimental nv12.2 variant).\n"
         "NOT part of the production package.\n"),
        ("clipbeat-ffmpeg-9.0.3-win64-nv13.0-baseline-noamfqsv.zip", "base13", "ffmpeg.exe",
         "Size-measurement baseline: main13 without AMF and QSV.\n"),
        ("clipbeat-ffmpeg-9.0.3-win64-nv13.0-amf-only.zip", "amf13", "ffmpeg.exe",
         "Size-measurement variant: main13 with AMF only (QSV disabled).\n"),
        ("clipbeat-ffmpeg-9.0.3-win64-nv13.0-qsv-only.zip", "qsv13", "ffmpeg.exe",
         "Size-measurement variant: main13 with QSV only (AMF disabled).\n"),
    ]
    for zip_name, variant, exe, note in pkg_specs:
        vp = plan.variant_plan(pins, wl, variant)
        b = binaries[variant][exe]
        readme = readme_common + (
            f"Variant: {variant} ({vp['role']})\n"
            f"Version string: 9.0.3-{vp['extra_version']}\n"
            f"nv-codec-headers: {vp['nvenc_tag']} ({vp['nvenc_commit']}), NVENC API {vp['nvenc_api']}, "
            f"minimum NVIDIA driver {vp['driver_floor']}\n"
            f"File: {exe}  size={b['size']} bytes  sha256={b['sha256']}\n\n{note}\n"
            f"Build manifest: see BUILD-MANIFEST.json in this archive; full evidence in selfcheck-evidence.zip on the release page.\n"
        )
        make_zip(OUT / zip_name, {
            exe: (vdirs[variant] / exe, 0o755),
            "LICENSE.txt": (license_txt, 0o644),
            "README.txt": (readme.encode("utf-8"), 0o644),
            "BUILD-MANIFEST.json": (manifest_bytes, 0o644),
        })

    # raw exes for direct use / integration tests
    for name, variant, exe in [
        ("ffmpeg-9.0.3-win64-nv13.0.exe", "main13", "ffmpeg.exe"),
        ("ffprobe-9.0.3-win64-nv13.0.exe", "main13", "ffprobe.exe"),
        ("ffmpeg-9.0.3-win64-nv12.2-experimental.exe", "exp12", "ffmpeg.exe"),
        ("ffprobe-9.0.3-win64-nv12.2-experimental.exe", "exp12", "ffprobe.exe"),
    ]:
        shutil.copyfile(vdirs[variant] / exe, OUT / name)

    # ------------------------------------------------------------ source bundle
    src_bundle = OUT / "clipbeat-ffmpeg-sources-n9.0.3-r1.tar.gz"
    with tarfile.open(src_bundle, "w:gz") as tf:
        def add_bytes(arcname, data):
            ti = tarfile.TarInfo(arcname)
            ti.size = len(data)
            ti.mode = 0o644
            ti.mtime = 0
            tf.addfile(ti, io.BytesIO(data))

        def add_file(arcname, path: Path):
            ti = tf.gettarinfo(str(path), arcname=arcname)
            ti.uid = ti.gid = 0
            ti.uname = ti.gname = ""
            ti.mtime = 0
            with path.open("rb") as f:
                tf.addfile(ti, f)

        add_file("clipbeat-ffmpeg-sources-n9.0.3-r1/SOURCES/ffmpeg-n9.0.3.tar.gz", downloaded["ffmpeg"])
        add_file("clipbeat-ffmpeg-sources-n9.0.3-r1/SOURCES/nv-codec-headers-n13.0.19.1.tar.gz", downloaded["nv_codec_headers_main"])
        add_file("clipbeat-ffmpeg-sources-n9.0.3-r1/SOURCES/nv-codec-headers-n12.2.72.0.tar.gz", downloaded["nv_codec_headers_exp"])
        add_file("clipbeat-ffmpeg-sources-n9.0.3-r1/SOURCES/x264-0480cb05.tar.gz", downloaded["x264"])
        add_file("clipbeat-ffmpeg-sources-n9.0.3-r1/SOURCES/libvpl-412c5cff.tar.gz", downloaded["libvpl"])
        add_file("clipbeat-ffmpeg-sources-n9.0.3-r1/SOURCES/zlib-99623ef7.tar.gz", downloaded["zlib"])
        add_file(f"clipbeat-ffmpeg-sources-n9.0.3-r1/SOURCES/AMF-headers-{amf['commit'][:8]}.tar.gz", amf_tar)
        add_bytes("clipbeat-ffmpeg-sources-n9.0.3-r1/SOURCE-MANIFEST.json", (OUT / "SOURCE-MANIFEST.json").read_bytes())
        add_bytes("clipbeat-ffmpeg-sources-n9.0.3-r1/BUILD-MANIFEST.md", (OUT / "BUILD-MANIFEST.md").read_bytes())
        add_bytes("clipbeat-ffmpeg-sources-n9.0.3-r1/BUILD-MANIFEST.json", (OUT / "build-manifest.json").read_bytes())
        add_bytes("clipbeat-ffmpeg-sources-n9.0.3-r1/HARNESS/configure-args.txt", (OUT / "configure-args.txt").read_bytes())
        add_bytes("clipbeat-ffmpeg-sources-n9.0.3-r1/HARNESS/toolchain-versions.txt", (OUT / "toolchain-versions.txt").read_bytes())
        for rel in ["pins.json", "whitelist.json", "README.md", "LICENSE", ".gitattributes", ".gitignore",
                    "scripts/plan.py", "scripts/build.sh", "scripts/selfcheck.py", "scripts/report.py",
                    ".github/workflows/build.yml"]:
            p = ROOT / rel
            if p.exists():
                add_file(f"clipbeat-ffmpeg-sources-n9.0.3-r1/HARNESS/{rel}", p)

    # ------------------------------------------------------------ release notes
    rl = [f"# {title}", "",
          "Trimmed, statically linked Windows x64 FFmpeg **9.0.3** for ClipBeat (影脉 ClipBeat), built by GitHub Actions from pinned sources.", "",
          f"- Workflow run: {run_url}",
          f"- Build repo commit: `{sha}`",
          f"- Generated: {generated_at}", "",
          "## Assets", "",
          "| asset | variant | contents / purpose |", "| --- | --- | --- |"]
    for zip_name, variant, exe, note in pkg_specs:
        rl.append(f"| `{zip_name}` | {variant} | {exe} + LICENSE.txt + README.txt + BUILD-MANIFEST.json |")
    rl += [
        "| `ffmpeg-9.0.3-win64-nv13.0.exe` / `ffprobe-9.0.3-win64-nv13.0.exe` | main13 | raw mainline binaries |",
        "| `ffmpeg-9.0.3-win64-nv12.2-experimental.exe` / `ffprobe-9.0.3-win64-nv12.2-experimental.exe` | exp12 | raw experimental binaries (NVENC SDK 12.2 headers) |",
        "| `selfcheck-evidence.zip` | all | full self-check evidence (buildconf, lists, whitelist diff, DLL imports, driver floor, NVENC params, smoke tests) |",
        "| `clipbeat-ffmpeg-sources-n9.0.3-r1.tar.gz` | — | GPL Corresponding Source bundle (exact upstream archives + build harness + manifests) |",
        "| `build-manifest.json` / `BUILD-MANIFEST.md` / `SOURCE-MANIFEST.json` | — | pinned versions, toolchain, configure args, hashes |",
        "| `size-report.txt` / `nvenc-param-diff.txt` / `selfcheck-report.md` | — | size + incremental AMF/QSV report, NVENC 13.0 vs 12.2 diff, self-check summary |",
        "| `checksums.sha256` | — | SHA256 of all release assets |", "",
        "## Binaries (stripped, static, zero MinGW runtime DLLs)", "",
        "| variant | ffmpeg.exe | sha256 | ffprobe.exe | sha256 |", "| --- | --- | --- | --- | --- |"]
    for v in pins["variants"]:
        b = binaries[v]
        rl.append(f"| {v} | {b['ffmpeg.exe']['size']} B ({mb(b['ffmpeg.exe']['size'])}) | `{b['ffmpeg.exe']['sha256']}` | "
                  f"{b['ffprobe.exe']['size']} B ({mb(b['ffprobe.exe']['size'])}) | `{b['ffprobe.exe']['sha256']}` |")
    rl += ["", "## Incremental size (AMF / QSV reservation, measured)", ""]
    rl += ["- " + ln.strip() for ln in size_lines if ln.startswith("  ") and ("(amf13" in ln or "(qsv13" in ln or "(main13" in ln or "(exp12" in ln)]
    rl += ["", "## NVENC parameter-surface diff (main13 n13.0.19.1 vs exp12 n12.2.72.0)", ""]
    for codec in ("h264_nvenc", "hevc_nvenc", "av1_nvenc"):
        s = diff_summary[codec]
        rl.append(f"- {codec}: options main13={s['main13_options']} vs exp12={s['exp12_options']}; added in 13.0={s['added_in_13_0']}; removed in 13.0={s['removed_in_13_0']}")
    ha = diff_summary["_header_api"]
    rl.append(f"- nvEncodeAPI.h: identifiers added in 13.0={ha['identifiers_added_in_13_0']}, removed in 13.0={ha['identifiers_removed_in_13_0']} (full diff in nvenc-header-api-diff.txt)")
    rl += ["", "Full unified diff in `nvenc-param-diff.txt`.", "",
           "## Pinned sources", ""]
    for r in rows:
        rl.append(f"- {r[0]}: {r[1]} — `{r[2]}` (sha256 `{r[3]}`)")
    rl += ["",
           "## Self-check summary", "",
           "| variant | result | failures | warnings |", "| --- | --- | --- | --- |"]
    for v in pins["variants"]:
        sc = selfchecks[v]
        rl.append(f"| {v} | {'PASS' if sc.get('overall_pass') else 'FAIL'} | {len(sc.get('failures', []))} | {len(sc.get('warnings', []))} |")
    rl += ["", "Details: `selfcheck-report.md` and `selfcheck-evidence.zip`.", "",
           "## License / Corresponding Source", "",
           "Binaries are **GPL version 2 or later** (FFmpeg `--enable-gpl --enable-libx264`, `--enable-version3` not used). "
           "The complete Corresponding Source is provided in `clipbeat-ffmpeg-sources-n9.0.3-r1.tar.gz` and in the public build repository "
           f"({repo_url}, tag `{tag}`): exact upstream archives (FFmpeg n9.0.3, x264, nv-codec-headers, libvpl, AMF headers, zlib), "
           "build scripts, whitelist, configure arguments and build manifest.", ""]
    (OUT / "RELEASE-NOTES.md").write_text("\n".join(rl) + "\n", encoding="utf-8")

    # summary for $GITHUB_STEP_SUMMARY
    sm = [f"## ClipBeat FFmpeg 9.0.3 trimmed build ({tag})", "",
          f"Workflow run: {run_url}", "",
          "| variant | ffmpeg.exe | ffprobe.exe | selfcheck |", "| --- | --- | --- | --- |"]
    for v in pins["variants"]:
        b = binaries[v]
        sm.append(f"| {v} | {mb(b['ffmpeg.exe']['size'])} | {mb(b['ffprobe.exe']['size'])} | {'PASS' if selfchecks[v].get('overall_pass') else 'FAIL'} |")
    sm += ["", "Incremental size (ffmpeg.exe):"]
    for ln in size_lines:
        if "ffmpeg.exe:" in ln and ("(amf13" in ln or "(qsv13" in ln or "(main13" in ln or "(exp12" in ln):
            sm.append("- " + ln.strip())
    sm += ["", "NVENC param diff (main13 vs exp12):"]
    for codec in ("h264_nvenc", "hevc_nvenc", "av1_nvenc"):
        s = diff_summary[codec]
        sm.append(f"- {codec}: options {s['main13_options']} vs {s['exp12_options']}; added in 13.0={s['added_in_13_0']}")
    ha = diff_summary["_header_api"]
    sm.append(f"- nvEncodeAPI.h identifiers added in 13.0={ha['identifiers_added_in_13_0']}, removed in 13.0={ha['identifiers_removed_in_13_0']}")
    (META / "SUMMARY.md").write_text("\n".join(sm) + "\n", encoding="utf-8")

    # release title helper
    (META / "release-title.txt").write_text(title + "\n", encoding="utf-8")

    # ------------------------------------------------------------ checksums
    checks = []
    for p in sorted(OUT.iterdir()):
        if p.is_file() and p.name != "checksums.sha256":
            checks.append(f"{sha256_file(p)}  {p.name}")
    (OUT / "checksums.sha256").write_text("\n".join(checks) + "\n", encoding="utf-8")

    print("\n".join(sm))
    print(f"\nrelease assets in {OUT}:")
    for p in sorted(OUT.iterdir()):
        if p.is_file():
            print(f"  {p.name}  {p.stat().st_size} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
