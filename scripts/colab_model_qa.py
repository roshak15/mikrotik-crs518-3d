#!/usr/bin/env python3
"""
Independent Model & Media QA Audit for MikroTik CRS518-16XS-2XQ-RM.
Runs Blender geometry/AABB audit, Khronos gltf_validator, and ffprobe verification
exclusively on the Google Colab GPU worker via /home/antigravity/blender-studio/blender_client.py
(zero hardcoded URLs or tokens).

Outputs compact QA report to: tests/model_test_results.json
"""

from __future__ import annotations

import base64
import hashlib
import json
import struct
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, "/home/antigravity/blender-studio")
from blender_client import BlenderWorkerClient  # noqa: E402

PROJECT_DIR = Path("/home/antigravity/mikrotik-crs518-3d")
SPEC_PATH = PROJECT_DIR / "docs" / "spec.json"
ASSETS_DIR = PROJECT_DIR / "assets"
GLB_PATH = ASSETS_DIR / "mikrotik_crs518_16xs_2xq.glb"
MP4_PATH = ASSETS_DIR / "turntable_360.mp4"
REPORT_PATH = PROJECT_DIR / "tests" / "model_test_results.json"
WORK_DIR = Path("/tmp/blender-renders/mikrotik-crs518-3d/qa_model")
SESSION_ID = "mikrotik_crs518_qa_model"

EXPECTED_WEBPS = [
    "render_assembled_front.webp",
    "render_exploded_teardown.webp",
    "render_rear_hotswap.webp",
    "render_pcb_asic_closeup.webp",
]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _check_mp4_faststart(mp4_path: Path) -> dict[str, Any]:
    """Parse top-level ISO BMFF atoms to verify moov precedes mdat (+faststart)."""
    data_size = mp4_path.stat().st_size
    atoms: list[tuple[str, int, int]] = []
    moov_offset = -1
    mdat_offset = -1
    with mp4_path.open("rb") as f:
        pos = 0
        while pos + 8 <= data_size:
            f.seek(pos)
            hdr = f.read(8)
            if len(hdr) < 8:
                break
            size, atype = struct.unpack(">I4s", hdr)
            name = atype.decode("latin1", errors="replace")
            if size == 1:
                ext = f.read(8)
                if len(ext) < 8:
                    break
                size = struct.unpack(">Q", ext)[0]
            elif size == 0:
                size = data_size - pos
            if size < 8:
                break
            atoms.append((name, pos, size))
            if name == "moov" and moov_offset < 0:
                moov_offset = pos
            elif name == "mdat" and mdat_offset < 0:
                mdat_offset = pos
            pos += size
    return {
        "moov_offset": moov_offset,
        "mdat_offset": mdat_offset,
        "faststart": (moov_offset >= 0 and mdat_offset >= 0 and moov_offset < mdat_offset),
        "top_level_atoms": [a[0] for a in atoms[:12]],
    }


def _audit_local_webps() -> dict[str, Any]:
    from PIL import Image

    results: dict[str, Any] = {}
    all_ok = True
    for fname in EXPECTED_WEBPS:
        p = ASSETS_DIR / fname
        if not p.is_file():
            results[fname] = {"exists": False, "pass": False}
            all_ok = False
            continue
        raw_hdr = p.read_bytes()[:12]
        valid_riff = raw_hdr[:4] == b"RIFF" and raw_hdr[8:12] == b"WEBP"
        with Image.open(p) as im:
            fmt = im.format
            w, h = im.size
        ok = valid_riff and fmt == "WEBP" and w == 1920 and h == 1080
        if not ok:
            all_ok = False
        results[fname] = {
            "exists": True,
            "format": fmt,
            "width": w,
            "height": h,
            "size_kb": round(p.stat().st_size / 1024.0, 1),
            "pass": ok,
        }
    return {"all_pass": all_ok, "files": results}


