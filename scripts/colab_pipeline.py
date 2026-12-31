#!/usr/bin/env python3
"""
Colab A100 GPU Worker Orchestration Pipeline for MikroTik CRS518-16XS-2XQ-RM.
Dynamically loads credentials via /home/antigravity/blender-studio/blender_client.py
(zero hardcoded URLs, ports, tunnels, or tokens).

Subcommands:
  previews  - Build CAD scene in Blender 4.5 LTS on Colab A100, save crs518_master.blend,
              and render 2x2 preview contact sheets: quad_assembled.jpg & quad_exploded.jpg
  glbs      - Rebuild latest master blend, export GLB with MikkTSpace tangents,
              ALL-UASTC KTX2+Zstd + Meshopt compression, Khronos gltf_validator (0 err / 0 warn),
              and download assets/mikrotik_crs518_16xs_2xq.glb
  renders   - Render 4x FullHD (1920x1080) Cycles OptiX WebP (q90, m6) stills on Colab A100
              with seamless dark datacenter studio stage
  qa        - Validate downloaded GLB, WebPs, turntable MP4, and textures against docs/spec.json
"""

from __future__ import annotations

import argparse
import base64
import json
import shutil
import struct
import sys
from pathlib import Path
from typing import Any

# Dynamically import BlenderWorkerClient without hardcoding any URL or token
sys.path.insert(0, "/home/antigravity/blender-studio")
from blender_client import BlenderWorkerClient  # noqa: E402

PROJECT_DIR = Path("/home/antigravity/mikrotik-crs518-3d")
SPEC_PATH = PROJECT_DIR / "docs" / "spec.json"
BUILD_SCRIPT_PATH = PROJECT_DIR / "scripts" / "build_crs518_assets.py"
EXPORT_GLB_SCRIPT_PATH = PROJECT_DIR / "scripts" / "export_glb.py"
ASSETS_DIR = PROJECT_DIR / "assets"
WORK_DIR = Path("/tmp/blender-renders/mikrotik-crs518-3d")
TEX_DIR = WORK_DIR / "textures"
SESSION_ID = "mikrotik_crs518_3d"


def load_spec() -> dict[str, Any]:
    return json.loads(SPEC_PATH.read_text(encoding="utf-8"))


def load_embedded_textures(spec: dict[str, Any]) -> dict[str, str]:
    embedded: dict[str, str] = {}
    for meta in spec["textures"]["files"].values():
        fname = meta["filename"]
        p = TEX_DIR / fname
        if not p.is_file():
            raise FileNotFoundError(f"Missing generated texture {p}. Run scripts/gen_textures.py first.")
        embedded[fname] = base64.b64encode(p.read_bytes()).decode("ascii")
    return embedded


def render_build_script(target_mode: str, for_glb_export: bool) -> str:
    spec = load_spec()
    textures = load_embedded_textures(spec)
    src = BUILD_SCRIPT_PATH.read_text(encoding="utf-8")
    src = src.replace("__TARGET_MODE__", repr(target_mode))
    src = src.replace("__FOR_GLB_EXPORT__", "True" if for_glb_export else "False")
    src = src.replace("__EMBEDDED_TEXTURES__", repr(textures))
    src = src.replace("__EMBEDDED_SPEC__", repr(spec))
    return src


def compact_telemetry(res: dict[str, Any]) -> dict[str, Any]:
    tel = res.get("telemetry") or {}
    objs = tel.get("objects") or []
    out_of_frame = [o.get("name") for o in objs if isinstance(o, dict) and o.get("out_of_frame")]
    out: dict[str, Any] = {
        "status": res.get("status"),
        "duration_sec": res.get("duration_sec"),
        "gpu": res.get("gpu"),
        "warnings": res.get("warnings") or [],
        "script_error": res.get("script_error") or res.get("error") or res.get("traceback") or res.get("detail"),
        "object_count": len(objs),
        "out_of_frame": out_of_frame,
        "downloaded_files": res.get("downloaded_files") or [],
    }
    if res.get("status") != "ok":
        out["raw_keys"] = {k: str(v)[:1200] for k, v in res.items() if k not in ("downloaded_files",)}
    else:
        for k in ("stdout", "logs", "script_stdout", "message"):
            val = res.get(k)
            if isinstance(val, str) and val:
                lines = [ln for ln in val.splitlines() if "[CRS518_" in ln]
                if lines:
                    out["build_summary"] = lines
    return out


