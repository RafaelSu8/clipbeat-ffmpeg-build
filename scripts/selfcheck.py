#!/usr/bin/env python3
"""Self-check one built ClipBeat FFmpeg variant.

Runs after scripts/build.sh in the same GitHub Actions job (Windows runner).
Verifies:
  * ffmpeg -version / -buildconf / -L (GPLv2, no version3)
  * runtime component lists (-encoders/-decoders/-filters/-demuxers/-muxers/
    -protocols/-bsfs/-hwaccels) cross-checked against configure-generated lists
    (filter_list.c, codec_list.c, parser_list.c, bsf_list.c, demuxer_list.c,
    muxer_list.c, indev_list.c, protocol_list.c)
  * whitelist diff: every whitelisted component present; extras classified as
    expected-transitive (whitelist.json) or unexpected (failure)
  * feature assertions from config.h/config_components.h
  * DLL imports via objdump (only Windows system DLLs, zero MinGW runtime DLLs)
  * stripped binaries (no .debug sections)
  * NVENC driver-floor assertion (13.0 -> 570.0, 12.2 -> 551.76) at header and
    binary-string level
  * NVENC parameter dump (-h encoder=h264_nvenc/hevc_nvenc/av1_nvenc)
  * lavfi smoke tests that mirror the ClipBeat integration-test command shapes,
    plus png/image2pipe preview-frame, rawvideo named-pipe input (WO-4B) and
    pad/setsar canvas normalization (WO-5) smokes
  * required capabilities (whitelist.json additions with required_capability:
    true) are dual-checked in the configure-generated and runtime lists and
    hard-fail when missing; v9.0.3-clipbeat.5 adds demuxer+muxer ffmetadata,
    muxer+encoder gif and filters palettegen/paletteuse/split/crop/gblur/
    boxblur/overlay/amix on top of the existing png/image2pipe/rawvideo/pad/
    setsar/libdav1d capabilities, keeping all earlier checks strict
Writes selfcheck.json / selfcheck.txt / whitelist-diff.txt / driver-floor.txt /
smoke.txt / lists/*.txt into dist/<variant>/ and exits non-zero on failure.
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import plan  # noqa: E402

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

ALLOWED_SYSTEM_DLLS = {
    "kernel32.dll", "kernelbase.dll", "user32.dll", "advapi32.dll", "gdi32.dll",
    "winmm.dll", "ws2_32.dll", "wsock32.dll", "ole32.dll", "oleaut32.dll",
    "shell32.dll", "shlwapi.dll", "bcrypt.dll", "crypt32.dll", "cfgmgr32.dll",
    "setupapi.dll", "version.dll", "psapi.dll", "dxgi.dll", "d3d11.dll",
    "dxva2.dll", "dwmapi.dll", "propsys.dll", "wintrust.dll", "mfplat.dll",
    "mfuuid.dll", "mf.dll", "ntdll.dll", "rpcrt4.dll", "secur32.dll",
    "sspicli.dll", "userenv.dll", "winhttp.dll", "dnsapi.dll", "iphlpapi.dll",
    "normaliz.dll", "bcryptprimitives.dll", "combase.dll", "ucrtbase.dll",
    "msvcrt.dll", "dbghelp.dll", "powrprof.dll", "wininet.dll", "urlmon.dll",
    "windowscodecs.dll", "uxtheme.dll", "imm32.dll", "comdlg32.dll",
    "comctl32.dll", "msimg32.dll", "avrt.dll", "winspool.drv", "d3d12.dll",
    "dcomp.dll", "dxcore.dll", "directml.dll", "opengl32.dll",
    "d3dcompiler_47.dll", "sechost.dll", "wldap32.dll", "netapi32.dll",
    "netutils.dll", "srvcli.dll", "wkscli.dll", "logoncli.dll", "samcli.dll",
    "imagehlp.dll", "cryptbase.dll", "profapi.dll", "winsta.dll", "mswsock.dll",
    "ntdsapi.dll", "ncrypt.dll", "shcore.dll", "dwrite.dll", "cryptsp.dll",
    "rsaenh.dll", "msvcp_win.dll", "wtsapi32.dll", "cscapi.dll", "mpr.dll",
    "credui.dll", "wlanapi.dll", "dhcpcsvc.dll", "dhcpcsvc6.dll",
}

FORBIDDEN_DLL_PATTERNS = [
    r"^libgcc", r"^libstdc\+\+", r"^libwinpthread", r"^libssp", r"^libgomp",
    r"^libatomic", r"^libquadmath", r"^msys-", r"^cygwin", r"^libiconv",
    r"^libz", r"^zlib", r"^libx264", r"^libdav1d", r"^libvpl", r"^libmfx", r"^libav",
    r"^libsw", r"^libssl", r"^libcrypto", r"^libbz2", r"^liblzma",
]


def run(cmd, *, cwd=None, timeout=240, input_bytes=None):
    kwargs = {
        "cwd": str(cwd) if cwd else None,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "timeout": timeout,
    }
    if input_bytes is not None:
        kwargs["input"] = input_bytes
    if CREATE_NO_WINDOW:
        kwargs["creationflags"] = CREATE_NO_WINDOW
    try:
        p = subprocess.run([str(c) for c in cmd], **kwargs)
    except subprocess.TimeoutExpired:
        return 124, "", f"timeout after {timeout}s"
    except OSError as exc:
        return 127, "", f"OSError: {exc}"
    out = p.stdout.decode("utf-8", errors="replace") if isinstance(p.stdout, (bytes, bytearray)) else (p.stdout or "")
    err = p.stderr.decode("utf-8", errors="replace") if isinstance(p.stderr, (bytes, bytearray)) else (p.stderr or "")
    return p.returncode, out, err


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_kv(path: Path) -> dict:
    d = {}
    if not path.exists():
        return d
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            d[k.strip()] = v.strip()
    return d


# ----------------------------------------------------------------- parsers
def parse_codec_list(text: str, kind: str) -> set:
    names = set()
    started = False
    for line in text.splitlines():
        if line.strip().startswith("------"):
            started = True
            continue
        if not started:
            continue
        m = re.match(r"^\s*[VASDT][A-Z.]{5}\s+(\S+)", line)
        if m:
            names.add(m.group(1))
    return names


def parse_filters(text: str) -> set:
    names = set()
    started = False
    for line in text.splitlines():
        if line.strip().startswith("------"):
            started = True
            continue
        if not started:
            continue
        m = re.match(r"^\s*[T.][S.]\s+(\S+)\s+[VASN|]+->[VASN|]+", line)
        if m:
            names.add(m.group(1))
    return names


def parse_formats(text: str, kind: str) -> set:
    names = set()
    started = False
    for line in text.splitlines():
        if line.strip() == "---":
            started = True
            continue
        if not started:
            continue
        m = re.match(r"^\s*([D ])([E ])([d ])\s+(\S+)", line)
        if not m:
            continue
        if kind == "D" and m.group(1) != "D":
            continue
        if kind == "E" and m.group(2) != "E":
            continue
        names.add(m.group(4).split(",")[0])
    return names


def parse_devices(text: str) -> set:
    names = set()
    started = False
    for line in text.splitlines():
        if line.strip() == "---":
            started = True
            continue
        if not started:
            continue
        m = re.match(r"^\s*D\s+(\S+)", line)
        if m:
            names.add(m.group(1))
    return names


def parse_protocols(text: str) -> set:
    names = set()
    for line in text.splitlines():
        if line.startswith("  ") and not line.startswith("   "):
            n = line.strip()
            if n and not n.endswith(":"):
                names.add(n)
    return names


def parse_simple_list(text: str, header: str) -> set:
    names = set()
    started = False
    for line in text.splitlines():
        if header in line:
            started = True
            continue
        if not started:
            continue
        n = line.strip()
        if n:
            names.add(n)
    return names


# ---------------------------------------------------- configure-generated lists
def parse_generated(dist: Path):
    fb = dist / "ffbuild"
    res = {"unknown_filter_symbols": []}

    txt = (fb / "filter_list.c").read_text(encoding="utf-8", errors="replace")
    flt = set()
    for m in re.finditer(r"&ff_([A-Za-z0-9_]+),", txt):
        sym = m.group(1)
        if sym.startswith(("vf_", "af_", "vsrc_", "asrc_")):
            flt.add(sym.split("_", 1)[1])
        elif sym == "vsink_buffer":
            flt.add("buffersink")
        elif sym == "asink_abuffer":
            flt.add("abuffersink")
        elif sym.startswith(("vsink_", "asink_")):
            flt.add(sym.split("_", 1)[1])
        else:
            res["unknown_filter_symbols"].append(sym)
    res["filter"] = flt

    txt = (fb / "codec_list.c").read_text(encoding="utf-8", errors="replace")
    enc, dec = set(), set()
    for m in re.finditer(r"&ff_([A-Za-z0-9_]+)_(encoder|decoder),", txt):
        (enc if m.group(2) == "encoder" else dec).add(m.group(1))
    res["encoder"] = enc
    res["decoder"] = dec

    def one(file_name, suffix):
        t = (fb / file_name).read_text(encoding="utf-8", errors="replace")
        return {m.group(1) for m in re.finditer(r"&ff_([A-Za-z0-9_]+)_" + suffix + r",", t)}

    res["parser"] = one("parser_list.c", "parser")
    res["bsf"] = one("bsf_list.c", "bsf")
    res["demuxer"] = {strip_pcm(n) for n in one("demuxer_list.c", "demuxer")}
    res["muxer"] = {strip_pcm(n) for n in one("muxer_list.c", "muxer")}
    res["indev"] = one("indev_list.c", "demuxer")
    res["protocol"] = one("protocol_list.c", "protocol")
    return res


def strip_pcm(name: str) -> str:
    # Raw PCM demuxers/muxers use symbols ff_pcm_<fmt>_{demuxer,muxer} but expose
    # the runtime format name <fmt> (e.g. s16le); see libavformat/pcmdec.c PCMDEF.
    return name[4:] if name.startswith("pcm_") else name


def parse_config_defines(dist: Path) -> dict:
    defines = {}
    for fn in ("config.h", "config_components.h"):
        p = dist / "ffbuild" / fn
        if not p.exists():
            continue
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            s = line.strip()
            m = re.match(r"^#define\s+CONFIG_([A-Za-z0-9_]+)\s+(\S+)", s)
            if m:
                defines[m.group(1).lower()] = m.group(2)
                continue
            m = re.match(r"^#define\s+HAVE_([A-Za-z0-9_]+)\s+(\S+)", s)
            if m:
                defines["have_" + m.group(1).lower()] = m.group(2)
    return defines


# ----------------------------------------------------------------- checks
class Checks:
    def __init__(self):
        self.failures = []
        self.warnings = []
        self.items = []

    def add(self, ok, name, detail=""):
        self.items.append({"ok": bool(ok), "name": name, "detail": detail})
        if not ok:
            self.failures.append(f"{name}: {detail}")
        return bool(ok)

    def warn(self, name, detail=""):
        self.warnings.append(f"{name}: {detail}")
        self.items.append({"ok": True, "name": name, "detail": detail, "warning": True})

    @property
    def ok(self):
        return not self.failures


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", required=True)
    ap.add_argument("--dist", default=None)
    args = ap.parse_args()
    variant = args.variant
    pins, wl = plan.load()
    vp = plan.variant_plan(pins, wl, variant)
    dist = Path(args.dist).resolve() if args.dist else (ROOT / "dist" / variant)
    ffmpeg = dist / "ffmpeg.exe"
    ffprobe = dist / "ffprobe.exe"
    if not ffmpeg.exists() or not ffprobe.exists():
        print(f"ERROR: missing {ffmpeg} or {ffprobe}", file=sys.stderr)
        return 2

    (dist / "lists").mkdir(exist_ok=True)
    (dist / "nvenc-params").mkdir(exist_ok=True)
    chk = Checks()
    report = {
        "variant": variant,
        "role": vp["role"],
        "generated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "extra_version": vp["extra_version"],
        "with_amf": vp["amf"],
        "with_qsv": vp["qsv"],
    }

    # ---------------------------------------------------------- versions
    rc, out, err = run([ffmpeg, "-hide_banner", "-version"])
    ver_ff = (out + err).strip()
    (dist / "version-ffmpeg.txt").write_text(ver_ff + "\n", encoding="utf-8")
    first = ver_ff.splitlines()[0] if ver_ff else ""
    chk.add(rc == 0, "version.ffmpeg.rc", f"rc={rc}")
    chk.add("9.0.3" in first, "version.ffmpeg.ffmpeg", first)
    chk.add(vp["extra_version"] in first, "version.ffmpeg.extra_version", first)

    rc, out, err = run([ffprobe, "-hide_banner", "-version"])
    ver_fp = (out + err).strip()
    (dist / "version-ffprobe.txt").write_text(ver_fp + "\n", encoding="utf-8")
    first_p = ver_fp.splitlines()[0] if ver_fp else ""
    chk.add(rc == 0 and "9.0.3" in first_p and vp["extra_version"] in first_p,
            "version.ffprobe", first_p)
    report["version_ffmpeg"] = first
    report["version_ffprobe"] = first_p

    # ---------------------------------------------------------- license (-L)
    rc, out, err = run([ffmpeg, "-hide_banner", "-L"])
    lic = out + err
    (dist / "license.txt").write_text(lic, encoding="utf-8")
    chk.add(rc == 0, "license.rc", f"rc={rc}")
    chk.add("either version 2 of the License" in lic and "either version 3 of the License" not in lic,
            "license.gplv2_or_later", "expected GPLv2-or-later text (no version3)")

    # ---------------------------------------------------------- buildconf
    rc, out, err = run([ffmpeg, "-hide_banner", "-buildconf"])
    buildconf = out + err
    (dist / "buildconf.txt").write_text(buildconf, encoding="utf-8")
    tokens = []
    for ln in buildconf.splitlines():
        s = ln.strip()
        if not s or s.startswith("configuration:"):
            continue
        if "=" in s:
            opt, val = s.split("=", 1)
            if len(val) >= 2 and val[0] == "'" and val[-1] == "'":
                val = val[1:-1]
            s = opt + "=" + val
        tokens.append(s)
    tok_set = set(tokens)
    required_flags = [
        "--enable-gpl", "--enable-libx264", "--enable-libdav1d", "--disable-everything", "--disable-autodetect",
        "--enable-ffnvcodec", "--enable-nvenc", "--enable-d3d11va", "--enable-zlib",
        "--enable-swscale", "--enable-swresample", "--enable-indev=" + ",".join(vp["effective_whitelist"]["indev"]),
    ]
    if vp["amf"]:
        required_flags.append("--enable-amf")
    if vp["qsv"]:
        required_flags.append("--enable-libvpl")
    chk.add(rc == 0, "buildconf.rc", f"rc={rc}")
    for flag in required_flags:
        chk.add(flag in tok_set, f"buildconf.has({flag})", "missing")
    chk.add(not any(t == "--enable-version3" or t.startswith("--enable-version3=") for t in tokens),
            "buildconf.no_version3", "--enable-version3 must be absent")
    chk.add(not any(t == "--enable-nonfree" or t.startswith("--enable-nonfree=") for t in tokens),
            "buildconf.no_nonfree", "--enable-nonfree must be absent")

    eff = vp["effective_whitelist"]

    def enable_list_from_buildconf(option):
        vals = set()
        prefix = f"--enable-{option}="
        for t in tokens:
            if t.startswith(prefix):
                vals.update(x for x in t[len(prefix):].split(",") if x)
        return vals

    for opt, cat in (("filter", "filter"), ("encoder", "encoder"), ("decoder", "decoder"),
                     ("demuxer", "demuxer"), ("muxer", "muxer"), ("protocol", "protocol"),
                     ("parser", "parser"), ("bsf", "bsf")):
        got = enable_list_from_buildconf(opt)
        want = set(vp["effective_component_whitelist"][cat])
        chk.add(got == want, f"buildconf.{opt}_list_matches_whitelist",
                f"missing={sorted(want - got)} extra={sorted(got - want)}")

    # ---------------------------------------------------------- runtime lists
    raw = {}
    for name, flag in (("encoders", "-encoders"), ("decoders", "-decoders"), ("filters", "-filters"),
                       ("demuxers", "-demuxers"), ("muxers", "-muxers"), ("protocols", "-protocols"),
                       ("bsfs", "-bsfs"), ("hwaccels", "-hwaccels"), ("devices", "-devices")):
        rc, out, err = run([ffmpeg, "-hide_banner", flag])
        text = out + err
        raw[name] = text
        (dist / "lists" / f"{name}.txt").write_text(text, encoding="utf-8")
        chk.add(rc == 0, f"lists.{name}.rc", f"rc={rc}")

    runtime = {
        "encoder": parse_codec_list(raw["encoders"], "encoder"),
        "decoder": parse_codec_list(raw["decoders"], "decoder"),
        "filter": parse_filters(raw["filters"]),
        "demuxer": parse_formats(raw["demuxers"], "D"),
        "muxer": parse_formats(raw["muxers"], "E"),
        "protocol": parse_protocols(raw["protocols"]),
        "bsf": parse_simple_list(raw["bsfs"], "Bitstream filters:"),
        "hwaccel": parse_simple_list(raw["hwaccels"], "Hardware acceleration methods:"),
    }

    generated = parse_generated(dist)
    report["unknown_filter_symbols"] = generated.pop("unknown_filter_symbols", [])
    chk.add(not report["unknown_filter_symbols"], "generated.unknown_filter_symbols",
            str(report["unknown_filter_symbols"]))

    # runtime vs configure-generated cross-check.
    # `ffmpeg -demuxers` also lists input devices (indev_list), so subtract those.
    for cat in ("encoder", "decoder", "filter", "demuxer", "muxer", "protocol", "bsf"):
        a, b = runtime[cat], generated[cat]
        if cat == "demuxer":
            a = a - generated["indev"]
        chk.add(a == b, f"crosscheck.runtime_vs_generated.{cat}",
                f"only_runtime={sorted(a - b)} only_generated={sorted(b - a)}")

    # ------------------------------------------ required capabilities (P0-1)
    req_caps = plan.required_capabilities(wl, vp["amf"], vp["qsv"])
    cap_results = {}
    for cat, names in sorted(req_caps.items()):
        cap_results[cat] = {}
        for name in names:
            configured = name in generated[cat]
            in_runtime = name in runtime[cat]
            cap_results[cat][name] = {"configured": configured, "runtime": in_runtime}
            chk.add(configured and in_runtime, f"capability.{cat}.{name}",
                    f"configured={configured} runtime={in_runtime}")
    report["required_capabilities"] = cap_results

    # ---------------------------------------------------------- whitelist diff
    expected_hwaccel = set(eff.get("hwaccel", []))
    if vp["amf"]:
        expected_hwaccel.add("amf")
    if vp["qsv"]:
        expected_hwaccel.add("qsv")

    cats = ["indev", "filter", "encoder", "decoder", "demuxer", "muxer", "protocol", "parser", "bsf"]
    diff = {}
    diff_lines = [f"# whitelist diff for {variant} ({vp['role']})", ""]
    all_missing = []
    all_unexpected = []
    for cat in cats:
        want = set(eff.get(cat, []))
        actual = generated[cat]
        missing = sorted(want - actual)
        extras = sorted(actual - want)
        exp_extra = wl.get("transitive_expected", {}).get(cat, {})
        unexpected = sorted(e for e in extras if e not in exp_extra)
        unused = sorted(e for e in exp_extra if e not in extras)
        diff[cat] = {
            "whitelist_count": len(want),
            "actual_count": len(actual),
            "missing": missing,
            "extras_expected": {e: exp_extra[e] for e in extras if e in exp_extra},
            "extras_unexpected": unexpected,
            "expected_but_absent": unused,
        }
        all_missing += [f"{cat}:{m}" for m in missing]
        all_unexpected += [f"{cat}:{u}" for u in unexpected]
        chk.add(not missing, f"whitelist.{cat}.missing", str(missing))
        chk.add(not unexpected, f"whitelist.{cat}.unexpected_extras", str(unexpected))
        if unused:
            chk.warn(f"whitelist.{cat}.expected_extras_absent", str(unused))
        diff_lines.append(f"[{cat}] whitelist={len(want)} actual={len(actual)} missing={missing} "
                          f"extras_expected={sorted(e for e in extras if e in exp_extra)} "
                          f"extras_unexpected={unexpected}")

    # hwaccels
    hw_extras_expected = wl.get("transitive_expected", {}).get("hwaccel", {})
    hw_missing = sorted(expected_hwaccel - runtime["hwaccel"])
    hw_extras = sorted(runtime["hwaccel"] - expected_hwaccel)
    hw_unexpected = sorted(e for e in hw_extras if e not in hw_extras_expected)
    chk.add(not hw_missing, "whitelist.hwaccel.missing", str(hw_missing))
    chk.add(not hw_unexpected, "whitelist.hwaccel.unexpected_extras", str(hw_unexpected))
    diff["hwaccel"] = {
        "expected": sorted(expected_hwaccel),
        "actual": sorted(runtime["hwaccel"]),
        "missing": hw_missing,
        "extras_expected": {e: hw_extras_expected[e] for e in hw_extras if e in hw_extras_expected},
        "extras_unexpected": hw_unexpected,
    }
    diff_lines.append(f"[hwaccel] expected={sorted(expected_hwaccel)} actual={sorted(runtime['hwaccel'])} "
                      f"missing={hw_missing} extras_unexpected={hw_unexpected}")

    # devices evidence (gdigrab should be listed by -devices)
    dev_names = parse_devices(raw["devices"])
    chk.add("gdigrab" in dev_names, "lists.devices.gdigrab", f"-devices output missing gdigrab: {sorted(dev_names)}")
    diff_lines.append(f"[devices] {sorted(dev_names)}")
    (dist / "whitelist-diff.txt").write_text("\n".join(diff_lines) + "\n", encoding="utf-8")
    report["whitelist_diff"] = diff
    report["all_missing"] = all_missing
    report["all_unexpected"] = all_unexpected

    # ---------------------------------------------------------- features
    defines = parse_config_defines(dist)
    fa = wl["feature_assertions"]
    req = list(fa["always"])
    forb = list(wl.get("forbidden_features", []))
    if vp["amf"]:
        req += fa.get("amf", [])
    else:
        forb += fa.get("not_amf", [])
    if vp["qsv"]:
        req += fa.get("qsv", []) + ["qsvenc", "qsvvpp"]
    else:
        forb += fa.get("not_qsv", [])
    feat_results = {"required": {}, "forbidden": {}, "enabled": sorted(k for k, v in defines.items() if v == "1")}
    for f in req:
        ok = defines.get(f) == "1"
        feat_results["required"][f] = defines.get(f)
        chk.add(ok, f"feature.required.{f}", f"CONFIG_{f.upper()}={defines.get(f)}")
    for f in forb:
        bad = defines.get(f) == "1"
        feat_results["forbidden"][f] = defines.get(f)
        chk.add(not bad, f"feature.forbidden.{f}", f"CONFIG_{f.upper()} must not be 1")
    feat_results["have"] = {}
    for h in wl.get("have_assertions", []):
        val = defines.get("have_" + h)
        feat_results["have"][h] = val
        chk.add(val == "1", f"have.{h}", f"HAVE_{h.upper()}={val}")
    report["features"] = feat_results

    # ---------------------------------------------------------- DLLs + strip
    def check_dlls(exe_name):
        p = dist / f"dlls-{exe_name.replace('.exe', '')}.txt"
        if not p.exists():
            chk.add(False, f"dlls.{exe_name}.list", f"missing {p.name}")
            return []
        dlls = [ln.strip() for ln in p.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
        bad = []
        for d in dlls:
            low = d.lower()
            if any(re.search(pat, low) for pat in FORBIDDEN_DLL_PATTERNS):
                bad.append(d)
                continue
            if low.startswith(("api-ms-win-", "ext-ms-win-")):
                continue
            if low not in ALLOWED_SYSTEM_DLLS:
                bad.append(d)
        chk.add(not bad, f"dlls.{exe_name}.only_windows_system", f"unexpected imports: {bad}")
        return dlls

    dlls_ff = check_dlls("ffmpeg.exe")
    dlls_fp = check_dlls("ffprobe.exe")
    report["dlls"] = {"ffmpeg.exe": dlls_ff, "ffprobe.exe": dlls_fp}

    for exe_name in ("ffmpeg.exe", "ffprobe.exe"):
        sp = dist / f"sections-{exe_name.replace('.exe', '')}.txt"
        if not sp.exists():
            chk.add(False, f"strip.{exe_name}", "missing sections file")
            continue
        sec_text = sp.read_text(encoding="utf-8", errors="replace")
        debug_secs = [ln.strip() for ln in sec_text.splitlines() if re.match(r"^\s*\d+\s+\.debug", ln)]
        chk.add(not debug_secs, f"strip.{exe_name}.no_debug_sections", str(debug_secs))

    # ---------------------------------------------------------- driver floor
    nv = vp["nvenc"]
    floor = nv["driver_floor_windows"]
    other_floors = sorted(({s["driver_floor_windows"] for s in pins["sources"].values()
                            if isinstance(s, dict) and "driver_floor_windows" in s}
                           | {"610.00", "570.0", "551.76"}) - {floor})
    info = parse_kv(dist / "nvenc-header-check.txt")
    floor_lines = [f"variant={variant}", f"nvenc_tag={nv['tag']}", f"nvenc_commit={nv['commit']}",
                   f"expected_api={nv['nvenc_api']}", f"expected_pc_version={nv['ffnvcodec_pc_version']}",
                   f"expected_driver_floor={floor}", f"other_floors_must_be_absent={other_floors}"]
    chk.add(info.get("tag") == nv["tag"], "driver_floor.header.tag", str(info))
    chk.add(info.get("commit") == nv["commit"], "driver_floor.header.commit", str(info))
    chk.add(info.get("ffnvcodec_pc_version") == nv["ffnvcodec_pc_version"],
            "driver_floor.header.ffnvcodec_pc_version", str(info))
    chk.add(info.get("nvenc_api") == nv["nvenc_api"], "driver_floor.header.nvenc_api", str(info))
    chk.add(info.get("driver_floor") == floor, "driver_floor.header.driver_floor", str(info))
    floor_lines.append(f"header_check={json.dumps(info, sort_keys=True)}")

    fmt = b"The minimum required Nvidia driver for nvenc is %s or newer"
    own = floor.encode() + b"\x00"
    for exe_name in ("ffmpeg.exe", "ffprobe.exe"):
        data = (dist / exe_name).read_bytes()
        has_fmt = fmt in data
        has_own = own in data
        chk.add(has_fmt, f"driver_floor.{exe_name}.requirement_format_string", "not found in binary")
        chk.add(has_own, f"driver_floor.{exe_name}.own_floor_string", f"{floor!r}+NUL not found in binary")
        for of in other_floors:
            absent = (of.encode() + b"\x00") not in data
            chk.add(absent, f"driver_floor.{exe_name}.other_floor_absent({of})", f"{of!r}+NUL unexpectedly present")
        floor_lines.append(f"{exe_name}: format_string={has_fmt} own_floor({floor})={has_own} "
                           f"other_floors_absent={all((of.encode() + b'\x00') not in data for of in other_floors)}")
    (dist / "driver-floor.txt").write_text("\n".join(floor_lines) + "\n", encoding="utf-8")
    report["driver_floor"] = {"expected": floor, "other_floors_checked": other_floors, "header": info}

    # ---------------------------------------------------------- encoder/filter registration
    nvenc_codecs = ["h264_nvenc", "hevc_nvenc", "av1_nvenc"]
    nvenc_params = {}
    for codec in nvenc_codecs:
        rc, out, err = run([ffmpeg, "-hide_banner", "-h", f"encoder={codec}"])
        text = (out + err).replace("\r\n", "\n")
        (dist / "nvenc-params" / f"{codec}.txt").write_text(text, encoding="utf-8")
        ok = rc == 0 and re.search(rf"^Encoder {re.escape(codec)}\b", text, re.M) is not None
        chk.add(ok, f"nvenc_params.{codec}", f"rc={rc}")
        nvenc_params[codec] = {"rc": rc, "lines": len(text.splitlines()),
                               "options": len(re.findall(r"^\s+-", text, re.M))}
    report["nvenc_params"] = nvenc_params

    for enc in sorted(eff["encoder"]):
        rc, out, err = run([ffmpeg, "-hide_banner", "-h", f"encoder={enc}"])
        text = out + err
        ok = rc == 0 and re.search(rf"^Encoder {re.escape(enc)}\b", text, re.M) is not None
        chk.add(ok, f"help.encoder.{enc}", f"rc={rc}")
    for flt in sorted(eff["filter"]):
        rc, out, err = run([ffmpeg, "-hide_banner", "-h", f"filter={flt}"])
        text = out + err
        ok = rc == 0 and re.search(rf"^Filter {re.escape(flt)}\b", text, re.M) is not None
        chk.add(ok, f"help.filter.{flt}", f"rc={rc}")

    # ---------------------------------------------------------- smoke tests
    smoke_dir = dist / "smoke"
    if smoke_dir.exists():
        shutil.rmtree(smoke_dir)
    smoke_dir.mkdir(parents=True)
    smoke_results = []
    smoke_lines = [f"# smoke tests for {variant}", ""]

    def smoke(name, cmd, *, input_bytes=None, timeout=180, cwd=smoke_dir):
        rc, out, err = run(cmd, cwd=cwd, input_bytes=input_bytes, timeout=timeout)
        tail = (out + err).strip()
        if len(tail) > 1500:
            tail = tail[-1500:]
        ok = rc == 0
        smoke_results.append({"name": name, "ok": ok, "rc": rc,
                              "cmd": [str(c) for c in cmd], "output_tail": tail})
        smoke_lines.append(f"[{'PASS' if ok else 'FAIL'}] {name} rc={rc}")
        if not ok:
            smoke_lines.append("  cmd: " + " ".join(str(c) for c in cmd))
            smoke_lines.append("  out: " + tail.replace("\n", "\n       "))
        chk.add(ok, f"smoke.{name}", f"rc={rc}: {tail[-300:]}")
        return ok, out, err

    graph = ("testsrc2=size=640x360:rate=30:duration=1.2[out0];"
             "sine=frequency=1000:sample_rate=48000:duration=1.2,pan=stereo|c0=c0|c1=c0[out1]")
    vf = ("scale=1280:720:in_range=full:out_color_matrix=bt709:out_range=tv:flags=lanczos,"
          "format=yuv420p,"
          "setparams=color_primaries=bt709:color_trc=bt709:colorspace=bt709:range=tv,"
          "fps=30")
    ok, _, _ = smoke("record_ts_libx264_aac", [
        ffmpeg, "-hide_banner", "-loglevel", "warning", "-y",
        "-f", "lavfi", "-i", graph,
        "-map", "0:v", "-map", "0:a",
        "-vf", vf,
        "-c:v", "libx264", "-crf", "23", "-maxrate", "8M", "-bufsize", "16M",
        "-preset", "ultrafast", "-g", "60", "-keyint_min", "60", "-sc_threshold", "0",
        "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_primaries", "bt709",
        "-color_trc", "bt709", "-color_range", "tv", "-fps_mode", "cfr",
        "-c:a", "aac", "-b:a", "192k", "-af", "aresample=async=1000:first_pts=0",
        "-f", "mpegts", "smoke.ts",
    ])
    smoke_ts = smoke_dir / "smoke.ts"
    if ok:
        chk.add(smoke_ts.exists() and smoke_ts.stat().st_size > 10000, "smoke.record_ts.output_size",
                f"size={smoke_ts.stat().st_size if smoke_ts.exists() else 'missing'}")

    def ffprobe_json(name, media_path):
        rc, out, err = run([ffprobe, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(media_path)])
        ok = rc == 0
        data = None
        if ok:
            try:
                data = json.loads(out)
            except Exception as exc:  # noqa: BLE001
                ok = False
                err = f"json parse error: {exc}\n{out[:500]}"
        smoke_results.append({"name": name, "ok": ok, "rc": rc, "output_tail": (out + err)[-800:]})
        smoke_lines.append(f"[{'PASS' if ok else 'FAIL'}] {name} rc={rc}")
        chk.add(ok, f"smoke.{name}", f"rc={rc}: {(out + err)[-300:]}")
        return data

    if smoke_ts.exists():
        data = ffprobe_json("ffprobe_ts", smoke_ts)
        if data:
            codecs = {s.get("codec_type"): s.get("codec_name") for s in data.get("streams", [])}
            chk.add(codecs.get("video") == "h264", "smoke.ffprobe_ts.video_h264", str(codecs))
            chk.add(codecs.get("audio") == "aac", "smoke.ffprobe_ts.audio_aac", str(codecs))
            dur = float(data.get("format", {}).get("duration", 0) or 0)
            chk.add(dur > 0.5, "smoke.ffprobe_ts.duration", f"duration={dur}")

    seg_graph = ("testsrc2=size=320x180:rate=30:duration=1.5[out0];"
                 "sine=frequency=1000:sample_rate=48000:duration=1.5,pan=stereo|c0=c0|c1=c0[out1]")
    ok_seg, _, _ = smoke("segment_muxer", [
        ffmpeg, "-hide_banner", "-loglevel", "warning", "-y",
        "-f", "lavfi", "-i", seg_graph,
        "-map", "0:v", "-map", "0:a",
        "-c:v", "libx264", "-preset", "ultrafast", "-g", "15", "-keyint_min", "15",
        "-sc_threshold", "0", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "128k",
        "-f", "segment", "-segment_time", "0.5", "-segment_format", "mpegts",
        "-reset_timestamps", "0", "-segment_list", "segments.csv",
        "-segment_list_type", "csv", "seg_%03d.ts",
    ])
    seg_files = sorted(smoke_dir.glob("seg_*.ts"))
    if ok_seg:
        chk.add(len(seg_files) >= 2, "smoke.segment_muxer.segments", f"files={[p.name for p in seg_files]}")
        csv_ok = (smoke_dir / "segments.csv").exists() and len((smoke_dir / "segments.csv").read_text(
            encoding="utf-8", errors="replace").strip().splitlines()) >= 2
        chk.add(csv_ok, "smoke.segment_muxer.csv", "segments.csv missing or too short")

    if seg_files:
        list_txt = "\n".join(f"file '{p.name}'" for p in seg_files) + "\n"
        (smoke_dir / "concat.txt").write_text(list_txt, encoding="utf-8")
        ok_cat, _, _ = smoke("concat_demuxer_copy_mp4", [
            ffmpeg, "-hide_banner", "-loglevel", "warning", "-y",
            "-f", "concat", "-safe", "0", "-i", "concat.txt",
            "-c", "copy", "-bsf:a", "aac_adtstoasc",
            "-movflags", "+faststart", "smoke_concat.mp4",
        ])
        if ok_cat:
            data = ffprobe_json("ffprobe_concat_mp4", smoke_dir / "smoke_concat.mp4")
            if data:
                codecs = {s.get("codec_type"): s.get("codec_name") for s in data.get("streams", [])}
                chk.add(codecs.get("video") == "h264", "smoke.ffprobe_concat_mp4.video_h264", str(codecs))
                chk.add(codecs.get("audio") == "aac", "smoke.ffprobe_concat_mp4.audio_aac", str(codecs))

    if smoke_ts.exists():
        if ffprobe.exists():
            cmd = [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_frames",
                   "-read_intervals", "%+#1", "-of", "json", str(smoke_ts)]
            rc, out, err = run(cmd)
            ok = rc == 0
            frames = []
            if ok:
                try:
                    frames = json.loads(out).get("frames", [])
                except Exception as exc:  # noqa: BLE001
                    ok = False
                    err = f"json parse error: {exc}\n{out[:500]}"
            ok = ok and len(frames) >= 1
            tail = (out + err)[-800:]
            smoke_results.append({"name": "ffprobe_show_frames_v_decode", "ok": ok, "rc": rc,
                                  "cmd": [str(c) for c in cmd], "frames": len(frames),
                                  "output_tail": tail})
            smoke_lines.append(f"[{'PASS' if ok else 'FAIL'}] ffprobe_show_frames_v_decode rc={rc} frames={len(frames)}")
            if not ok:
                smoke_lines.append("  cmd: " + " ".join(str(c) for c in cmd))
                smoke_lines.append("  out: " + tail.replace("\n", "\n       "))
            chk.add(ok, "smoke.ffprobe_show_frames_v_decode",
                    f"rc={rc} frames={len(frames)}: {(out + err)[-300:]}")
        else:
            reason = "ffprobe.exe not present in this variant's dist directory"
            smoke_results.append({"name": "ffprobe_show_frames_v_decode", "ok": None,
                                  "skipped": True, "reason": reason})
            smoke_lines.append(f"[SKIP] ffprobe_show_frames_v_decode: {reason}")
    else:
        reason = "smoke.ts not produced (record_ts_libx264_aac failed); cannot run show_frames smoke"
        smoke_results.append({"name": "ffprobe_show_frames_v_decode", "ok": None,
                              "skipped": True, "reason": reason})
        smoke_lines.append(f"[SKIP] ffprobe_show_frames_v_decode: {reason}")

    if smoke_ts.exists():
        ts_bytes = smoke_ts.read_bytes()
        ok_pipe, _, _ = smoke("remux_ts_pipe_mp4", [
            ffmpeg, "-hide_banner", "-loglevel", "warning", "-y",
            "-f", "mpegts", "-i", "pipe:0",
            "-c", "copy", "-avoid_negative_ts", "make_zero", "-movflags", "+faststart",
            "smoke_remux.mp4",
        ], input_bytes=ts_bytes)
        if ok_pipe:
            data = ffprobe_json("ffprobe_remux_mp4", smoke_dir / "smoke_remux.mp4")
            if data:
                codecs = {s.get("codec_type"): s.get("codec_name") for s in data.get("streams", [])}
                chk.add(codecs.get("video") == "h264", "smoke.ffprobe_remux_mp4.video_h264", str(codecs))
                chk.add(codecs.get("audio") == "aac", "smoke.ffprobe_remux_mp4.audio_aac", str(codecs))

    smoke("null_muxer_default_wrapped_avframe", [
        ffmpeg, "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1",
        "-f", "null", "-",
    ])
    smoke("probe_libx264_like_encoder_probe", [
        ffmpeg, "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.1",
        "-c:v", "libx264", "-f", "null", "-",
    ])
    smoke("s16le_pipe_aac_aresample", [
        ffmpeg, "-hide_banner", "-loglevel", "error",
        "-f", "s16le", "-ar", "48000", "-ac", "2", "-i", "pipe:0",
        "-af", "aresample=async=1000:first_pts=0", "-c:a", "aac", "-f", "null", "-",
    ], input_bytes=b"\x00\x00" * (48000 * 2 // 5))

    # png encoder + image2pipe muxer: ClipBeat trim dialog preview frame extraction
    png_cmd = [
        ffmpeg, "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "testsrc2=size=64x36:rate=1:duration=1",
        "-frames:v", "1", "-c:v", "png", "-f", "image2pipe", "pipe:1",
    ]
    png_kwargs = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE, "timeout": 120}
    if CREATE_NO_WINDOW:
        png_kwargs["creationflags"] = CREATE_NO_WINDOW
    try:
        png_proc = subprocess.run([str(c) for c in png_cmd], **png_kwargs)
        png_out, png_err, png_rc = png_proc.stdout or b"", png_proc.stderr or b"", png_proc.returncode
    except subprocess.TimeoutExpired:
        png_out, png_err, png_rc = b"", b"timeout after 120s", 124
    except OSError as exc:
        png_out, png_err, png_rc = b"", f"OSError: {exc}".encode(), 127
    png_magic = b"\x89PNG\r\n\x1a\n"
    png_ok = png_rc == 0 and png_out.startswith(png_magic) and len(png_out) > len(png_magic)
    png_tail = png_err.decode("utf-8", errors="replace")[-300:]
    smoke_results.append({"name": "png_image2pipe_preview_frame", "ok": png_ok, "rc": png_rc,
                          "cmd": [str(c) for c in png_cmd], "stdout_bytes": len(png_out),
                          "png_signature": png_out.startswith(png_magic), "output_tail": png_tail})
    smoke_lines.append(f"[{'PASS' if png_ok else 'FAIL'}] png_image2pipe_preview_frame rc={png_rc} "
                       f"stdout_bytes={len(png_out)} png_signature={png_out.startswith(png_magic)}")
    if not png_ok:
        smoke_lines.append("  cmd: " + " ".join(str(c) for c in png_cmd))
        smoke_lines.append("  out: " + png_tail.replace("\n", "\n       "))
    chk.add(png_ok, "smoke.png_image2pipe_preview_frame",
            f"rc={png_rc} stdout_bytes={len(png_out)}: {png_tail}")

    # rawvideo demuxer: ClipBeat WGC helper feeds raw frames over a named pipe (WO-4B)
    rv_w, rv_h, rv_frames = 64, 36, 3
    rv_frame = bytes((i * 7) & 0xFF for i in range(rv_w * rv_h * 3 // 2))
    smoke("rawvideo_pipe_nv12_null", [
        ffmpeg, "-hide_banner", "-loglevel", "error",
        "-f", "rawvideo", "-pixel_format", "nv12", "-video_size", f"{rv_w}x{rv_h}", "-framerate", "30",
        "-i", "pipe:0",
        "-frames:v", str(rv_frames), "-f", "null", "-",
    ], input_bytes=rv_frame * rv_frames)

    # pad + setsar: ClipBeat cross-size epoch normalization black bars / square pixels (WO-5)
    smoke("pad_setsar_normalize_canvas", [
        ffmpeg, "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "testsrc2=size=64x36:rate=10:duration=0.3",
        "-vf", "scale=64:64:force_original_aspect_ratio=decrease,pad=64:64:(ow-iw)/2:(oh-ih)/2:black,setsar=1",
        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-f", "null", "-",
    ])

    (dist / "smoke.txt").write_text("\n".join(smoke_lines) + "\n", encoding="utf-8")
    report["smoke"] = smoke_results

    # ---------------------------------------------------------- sizes/hashes
    report["binaries"] = {}
    for exe_name in ("ffmpeg.exe", "ffprobe.exe"):
        p = dist / exe_name
        report["binaries"][exe_name] = {"size": p.stat().st_size, "sha256": sha256_file(p)}

    report["checks"] = chk.items
    report["failures"] = chk.failures
    report["warnings"] = chk.warnings
    report["overall_pass"] = chk.ok
    (dist / "selfcheck.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    lines = [f"selfcheck {variant} ({vp['role']}): {'PASS' if chk.ok else 'FAIL'}",
             f"  failures={len(chk.failures)} warnings={len(chk.warnings)}",
             f"  ffmpeg.exe  {report['binaries']['ffmpeg.exe']['size']} bytes  {report['binaries']['ffmpeg.exe']['sha256']}",
             f"  ffprobe.exe {report['binaries']['ffprobe.exe']['size']} bytes  {report['binaries']['ffprobe.exe']['sha256']}"]
    for f in chk.failures:
        lines.append("  FAIL: " + f)
    for w in chk.warnings:
        lines.append("  WARN: " + w)
    (dist / "selfcheck.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))

    if not chk.ok:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
