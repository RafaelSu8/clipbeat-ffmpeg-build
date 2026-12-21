#!/usr/bin/env python3
"""Emit build matrix / shell parameters from pins.json + whitelist.json.

This file is the single bridge between the pinned manifest and the CI pipeline:
  * plan.py --matrix          -> GitHub Actions step outputs (matrix=..., release_tag=...)
  * plan.py --shell VARIANT   -> KEY='value' lines consumed by scripts/build.sh
  * plan.py --json VARIANT    -> JSON description of one variant
"""
from __future__ import annotations

import argparse
import json
import shlex
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def load():
    pins = json.loads((ROOT / "pins.json").read_text(encoding="utf-8"))
    wl = json.loads((ROOT / "whitelist.json").read_text(encoding="utf-8"))
    return pins, wl


def condition_met(cond, amf, qsv):
    if cond in (None, "always"):
        return True
    if cond == "amf":
        return amf
    if cond == "qsv":
        return qsv
    if cond == "amf_qsv":
        return amf or qsv
    raise ValueError(f"unknown 'when' condition: {cond!r}")


def effective_whitelist(wl, amf, qsv):
    alias = wl.get("filter_aliases", {})
    eff = {}
    scoped = wl.get("brief_vendor_scoped", {})
    dropped = set()
    for vendor, enabled in (("amf", amf), ("qsv", qsv)):
        if not enabled:
            for cat, names in scoped.get(vendor, {}).items():
                dropped.update((cat, n) for n in names)
    for cat, names in wl["brief_whitelist"].items():
        mapped = []
        for n in names:
            if (cat, n) in dropped:
                continue
            m = alias.get(n, n) if cat == "filter" else n
            if m not in mapped:
                mapped.append(m)
        eff[cat] = mapped
    for add in wl["additions"]:
        if not condition_met(add.get("when", "always"), amf, qsv):
            continue
        cat = add["category"]
        name = add["name"]
        m = alias.get(name, name) if cat == "filter" else name
        if m not in eff.setdefault(cat, []):
            eff[cat].append(m)
    return eff


def required_capabilities(wl, amf=False, qsv=False):
    """Components flagged required_capability in wl['additions'] grouped by category."""
    caps = {}
    for add in wl.get("additions", []):
        if not add.get("required_capability"):
            continue
        if not condition_met(add.get("when", "always"), amf, qsv):
            continue
        cat = add["category"]
        caps.setdefault(cat, [])
        if add["name"] not in caps[cat]:
            caps[cat].append(add["name"])
    return caps


def effective_component_whitelist(wl, eff):
    """Map runtime names (whitelist diff names) to configure component names."""
    aliases = wl.get("component_aliases", {})
    comp = {}
    for cat, names in eff.items():
        amap = aliases.get(cat, {})
        out = []
        for n in names:
            m = amap.get(n, n)
            if m not in out:
                out.append(m)
        comp[cat] = out
    return comp


def variant_plan(pins, wl, name):
    if name not in pins["variants"]:
        raise SystemExit(f"unknown variant {name!r}; known: {', '.join(pins['variants'])}")
    v = pins["variants"][name]
    src = pins["sources"]
    nv = src[v["nvenc_source"]]
    amf = bool(v["amf"])
    qsv = bool(v["qsv"])
    eff = effective_whitelist(wl, amf, qsv)
    comp_eff = effective_component_whitelist(wl, eff)
    return {
        "variant": name,
        "role": v["role"],
        "description": v["description"],
        "extra_version": v["extra_version"],
        "amf": amf,
        "qsv": qsv,
        "nvenc": nv,
        "nvenc_tag": nv["tag"],
        "nvenc_commit": nv["commit"],
        "nvenc_url": nv["url"],
        "nvenc_sha256": nv["sha256"],
        "nvenc_pc_version": nv["ffnvcodec_pc_version"],
        "nvenc_api": nv["nvenc_api"],
        "driver_floor": nv["driver_floor_windows"],
        "effective_whitelist": eff,
        "effective_component_whitelist": comp_eff,
    }