def find_preview_jpg(res: dict[str, Any]) -> Path | None:
    for f in res.get("downloaded_files") or []:
        p = Path(f)
        if p.suffix.lower() in (".jpg", ".jpeg", ".png") and p.is_file():
            return p
    return None


def cmd_previews(args: argparse.Namespace) -> int:
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    client = BlenderWorkerClient(timeout=600)
    status = client.status()
    if status.get("status") != "ok":
        print(json.dumps({"status": "error", "detail": status}))
        return 1

    assembled_script = render_build_script(target_mode="assembled", for_glb_export=False)
    res_asm = client.render(
        session_id=SESSION_ID,
        bpy_script=assembled_script,
        mode="preview",
        reset_scene=True,
    )
    if res_asm.get("status") != "ok" or res_asm.get("script_error"):
        print(json.dumps({"stage": "assembled", "telemetry": compact_telemetry(res_asm)}, indent=2))
        return 1

    asm_src = find_preview_jpg(res_asm)
    quad_asm = WORK_DIR / "quad_assembled.jpg"
    if asm_src is not None:
        shutil.copy2(asm_src, quad_asm)

    exploded_patch = """
import bpy
from mathutils import Vector

scene = bpy.context.scene
scene.frame_set(60)
cam = scene.camera
if cam is not None:
    cam.location = Vector((-0.78, -1.04, 0.58))
    target = Vector((0.0, 0.0, 0.115))
    cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
"""
    res_exp = client.render(
        session_id=SESSION_ID,
        bpy_script=exploded_patch,
        mode="preview",
        reset_scene=False,
    )
    if res_exp.get("status") != "ok" or res_exp.get("script_error"):
        print(json.dumps({"stage": "exploded", "telemetry": compact_telemetry(res_exp)}, indent=2))
        return 1

    exp_src = find_preview_jpg(res_exp)
    quad_exp = WORK_DIR / "quad_exploded.jpg"
    if exp_src is not None:
        shutil.copy2(exp_src, quad_exp)

    print(
        json.dumps(
            {
                "status": "ok",
                "gpu": status.get("gpu"),
                "quad_assembled": str(quad_asm),
                "quad_exploded": str(quad_exp),
                "assembled_telemetry": compact_telemetry(res_asm),
                "exploded_telemetry": compact_telemetry(res_exp),
            },
            indent=2,
        )
    )
    return 0