def _parse_glb_local(glb_path: Path, spec: dict[str, Any]) -> dict[str, Any]:
    data = glb_path.read_bytes()
    magic, version, total_len = struct.unpack_from("<4sII", data, 0)
    if magic != b"glTF" or version != 2:
        raise RuntimeError(f"Invalid GLB header: magic={magic!r}, version={version}")
    offset = 12
    gltf: dict[str, Any] | None = None
    bin_chunk = b""
    while offset + 8 <= len(data):
        c_len, c_type = struct.unpack_from("<I4s", data, offset)
        offset += 8
        chunk = data[offset : offset + c_len]
        offset += c_len
        if c_type == b"JSON" and gltf is None:
            gltf = json.loads(chunk.decode("utf-8"))
        elif c_type == b"BIN\x00" and not bin_chunk:
            bin_chunk = chunk
    if gltf is None:
        raise RuntimeError("GLB missing JSON chunk")

    accessors = gltf.get("accessors", [])
    bvs = gltf.get("bufferViews", [])
    images = gltf.get("images", [])
    meshes = gltf.get("meshes", [])
    nodes = gltf.get("nodes", [])
    materials = gltf.get("materials", [])
    animations = gltf.get("animations", [])

    # Exact triangle count and MikkTSpace TANGENT coverage across all primitives
    prims_total = 0
    prims_with_tangent = 0
    glb_tris = 0
    for m in meshes:
        for prim in m.get("primitives", []):
            prims_total += 1
            attrs = prim.get("attributes", {})
            if "TANGENT" in attrs:
                prims_with_tangent += 1
            mode = prim.get("mode", 4)  # 4 = TRIANGLES
            if "indices" in prim:
                cnt = int(accessors[prim["indices"]].get("count", 0))
            elif "POSITION" in attrs:
                cnt = int(accessors[attrs["POSITION"]].get("count", 0))
            else:
                cnt = 0
            if mode == 4:
                glb_tris += cnt // 3
            elif mode in (5, 6) and cnt >= 3:
                glb_tris += cnt - 2

    # KTX2 + UASTC + Zstd + dimension audit
    ktx2_count = 0
    uastc_count = 0
    zstd_count = 0
    non_ktx2: list[dict[str, Any]] = []
    max_px = 0
    img_details: list[dict[str, Any]] = []
    for idx, img in enumerate(images):
        mime = img.get("mimeType", "")
        name = img.get("name", f"img_{idx}")
        w, h = 0, 0
        is_uastc = False
        is_zstd = False
        if "bufferView" in img and bin_chunk:
            bv = bvs[img["bufferView"]]
            off = int(bv.get("byteOffset", 0))
            ln = int(bv.get("byteLength", 0))
            raw = bin_chunk[off : off + ln]
            if len(raw) >= 56 and raw[:12] == b"\xabKTX 20\xbb\r\n\x1a\n":
                w, h = struct.unpack_from("<II", raw, 20)
                supercomp = struct.unpack_from("<I", raw, 44)[0]
                dfd_off = struct.unpack_from("<I", raw, 48)[0]
                is_zstd = supercomp == 2
                if dfd_off + 16 <= len(raw):
                    is_uastc = raw[dfd_off + 12] == 166
                max_px = max(max_px, w, h)
        if mime == "image/ktx2":
            ktx2_count += 1
        else:
            non_ktx2.append({"name": name, "mimeType": mime})
        if is_uastc:
            uastc_count += 1
        if is_zstd:
            zstd_count += 1
        img_details.append({"name": name, "mimeType": mime, "w": w, "h": h, "uastc": is_uastc, "zstd": is_zstd})

    node_names = {n.get("name", "") for n in nodes}
    expected_canonical = ["CRS518_Root"] + [n["id"] for n in spec["glb_nodes"]]
    expected_children = [ch["id"] for n in spec["glb_nodes"] for ch in n.get("children", [])]
    all_expected_nodes = expected_canonical + expected_children
    missing_nodes = [n for n in all_expected_nodes if n not in node_names]

    mat_names = {m.get("name", "") for m in materials}
    expected_leds = [l["name"] for l in spec["animated_led_materials"]]
    missing_leds = [l for l in expected_leds if l not in mat_names]

    ext_used = gltf.get("extensionsUsed", [])
    ext_req = gltf.get("extensionsRequired", [])

    return {
        "file": str(glb_path),
        "sha256": _sha256(glb_path),
        "bytes": len(data),
        "size_mb": round(len(data) / (1024 * 1024), 3),
        "total_tris": glb_tris,
        "primitives_total": prims_total,
        "primitives_with_tangent": prims_with_tangent,
        "extensions_used": ext_used,
        "extensions_required": ext_req,
        "has_ktx2": "KHR_texture_basisu" in ext_used,
        "has_meshopt": "EXT_meshopt_compression" in ext_used,
        "has_transmission": "KHR_materials_transmission" in ext_used,
        "images": {
            "total": len(images),
            "ktx2_count": ktx2_count,
            "uastc_count": uastc_count,
            "zstd_count": zstd_count,
            "non_ktx2": non_ktx2,
            "max_px": max_px,
            "items": img_details,
        },
        "nodes": {
            "total_in_glb": len(nodes),
            "expected_count": len(all_expected_nodes),
            "present_count": len(all_expected_nodes) - len(missing_nodes),
            "missing": missing_nodes,
        },
        "led_materials": {
            "expected_count": len(expected_leds),
            "present_count": len(expected_leds) - len(missing_leds),
            "missing": missing_leds,
        },
        "animations": [
            {"name": a.get("name", ""), "channels": len(a.get("channels", []))}
            for a in animations
        ],
    }