def cmd_matrix(pins, wl):
    include = []
    for name in pins["variants"]:
        p = variant_plan(pins, wl, name)
        include.append({
            "variant": p["variant"],
            "role": p["role"],
            "amf": "1" if p["amf"] else "0",
            "qsv": "1" if p["qsv"] else "0",
            "nvenc_tag": p["nvenc_tag"],
            "driver_floor": p["driver_floor"],
            "extra_version": p["extra_version"],
        })
    print("matrix=" + json.dumps({"include": include}, separators=(",", ":")))
    print("release_tag=" + pins["release"]["tag"])


def cmd_shell(pins, wl, name):
    p = variant_plan(pins, wl, name)
    src = pins["sources"]
    comp = p["effective_component_whitelist"]
    values = {
        "VARIANT": p["variant"],
        "ROLE": p["role"],
        "EXTRA_VERSION": p["extra_version"],
        "DRIVER_FLOOR": p["driver_floor"],
        "NVENC_TAG": p["nvenc_tag"],
        "NVENC_COMMIT": p["nvenc_commit"],
        "NVENC_URL": p["nvenc_url"],
        "NVENC_SHA256": p["nvenc_sha256"],
        "NVENC_PC_VERSION": p["nvenc_pc_version"],
        "NVENC_API": p["nvenc_api"],
        "FFMPEG_TAG": src["ffmpeg"]["tag"],
        "FFMPEG_COMMIT": src["ffmpeg"]["commit"],
        "FFMPEG_URL": src["ffmpeg"]["url"],
        "FFMPEG_SHA256": src["ffmpeg"]["sha256"],
        "X264_COMMIT": src["x264"]["commit"],
        "X264_URL": src["x264"]["url"],
        "X264_SHA256": src["x264"]["sha256"],
        "ZLIB_COMMIT": src["zlib"]["commit"],
        "ZLIB_URL": src["zlib"]["url"],
        "ZLIB_SHA256": src["zlib"]["sha256"],
        "DAV1D_TAG": src["dav1d"]["tag"],
        "DAV1D_COMMIT": src["dav1d"]["commit"],
        "DAV1D_URL": src["dav1d"]["url"],
        "DAV1D_SHA256": src["dav1d"]["sha256"],
        "WITH_AMF": "1" if p["amf"] else "0",
        "WITH_QSV": "1" if p["qsv"] else "0",
        "AMF_COMMIT": src["amf_headers"]["commit"],
        "AMF_VERSION": src["amf_headers"]["version"],
        "AMF_REPO": src["amf_headers"]["repo"],
        "AMF_SPARSE_PATH": src["amf_headers"]["sparse_path"],
        "LIBVPL_COMMIT": src["libvpl"]["commit"],
        "LIBVPL_VERSION": src["libvpl"]["version"],
        "LIBVPL_URL": src["libvpl"]["url"],
        "LIBVPL_SHA256": src["libvpl"]["sha256"],
        "ENABLE_INDEVS": ",".join(comp["indev"]),
        "ENABLE_FILTERS": ",".join(comp["filter"]),
        "ENABLE_ENCODERS": ",".join(comp["encoder"]),
        "ENABLE_DECODERS": ",".join(comp["decoder"]),
        "ENABLE_DEMUXERS": ",".join(comp["demuxer"]),
        "ENABLE_MUXERS": ",".join(comp["muxer"]),
        "ENABLE_PROTOCOLS": ",".join(comp["protocol"]),
        "ENABLE_PARSERS": ",".join(comp["parser"]),
        "ENABLE_BSFS": ",".join(comp["bsf"]),
    }
    for k, v in values.items():
        print(f"{k}={shlex.quote(str(v))}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--matrix", action="store_true")
    ap.add_argument("--shell", metavar="VARIANT")
    ap.add_argument("--json", metavar="VARIANT")
    args = ap.parse_args()
    pins, wl = load()
    if args.matrix:
        cmd_matrix(pins, wl)
    elif args.shell:
        cmd_shell(pins, wl, args.shell)
    elif args.json:
        print(json.dumps(variant_plan(pins, wl, args.json), indent=2, ensure_ascii=False))
    else:
        ap.error("one of --matrix/--shell/--json is required")


if __name__ == "__main__":
    main()