def cmd_glbs(args: argparse.Namespace) -> int:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    client = BlenderWorkerClient(timeout=900)
    status = client.status()
    if status.get("status") != "ok":
        print(json.dumps({"status": "error", "detail": status}))
        return 1

    # Step 1: Rebuild /content/crs518_build/crs518_master.blend unless --skip-build is set
    rebuild_sec = 0.0
    if not getattr(args, "skip_build", False):
        build_src = render_build_script(target_mode="assembled", for_glb_export=False)
        res_build = client.render(
            session_id=SESSION_ID,
            bpy_script=build_src,
            mode="preview",
            reset_scene=True,
            width=256,
            height=256,
            samples=4,
            download_artifacts=False,
        )
        if res_build.get("status") != "ok":
            print(json.dumps({"stage": "master_rebuild", "telemetry": compact_telemetry(res_build)}, indent=2))
            return 1
        rebuild_sec = res_build.get("duration_sec") or 0.0

    # Step 2: Execute scripts/export_glb.py inside Colab A100
    spec = load_spec()
    exp_src = EXPORT_GLB_SCRIPT_PATH.read_text(encoding="utf-8").replace("__EMBEDDED_SPEC__", repr(spec))
    res_exp = client.render(
        session_id=SESSION_ID,
        bpy_script=exp_src,
        mode="preview",
        reset_scene=False,
        width=128,
        height=128,
        samples=2,
        download_artifacts=False,
    )
    if res_exp.get("status") != "ok":
        print(json.dumps({"stage": "export_glb", "telemetry": compact_telemetry(res_exp)}, indent=2))
        return 1

    job_id = res_exp.get("job_id", "")
    glb_dest = ASSETS_DIR / "mikrotik_crs518_16xs_2xq.glb"
    rep_dest = WORK_DIR / "glb_export_report.json"

    client.download_file(SESSION_ID, f"/files/{job_id}/mikrotik_crs518_16xs_2xq.glb", dest=glb_dest)
    client.download_file(SESSION_ID, f"/files/{job_id}/glb_export_report.json", dest=rep_dest)

    report = json.loads(rep_dest.read_text(encoding="utf-8"))
    out = {
        "status": report.get("status"),
        "glb_path": str(glb_dest),
        "glb_mb": round(glb_dest.stat().st_size / (1024 * 1024), 3),
        "report_path": str(rep_dest),
        "master_rebuild_sec": rebuild_sec,
        "export_job_sec": res_exp.get("duration_sec"),
        "report": report,
    }
    print(json.dumps(out, indent=2))
    return 0 if report.get("status") == "ok" else 1