def _build_colab_audit_script(
    spec: dict[str, Any],
    expected_glb_sha: str,
    expected_mp4_sha: str,
    glb_b64: str | None = None,
    mp4_b64: str | None = None,
) -> str:
    return f"""
import base64
import hashlib
import json
import os
import stat
import subprocess
import sys
import tarfile
import time
import urllib.request
from pathlib import Path

import bpy
from mathutils import Vector

t0 = time.time()
SPEC = {spec!r}
EXPECTED_GLB_SHA = {expected_glb_sha!r}
EXPECTED_MP4_SHA = {expected_mp4_sha!r}
GLB_B64 = {glb_b64!r}
MP4_B64 = {mp4_b64!r}

TOOLS_DIR = Path("/content/tools")
QA_DIR = Path("/content/crs518_qa_model")
QA_DIR.mkdir(parents=True, exist_ok=True)
MASTER_BLEND = Path("/content/crs518_build/crs518_master.blend")
RAW_GLB = Path("/content/crs518_build/glb_work/raw_uncompressed.glb")
GLTF_VALIDATOR_URL = "https://github.com/KhronosGroup/glTF-Validator/releases/download/2.0.0-dev.3.10/gltf_validator-2.0.0-dev.3.10-linux64.tar.xz"

def get_job_dir():
    last = sys.argv[-1] if len(sys.argv) > 1 else ""
    if last and os.path.isdir(last):
        d = Path(last)
    elif last and os.path.dirname(last):
        d = Path(os.path.dirname(last))
    else:
        d = QA_DIR / "out"
    d.mkdir(parents=True, exist_ok=True)
    return d

def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

def ensure_gltf_validator() -> str:
    direct_bin = TOOLS_DIR / "gltf_validator"
    if direct_bin.is_file():
        direct_bin.chmod(direct_bin.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        return str(direct_bin)
    val_dir = TOOLS_DIR / "gltf_validator_bin"
    bins = [p for p in val_dir.rglob("gltf_validator") if p.is_file()] if val_dir.exists() else []
    if not bins:
        val_dir.mkdir(parents=True, exist_ok=True)
        archive = TOOLS_DIR / "gltf_validator.tar.xz"
        if not archive.exists():
            urllib.request.urlretrieve(GLTF_VALIDATOR_URL, str(archive))
        with tarfile.open(archive, "r:xz") as tf:
            tf.extractall(val_dir)
        bins = [p for p in val_dir.rglob("gltf_validator") if p.is_file()]
    if not bins:
        raise RuntimeError("gltf_validator binary not found")
    vb = bins[0]
    vb.chmod(vb.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return str(vb)

job_dir = get_job_dir()

# 1. Locate or materialize exact GLB matching local SHA-256
glb_path = None
for cand in (
    Path("/content/crs518_build/mikrotik_crs518_16xs_2xq.glb"),
    QA_DIR / "mikrotik_crs518_16xs_2xq.glb",
):
    if cand.is_file() and sha256_file(cand) == EXPECTED_GLB_SHA:
        glb_path = cand
        break

if glb_path is None:
    if GLB_B64:
        glb_path = QA_DIR / "mikrotik_crs518_16xs_2xq.glb"
        glb_path.write_bytes(base64.b64decode(GLB_B64))
    else:
        raise RuntimeError("NEEDS_GLB_UPLOAD")

# 2. Locate or materialize exact MP4 matching local SHA-256
mp4_path = None
for cand in (
    Path("/content/crs518_build/turntable_360.mp4"),
    Path("/content/crs518_turntable/turntable_360.mp4"),
    QA_DIR / "turntable_360.mp4",
):
    if cand.is_file() and sha256_file(cand) == EXPECTED_MP4_SHA:
        mp4_path = cand
        break

if mp4_path is None:
    if MP4_B64:
        mp4_path = QA_DIR / "turntable_360.mp4"
        mp4_path.write_bytes(base64.b64decode(MP4_B64))
    else:
        raise RuntimeError("NEEDS_MP4_UPLOAD")

# 3. Run Khronos gltf_validator on final GLB (and raw GLB if present)
val_bin = ensure_gltf_validator()
val_proc = subprocess.run([val_bin, "-o", str(glb_path)], capture_output=True, text=True, timeout=120)
val_report = json.loads(val_proc.stdout)
val_issues = val_report.get("issues", {{}})
code_counts = {{}}
non_ktx2_warnings = []
errors_list = []
for m in val_issues.get("messages", []):
    c = m.get("code", "UNKNOWN")
    code_counts[c] = code_counts.get(c, 0) + 1
    if m.get("severity") == 0:
        errors_list.append(m)
    elif m.get("severity") == 1:
        is_ktx2_known = (
            (c == "VALUE_NOT_IN_LIST" and "image/ktx2" in m.get("message", ""))
            or (c == "IMAGE_UNRECOGNIZED_FORMAT")
        )
        if not is_ktx2_known:
            non_ktx2_warnings.append(m)

raw_val_summary = None
if RAW_GLB.is_file():
    rp = subprocess.run([val_bin, "-o", str(RAW_GLB)], capture_output=True, text=True, timeout=120)
    try:
        rj = json.loads(rp.stdout)
        ri = rj.get("issues", {{}})
        raw_val_summary = {{
            "numErrors": int(ri.get("numErrors", -1)),
            "numWarnings": int(ri.get("numWarnings", -1)),
        }}
    except Exception:
        raw_val_summary = {{"error": "parse_failed"}}

# 4. Run ffprobe on turntable_360.mp4
ffp = subprocess.run(
    [
        "ffprobe", "-v", "error",
        "-select_streams", "v:0",
        "-show_entries", "stream=codec_name,pix_fmt,width,height,r_frame_rate,avg_frame_rate,nb_frames,duration",
        "-of", "json",
        str(mp4_path),
    ],
    capture_output=True,
    text=True,
    timeout=30,
)
if ffp.returncode != 0:
    raise RuntimeError(f"ffprobe failed: {{ffp.stderr}}")
ff_json = json.loads(ffp.stdout)
vstream = (ff_json.get("streams") or [{{}}])[0]

# 5. Blender geometry audit on crs518_master.blend (Frame 1 dimensions, min_z, Frame 60 AABB overlaps)
if not MASTER_BLEND.is_file():
    raise RuntimeError(f"Missing {{MASTER_BLEND}}")
bpy.ops.wm.open_mainfile(filepath=str(MASTER_BLEND))
scene = bpy.context.scene

root = bpy.data.objects.get("CRS518_Root")
if root is None:
    raise RuntimeError("CRS518_Root missing in master blend")

def compute_world_aabb(objs, depsgraph):
    mn = [1e9, 1e9, 1e9]
    mx = [-1e9, -1e9, -1e9]
    count = 0
    for o in objs:
        if o.type != "MESH":
            continue
        ev = o.evaluated_get(depsgraph)
        for c in ev.bound_box:
            w = ev.matrix_world @ Vector(c)
            mn[0] = min(mn[0], w.x)
            mn[1] = min(mn[1], w.y)
            mn[2] = min(mn[2], w.z)
            mx[0] = max(mx[0], w.x)
            mx[1] = max(mx[1], w.y)
            mx[2] = max(mx[2], w.z)
        count += 1
    if count == 0:
        return None
    return [round(v * 1000.0, 2) for v in mn] + [round(v * 1000.0, 2) for v in mx]

# Frame 1 audit
scene.frame_set(1)
bpy.context.view_layer.update()
dg1 = bpy.context.evaluated_depsgraph_get()

model_meshes = [o for o in ([root] + list(root.children_recursive)) if o.type == "MESH"]
overall_aabb_f1 = compute_world_aabb(model_meshes, dg1)

# Chassis enclosure shell (Top Cover mesh + Front Faceplate panel + Base Tray bottom Z, excluding protruding rear GND lug & front LED domes)
chassis_shell_objs = [
    o for o in (
        bpy.data.objects.get("Chassis_Top_Cover_Mesh"),
        bpy.data.objects.get("Front_IO_Faceplate_Panel"),
    )
    if o is not None and o.type == "MESH"
]
chassis_shell_aabb = compute_world_aabb(chassis_shell_objs, dg1)
base_tray_obj = bpy.data.objects.get("Chassis_Base_Tray")
base_meshes = [o for o in ([base_tray_obj] + list(base_tray_obj.children_recursive)) if o.type == "MESH"] if base_tray_obj else []
base_aabb = compute_world_aabb(base_meshes, dg1)
if chassis_shell_aabb and base_aabb:
    chassis_aabb_f1 = [
        chassis_shell_aabb[0],
        chassis_shell_aabb[1],
        min(chassis_shell_aabb[2], base_aabb[2]),
        chassis_shell_aabb[3],
        chassis_shell_aabb[4],
        max(chassis_shell_aabb[5], base_aabb[5]),
    ]
else:
    chassis_aabb_f1 = chassis_shell_aabb

# Count Blender tris across model_meshes
blend_tris = 0
for o in model_meshes:
    o.data.calc_loop_triangles()
    blend_tris += len(o.data.loop_triangles)

# Frame 60 AABB overlap check across all 13 canonical glb_nodes
scene.frame_set(60)
bpy.context.view_layer.update()
dg60 = bpy.context.evaluated_depsgraph_get()

canonical_ids = [n["id"] for n in SPEC["glb_nodes"]]
part_aabbs_f60 = {{}}
for pid in canonical_ids:
    po = bpy.data.objects.get(pid)
    if po is None:
        continue
    meshes = [o for o in ([po] + list(po.children_recursive)) if o.type == "MESH"]
    ab = compute_world_aabb(meshes, dg60)
    if ab is not None:
        part_aabbs_f60[pid] = ab

overlaps_f60 = []
eps_mm = 0.2
for i in range(len(canonical_ids)):
    a_id = canonical_ids[i]
    a = part_aabbs_f60.get(a_id)
    if not a:
        continue
    for j in range(i + 1, len(canonical_ids)):
        b_id = canonical_ids[j]
        b = part_aabbs_f60.get(b_id)
        if not b:
            continue
        ox = min(a[3], b[3]) - max(a[0], b[0])
        oy = min(a[4], b[4]) - max(a[1], b[1])
        oz = min(a[5], b[5]) - max(a[2], b[2])
        if ox > eps_mm and oy > eps_mm and oz > eps_mm:
            overlaps_f60.append({{
                "part_a": a_id,
                "part_b": b_id,
                "overlap_mm": [round(ox, 2), round(oy, 2), round(oz, 2)],
            }})

report = {{
    "status": "ok",
    "duration_sec": round(time.time() - t0, 2),
    "glb_sha256_verified": sha256_file(glb_path) == EXPECTED_GLB_SHA,
    "mp4_sha256_verified": sha256_file(mp4_path) == EXPECTED_MP4_SHA,
    "blend_tris": blend_tris,
    "gltf_validator": {{
        "validator_version": val_report.get("validatorVersion", "unknown"),
        "numErrors": int(val_issues.get("numErrors", -1)),
        "numWarnings_total": int(val_issues.get("numWarnings", -1)),
        "numWarnings_non_ktx2": len(non_ktx2_warnings),
        "tangent_space_warnings": int(code_counts.get("MESH_PRIMITIVE_GENERATED_TANGENT_SPACE", 0)),
        "code_counts": code_counts,
        "errors": errors_list[:10],
        "non_ktx2_warnings": non_ktx2_warnings[:10],
    }},
    "frame1_geometry": {{
        "chassis_aabb_mm": chassis_aabb_f1,
        "chassis_dims_mm": [
            round(chassis_aabb_f1[3] - chassis_aabb_f1[0], 2),
            round(chassis_aabb_f1[4] - chassis_aabb_f1[1], 2),
            round(chassis_aabb_f1[5] - chassis_aabb_f1[2], 2),
        ] if chassis_aabb_f1 else None,
        "overall_aabb_mm": overall_aabb_f1,
        "overall_dims_mm": [
            round(overall_aabb_f1[3] - overall_aabb_f1[0], 2),
            round(overall_aabb_f1[4] - overall_aabb_f1[1], 2),
            round(overall_aabb_f1[5] - overall_aabb_f1[2], 2),
        ] if overall_aabb_f1 else None,
        "min_z_mm": overall_aabb_f1[2] if overall_aabb_f1 else None,
    }},
    "frame60_overlaps": {{
        "parts_checked": len(part_aabbs_f60),
        "overlap_count": len(overlaps_f60),
        "overlaps": overlaps_f60,
    }},
    "ffprobe_mp4": vstream,
}}

(job_dir / "colab_model_qa_report.json").write_text(json.dumps(report, indent=2) + "\\n", encoding="utf-8")
print("[CRS518_MODEL_QA]", json.dumps({{"status": "ok", "overlaps": len(overlaps_f60), "errors": report["gltf_validator"]["numErrors"]}}))
"""