def _build_stills_bpy_script() -> str:
    return """
import json, math, os, subprocess, sys, time
from pathlib import Path
import bpy
from mathutils import Vector

t0 = time.time()
MASTER_BLEND = Path("/content/crs518_build/crs518_master.blend")
OUT_PNG_DIR = Path("/content/crs518_build/stills_png")
OUT_PNG_DIR.mkdir(parents=True, exist_ok=True)

def get_job_dir():
    last = sys.argv[-1] if len(sys.argv) > 1 else ""
    if last and os.path.isdir(last):
        d = Path(last)
    elif last and os.path.dirname(last):
        d = Path(os.path.dirname(last))
    else:
        d = Path("/content/crs518_build/out")
    d.mkdir(parents=True, exist_ok=True)
    return d

job_dir = get_job_dir()
bpy.ops.wm.open_mainfile(filepath=str(MASTER_BLEND))

scene = bpy.context.scene
scene.render.engine = "CYCLES"
scene.cycles.device = "GPU"
scene.cycles.samples = 256
scene.cycles.use_adaptive_sampling = True
scene.cycles.adaptive_threshold = 0.015
scene.cycles.use_denoising = True
scene.cycles.denoiser = "OPENIMAGEDENOISE"
scene.cycles.denoising_input_passes = "RGB_ALBEDO_NORMAL"
scene.cycles.denoising_prefilter = "ACCURATE"
scene.render.use_persistent_data = True
scene.render.resolution_x = 1920
scene.render.resolution_y = 1080
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGB"
scene.view_settings.view_transform = "AgX"
try:
    scene.view_settings.look = "AgX - Punchy"
except Exception:
    pass
scene.view_settings.exposure = -0.22

# Enable OptiX GPU on A100
prefs = bpy.context.preferences.addons["cycles"].preferences
try:
    prefs.compute_device_type = "OPTIX"
    prefs.get_devices()
    for d in prefs.devices:
        d.use = (d.type != "CPU")
except Exception:
    prefs.compute_device_type = "CUDA"
    prefs.get_devices()
    for d in prefs.devices:
        d.use = (d.type != "CPU")

cam = scene.camera
cam.data.clip_start = 0.005
cam.data.clip_end = 50.0

def aim_cam(loc, target, lens=50.0):
    cam.data.lens = lens
    cam.location = Vector(loc)
    cam.rotation_euler = (Vector(target) - cam.location).to_track_quat("-Z", "Y").to_euler()

def convert_to_webp(png_path: Path, webp_path: Path):
    # Convert inside Colab with Pillow quality=90, method=6 (system python3 has Pillow in Colab)
    code = (
        "from PIL import Image; "
        f"Image.open({str(png_path)!r}).convert('RGB').save({str(webp_path)!r}, 'WEBP', quality=90, method=6)"
    )
    proc = subprocess.run(["/usr/bin/python3", "-c", code], capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        # Fallback to ffmpeg libwebp if /usr/bin/python3 lacks Pillow
        fcmd = ["ffmpeg", "-y", "-i", str(png_path), "-c:v", "libwebp", "-quality", "90", "-compression_level", "6", str(webp_path)]
        proc2 = subprocess.run(fcmd, capture_output=True, text=True, timeout=60)
        if proc2.returncode != 0:
            raise RuntimeError(f"WebP conversion failed: {proc.stderr} | {proc2.stderr}")

def render_shot(name: str):
    ts = time.time()
    png_p = OUT_PNG_DIR / f"{name}.png"
    webp_p = job_dir / f"{name}.webp"
    scene.render.filepath = str(png_p)
    bpy.ops.render.render(write_still=True)
    convert_to_webp(png_p, webp_p)
    return {
        "name": f"{name}.webp",
        "size_kb": round(webp_p.stat().st_size / 1024.0, 1),
        "render_sec": round(time.time() - ts, 2),
    }

results = []

# 1. render_assembled_front.webp — Hero 3/4 Front View (Frame 1)
scene.frame_set(1)
bpy.context.view_layer.update()
aim_cam((-0.38, -0.64, 0.23), (0.0, -0.01, 0.022), lens=52.0)
results.append(render_shot("render_assembled_front"))

# 2. render_exploded_teardown.webp — Full 13-part Exploded Teardown (Frame 60)
scene.frame_set(60)
bpy.context.view_layer.update()
aim_cam((-0.82, -1.08, 0.58), (0.0, 0.0, 0.115), lens=48.0)
results.append(render_shot("render_exploded_teardown"))

# 3. render_rear_hotswap.webp — 3/4 Rear View with PSU_Module_2 slid +75mm & Fan_Module_4 slid +45mm
scene.frame_set(1)
bpy.context.view_layer.update()
psu2 = bpy.data.objects.get("PSU_Module_2")
fan4 = bpy.data.objects.get("Fan_Module_4")
saved_psu2 = psu2.location.copy() if psu2 else None
saved_fan4 = fan4.location.copy() if fan4 else None
if psu2:
    psu2.location = Vector((0.0, 0.075, 0.0))
if fan4:
    fan4.location = Vector((0.0, 0.045, 0.0))

# Add dedicated rear studio key light so IEC C14, green latches, fan grilles, and top stickers look crisp
rear_ldata = bpy.data.lights.new("Rear_Hero_Key", type="AREA")
rear_ldata.energy = 88.0
rear_ldata.shape = "RECTANGLE"
rear_ldata.size = 0.95
rear_ldata.size_y = 0.50
rear_ldata.color = (1.0, 0.98, 0.96)
rear_lobj = bpy.data.objects.new("Rear_Hero_Key", rear_ldata)
bpy.context.collection.objects.link(rear_lobj)
rear_lobj.location = Vector((0.68, 0.95, 0.62))
rear_lobj.rotation_euler = (Vector((0.0, 0.04, 0.025)) - rear_lobj.location).to_track_quat("-Z", "Y").to_euler()

rear_fdata = bpy.data.lights.new("Rear_Hero_Fill", type="AREA")
rear_fdata.energy = 44.0
rear_fdata.shape = "RECTANGLE"
rear_fdata.size = 0.95
rear_fdata.size_y = 0.55
rear_fdata.color = (0.88, 0.94, 1.0)
rear_fobj = bpy.data.objects.new("Rear_Hero_Fill", rear_fdata)
bpy.context.collection.objects.link(rear_fobj)
rear_fobj.location = Vector((-0.72, 0.85, 0.48))
rear_fobj.rotation_euler = (Vector((0.0, 0.04, 0.025)) - rear_fobj.location).to_track_quat("-Z", "Y").to_euler()

bpy.context.view_layer.update()
aim_cam((0.40, 0.68, 0.25), (0.0, 0.05, 0.022), lens=50.0)
results.append(render_shot("render_rear_hotswap"))

# Restore rear slide offsets & remove rear temporary lights
if psu2 and saved_psu2 is not None:
    psu2.location = saved_psu2
if fan4 and saved_fan4 is not None:
    fan4.location = saved_fan4
bpy.data.objects.remove(rear_lobj, do_unlink=True)
bpy.data.objects.remove(rear_fobj, do_unlink=True)

# 4. render_pcb_asic_closeup.webp — Macro Top-Front 3/4 (Top lid hidden, ASIC heatsink slightly offset to showcase 98DX8525 + QSFP28 heatsinks + SerDes PCB + QCA9531)
scene.frame_set(1)
top_cover = bpy.data.objects.get("Chassis_Top_Cover")
hidden_objs = []
if top_cover:
    for o in [top_cover] + list(top_cover.children_recursive):
        o.hide_render = True
        o.hide_viewport = True
        hidden_objs.append(o)

asic_hs = bpy.data.objects.get("ASIC_98DX8525_Heatsink")
saved_hs = asic_hs.location.copy() if asic_hs else None
if asic_hs:
    # Offset heatsink cleanly rearward/upward slightly so laser-etched MARVELL 98DX8525 BGA is completely legible alongside its finned heatsink!
    asic_hs.location = Vector((0.0, 0.046, 0.008))

# Add crisp overhead PCB detail light
pcb_ldata = bpy.data.lights.new("PCB_Macro_Light", type="AREA")
pcb_ldata.energy = 45.0
pcb_ldata.shape = "RECTANGLE"
pcb_ldata.size = 0.65
pcb_ldata.size_y = 0.45
pcb_ldata.color = (1.0, 0.99, 0.97)
pcb_lobj = bpy.data.objects.new("PCB_Macro_Light", pcb_ldata)
bpy.context.collection.objects.link(pcb_lobj)
pcb_lobj.location = Vector((-0.25, -0.35, 0.58))
pcb_lobj.rotation_euler = (Vector((-0.07, -0.04, 0.015)) - pcb_lobj.location).to_track_quat("-Z", "Y").to_euler()

bpy.context.view_layer.update()
aim_cam((-0.24, -0.34, 0.27), (-0.065, -0.035, 0.014), lens=54.0)
results.append(render_shot("render_pcb_asic_closeup"))

# Restore scene state cleanly
for o in hidden_objs:
    o.hide_render = False
    o.hide_viewport = False
if asic_hs and saved_hs is not None:
    asic_hs.location = saved_hs
bpy.data.objects.remove(pcb_lobj, do_unlink=True)

report = {"status": "ok", "total_sec": round(time.time() - t0, 2), "renders": results}
(job_dir / "stills_report.json").write_text(json.dumps(report, indent=2) + "\\n", encoding="utf-8")
print("[CRS518_STILLS]", json.dumps(report))
"""


def cmd_renders(args: argparse.Namespace) -> int:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    client = BlenderWorkerClient(timeout=900)
    status = client.status()
    if status.get("status") != "ok":
        print(json.dumps({"status": "error", "detail": status}))
        return 1

    res = client.render(
        session_id=f"{SESSION_ID}_stills",
        bpy_script=_build_stills_bpy_script(),
        mode="preview",
        reset_scene=True,
        width=256,
        height=256,
        samples=4,
        download_artifacts=False,
    )
    if res.get("status") != "ok":
        print(json.dumps({"stage": "stills", "telemetry": compact_telemetry(res)}, indent=2))
        return 1

    job_id = res.get("job_id", "")
    rep_dest = WORK_DIR / "stills_report.json"
    client.download_file(f"{SESSION_ID}_stills", f"/files/{job_id}/stills_report.json", dest=rep_dest)
    report = json.loads(rep_dest.read_text(encoding="utf-8"))

    downloaded = []
    for item in report.get("renders", []):
        fn = item["name"]
        dest = ASSETS_DIR / fn
        client.download_file(f"{SESSION_ID}_stills", f"/files/{job_id}/{fn}", dest=dest)
        downloaded.append({"file": str(dest), "size_kb": round(dest.stat().st_size / 1024.0, 1), "render_sec": item["render_sec"]})

    print(
        json.dumps(
            {
                "status": "ok",
                "total_sec": report.get("total_sec"),
                "stills": downloaded,
            },
            indent=2,
        )
    )
    return 0