def main() -> int:
    t0 = time.time()
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)

    spec = json.loads(SPEC_PATH.read_text(encoding="utf-8"))
    qa_limits = spec["qa_limits"]

    if not GLB_PATH.is_file():
        raise FileNotFoundError(f"Missing GLB: {GLB_PATH}")
    if not MP4_PATH.is_file():
        raise FileNotFoundError(f"Missing MP4: {MP4_PATH}")

    local_glb = _parse_glb_local(GLB_PATH, spec)
    local_webps = _audit_local_webps()
    mp4_faststart = _check_mp4_faststart(MP4_PATH)
    mp4_sha = _sha256(MP4_PATH)

    client = BlenderWorkerClient(timeout=600)
    worker_status = client.status()
    if worker_status.get("status") != "ok":
        raise RuntimeError(f"Colab worker not healthy: {worker_status}")

    # First try reusing cached Colab GLB/MP4 (verified by exact SHA-256); upload if absent/changed
    glb_b64: str | None = None
    mp4_b64: str | None = None
    colab_res: dict[str, Any] = {}
    for attempt in range(3):
        script = _build_colab_audit_script(
            spec=spec,
            expected_glb_sha=local_glb["sha256"],
            expected_mp4_sha=mp4_sha,
            glb_b64=glb_b64,
            mp4_b64=mp4_b64,
        )
        colab_res = client.render(
            session_id=SESSION_ID,
            bpy_script=script,
            mode="preview",
            reset_scene=True,
            width=128,
            height=128,
            samples=2,
            download_artifacts=False,
        )
        err_blob = json.dumps(colab_res)
        if colab_res.get("status") == "ok" and not colab_res.get("script_error"):
            break
        if "NEEDS_GLB_UPLOAD" in err_blob and glb_b64 is None:
            glb_b64 = base64.b64encode(GLB_PATH.read_bytes()).decode("ascii")
            continue
        if "NEEDS_MP4_UPLOAD" in err_blob and mp4_b64 is None:
            mp4_b64 = base64.b64encode(MP4_PATH.read_bytes()).decode("ascii")
            continue
        raise RuntimeError(f"Colab model QA job failed: {colab_res}")

    job_id = colab_res.get("job_id", "")
    colab_rep_path = WORK_DIR / "colab_model_qa_report.json"
    client.download_file(SESSION_ID, f"/files/{job_id}/colab_model_qa_report.json", dest=colab_rep_path)
    colab_rep = json.loads(colab_rep_path.read_text(encoding="utf-8"))

    # Evaluate strict pass criteria
    failures: list[str] = []

    if local_glb["size_mb"] > float(qa_limits["max_glb_mb"]):
        failures.append(f"glb size {local_glb['size_mb']} MB > {qa_limits['max_glb_mb']} MB")
    if local_glb["total_tris"] > int(qa_limits["max_tris"]):
        failures.append(f"glb tris {local_glb['total_tris']} > {qa_limits['max_tris']}")
    if local_glb["primitives_with_tangent"] != local_glb["primitives_total"] or local_glb["primitives_total"] == 0:
        failures.append(
            f"tangent coverage {local_glb['primitives_with_tangent']}/{local_glb['primitives_total']} != 100%"
        )
    if not local_glb["has_ktx2"]:
        failures.append("KHR_texture_basisu missing")
    if not local_glb["has_meshopt"]:
        failures.append("EXT_meshopt_compression missing")
    if local_glb["has_transmission"]:
        failures.append("KHR_materials_transmission present")

    imgs = local_glb["images"]
    if imgs["total"] == 0 or imgs["ktx2_count"] != imgs["total"] or imgs["non_ktx2"]:
        failures.append(f"non-KTX2 images found: {imgs['non_ktx2']}")
    if imgs["uastc_count"] != imgs["total"]:
        failures.append(f"uastc_count {imgs['uastc_count']}/{imgs['total']}")
    if imgs["zstd_count"] != imgs["total"]:
        failures.append(f"zstd_count {imgs['zstd_count']}/{imgs['total']}")
    if imgs["max_px"] > int(qa_limits["max_texture_px"]):
        failures.append(f"max texture dim {imgs['max_px']} > {qa_limits['max_texture_px']}")

    if local_glb["nodes"]["missing"]:
        failures.append(f"missing nodes: {local_glb['nodes']['missing']}")
    if local_glb["led_materials"]["missing"]:
        failures.append(f"missing LED materials: {local_glb['led_materials']['missing']}")

    gv = colab_rep["gltf_validator"]
    if gv["numErrors"] != 0:
        failures.append(f"gltf_validator numErrors={gv['numErrors']}")
    if gv["numWarnings_non_ktx2"] != 0:
        failures.append(f"gltf_validator non_ktx2_warnings={gv['numWarnings_non_ktx2']}")
    if gv["tangent_space_warnings"] != 0:
        failures.append(f"gltf_validator tangent_space_warnings={gv['tangent_space_warnings']}")

    # Dimensions check vs docs/spec.json (443 x 265 x 44.5 mm & overall 482.6 x 287.5 x 44.5 mm, +/- 2.0 mm) & min_z == 0.0
    tol = float(qa_limits["dim_tolerance_mm"])
    spec_dims = spec["dimensions_mm"]
    target_chassis = [
        float(spec_dims["chassis_width_x"]),
        float(spec_dims["chassis_depth_y"]),
        float(spec_dims["chassis_height_z"]),
    ]
    overall_spec = spec_dims["overall_assembled_with_optics_and_handles_mm"]
    target_overall = [
        float(overall_spec["width_x"]),
        float(overall_spec["depth_y"]),
        float(overall_spec["height_z"]),
    ]
    f1 = colab_rep["frame1_geometry"]
    actual_chassis = f1["chassis_dims_mm"]
    actual_overall = f1["overall_dims_mm"]
    dim_deltas = [round(abs(a - b), 2) for a, b in zip(actual_chassis, target_chassis)]
    overall_deltas = [round(abs(a - b), 2) for a, b in zip(actual_overall, target_overall)]
    dims_ok = all(d <= tol for d in dim_deltas) and all(d <= tol for d in overall_deltas)
    if not dims_ok:
        failures.append(
            f"dims deviate > {tol} mm: chassis={actual_chassis} vs {target_chassis} (delta={dim_deltas}), "
            f"overall={actual_overall} vs {target_overall} (delta={overall_deltas})"
        )

    min_z_mm = float(f1["min_z_mm"])
    min_z_ok = abs(min_z_mm) <= 0.5
    if not min_z_ok:
        failures.append(f"frame1 min_z_mm={min_z_mm} != 0.0")

    f60 = colab_rep["frame60_overlaps"]
    if f60["overlap_count"] != 0:
        failures.append(f"frame60 AABB overlaps={f60['overlap_count']}: {f60['overlaps'][:5]}")

    if not local_webps["all_pass"]:
        failures.append(f"WebP media check failed: {local_webps['files']}")

    ff = colab_rep["ffprobe_mp4"]
    r_fps_parts = str(ff.get("r_frame_rate", "0/1")).split("/")
    fps_val = round(float(r_fps_parts[0]) / max(1.0, float(r_fps_parts[1])), 2) if len(r_fps_parts) == 2 else 0.0
    mp4_ok = (
        ff.get("codec_name") == "h264"
        and ff.get("pix_fmt") == "yuv420p"
        and int(ff.get("width", 0)) == 1280
        and int(ff.get("height", 0)) == 720
        and abs(fps_val - 24.0) <= 0.1
        and mp4_faststart["faststart"]
    )
    if not mp4_ok:
        failures.append(f"MP4 media check failed: ffprobe={ff}, faststart={mp4_faststart}")

    final_report = {
        "schema": "crs518_model_qa_v1",
        "status": "PASS" if not failures else "FAIL",
        "duration_sec": round(time.time() - t0, 2),
        "colab_gpu": worker_status.get("gpu"),
        "glb": {
            "size_mb": local_glb["size_mb"],
            "limit_mb": qa_limits["max_glb_mb"],
            "total_tris": local_glb["total_tris"],
            "blend_tris": colab_rep["blend_tris"],
            "limit_tris": qa_limits["max_tris"],
            "primitives_with_tangent": local_glb["primitives_with_tangent"],
            "primitives_total": local_glb["primitives_total"],
            "has_ktx2": local_glb["has_ktx2"],
            "has_meshopt": local_glb["has_meshopt"],
            "has_transmission": local_glb["has_transmission"],
            "extensions_used": local_glb["extensions_used"],
            "images": {
                "total": imgs["total"],
                "ktx2_count": imgs["ktx2_count"],
                "uastc_count": imgs["uastc_count"],
                "zstd_count": imgs["zstd_count"],
                "max_px": imgs["max_px"],
                "non_ktx2": imgs["non_ktx2"],
            },
            "nodes_present": f"{local_glb['nodes']['present_count']}/{local_glb['nodes']['expected_count']}",
            "missing_nodes": local_glb["nodes"]["missing"],
            "led_materials_present": f"{local_glb['led_materials']['present_count']}/{local_glb['led_materials']['expected_count']}",
            "missing_leds": local_glb["led_materials"]["missing"],
            "animations": local_glb["animations"],
            "sha256_parity_with_colab": colab_rep["glb_sha256_verified"],
        },
        "gltf_validator": gv,
        "geometry": {
            "spec_chassis_mm": target_chassis,
            "actual_chassis_mm": actual_chassis,
            "chassis_deltas_mm": dim_deltas,
            "spec_overall_mm": target_overall,
            "overall_assembled_mm": actual_overall,
            "overall_deltas_mm": overall_deltas,
            "tolerance_mm": tol,
            "dims_pass": dims_ok,
            "frame1_min_z_mm": min_z_mm,
            "min_z_pass": min_z_ok,
            "frame60_parts_checked": f60["parts_checked"],
            "frame60_aabb_overlaps": f60["overlap_count"],
            "frame60_overlaps_detail": f60["overlaps"],
        },
        "media": {
            "webps": local_webps,
            "turntable_mp4": {
                "size_mb": round(MP4_PATH.stat().st_size / (1024 * 1024), 3),
                "codec": ff.get("codec_name"),
                "pix_fmt": ff.get("pix_fmt"),
                "width": int(ff.get("width", 0)),
                "height": int(ff.get("height", 0)),
                "fps": fps_val,
                "duration_sec": round(float(ff.get("duration", 0) or 0), 2),
                "faststart": mp4_faststart["faststart"],
                "moov_offset": mp4_faststart["moov_offset"],
                "mdat_offset": mp4_faststart["mdat_offset"],
                "pass": mp4_ok,
            },
        },
        "failures": failures,
    }

    REPORT_PATH.write_text(json.dumps(final_report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(final_report, indent=2))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