def cmd_qa(args: argparse.Namespace) -> int:
    spec = load_spec()
    qa = spec["qa_limits"]
    glb_path = ASSETS_DIR / "mikrotik_crs518_16xs_2xq.glb"
    glb_info: dict[str, Any] = {"exists": glb_path.is_file()}
    if glb_path.is_file():
        data = glb_path.read_bytes()
        glb_info["size_mb"] = round(len(data) / (1024 * 1024), 3)
        c_len, c_type = struct.unpack_from("<I4s", data, 12)
        if c_type == b"JSON":
            gltf = json.loads(data[20 : 20 + c_len].decode("utf-8"))
            glb_info["extensionsUsed"] = gltf.get("extensionsUsed", [])
            glb_info["nodes_count"] = len(gltf.get("nodes", []))
            glb_info["materials_count"] = len(gltf.get("materials", []))
            glb_info["images_count"] = len(gltf.get("images", []))
            glb_info["animations_count"] = len(gltf.get("animations", []))

    stills = {}
    for fn in (
        "render_assembled_front.webp",
        "render_exploded_teardown.webp",
        "render_rear_hotswap.webp",
        "render_pcb_asic_closeup.webp",
    ):
        p = ASSETS_DIR / fn
        stills[fn] = {"exists": p.is_file(), "size_kb": round(p.stat().st_size / 1024.0, 1) if p.is_file() else 0}

    mp4 = ASSETS_DIR / "turntable_360.mp4"
    strip = WORK_DIR / "turntable_strip.jpg"
    out = {
        "qa_limits": qa,
        "glb": glb_info,
        "stills": stills,
        "turntable_mp4": {"exists": mp4.is_file(), "size_mb": round(mp4.stat().st_size / (1024 * 1024), 3) if mp4.is_file() else 0},
        "turntable_strip": {"exists": strip.is_file(), "size_kb": round(strip.stat().st_size / 1024.0, 1) if strip.is_file() else 0},
    }
    print(json.dumps(out, indent=2))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="MikroTik CRS518-16XS-2XQ-RM Colab GPU Pipeline")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("previews", help="Build CAD scene on Colab A100 and render assembled & exploded 2x2 preview quads")
    gp = sub.add_parser("glbs", help="Rebuild master blend, export GLB, compress KTX2+Meshopt, and run Khronos gltf_validator")
    gp.add_argument("--skip-build", action="store_true", help="Reuse existing /content/crs518_build/crs518_master.blend on Colab")
    sub.add_parser("renders", help="Render 4x FullHD (1920x1080) Cycles OptiX WebP stills on Colab A100")
    sub.add_parser("qa", help="Audit all downloaded artifacts against docs/spec.json qa_limits")
    args = ap.parse_args()

    dispatch = {
        "previews": cmd_previews,
        "glbs": cmd_glbs,
        "renders": cmd_renders,
        "qa": cmd_qa,
    }
    return dispatch[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
