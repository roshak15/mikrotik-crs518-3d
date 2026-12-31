#!/usr/bin/env python3
"""
2-Chunk 360-degree Turntable MP4 Renderer for MikroTik CRS518-16XS-2XQ-RM.
Runs EXCLUSIVELY on the Google Colab A100 GPU worker via BlenderWorkerClient:
  - 72 frames, 1280x720, 24 fps, Cycles OptiX (samples=32, OIDN ACCURATE, AgX - Punchy)
  - Split into 2 chunks of 36 frames (0..35, 36..71) on the same persistent session_id (--no-reset)
  - Encoded inside Colab with ffmpeg H.264 (-crf 18 -pix_fmt yuv420p -movflags +faststart)
  - Generates 4-angle verification contact strip turntable_strip.jpg (0°, 90°, 180°, 270°)
  - Downloads:
      /home/antigravity/mikrotik-crs518-3d/assets/turntable_360.mp4
      /tmp/blender-renders/mikrotik-crs518-3d/turntable_strip.jpg
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, "/home/antigravity/blender-studio")
from blender_client import BlenderWorkerClient  # noqa: E402

PROJECT_DIR = Path("/home/antigravity/mikrotik-crs518-3d")
ASSETS_DIR = PROJECT_DIR / "assets"
WORK_DIR = Path("/tmp/blender-renders/mikrotik-crs518-3d")
SESSION_ID = "mikrotik_crs518_turntable"


def build_chunk_script(start_idx: int, end_idx: int, open_master: bool, encode_final: bool) -> str:
    return f"""
import json, math, os, subprocess, sys, time
from pathlib import Path
import bpy
from mathutils import Vector

t0 = time.time()
MASTER_BLEND = Path("/content/crs518_build/crs518_master.blend")
FRAMES_DIR = Path("/content/crs518_build/turntable_frames")
FRAMES_DIR.mkdir(parents=True, exist_ok=True)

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

if {repr(open_master)}:
    bpy.ops.wm.open_mainfile(filepath=str(MASTER_BLEND))

scene = bpy.context.scene
scene.frame_set(1)
scene.render.engine = "CYCLES"
scene.cycles.device = "GPU"
scene.cycles.samples = 32
scene.cycles.use_adaptive_sampling = True
scene.cycles.adaptive_threshold = 0.025
scene.cycles.max_bounces = 6
scene.cycles.diffuse_bounces = 3
scene.cycles.glossy_bounces = 3
scene.cycles.transmission_bounces = 0
scene.cycles.volume_bounces = 0
scene.cycles.transparent_max_bounces = 4
scene.cycles.caustics_reflective = False
scene.cycles.caustics_refractive = False
scene.cycles.use_denoising = True
scene.cycles.denoiser = "OPENIMAGEDENOISE"
scene.cycles.denoising_input_passes = "RGB_ALBEDO_NORMAL"
scene.cycles.denoising_prefilter = "ACCURATE"
scene.render.use_persistent_data = True
scene.render.resolution_x = 1280
scene.render.resolution_y = 720
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGB"
scene.render.image_settings.compression = 15
scene.view_settings.view_transform = "AgX"
try:
    scene.view_settings.look = "AgX - Punchy"
except Exception:
    pass
scene.view_settings.exposure = -0.22

# Enable OptiX GPU backend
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
if cam is None:
    cdata = bpy.data.cameras.new("Turntable_Cam")
    cam = bpy.data.objects.new("Turntable_Cam", cdata)
    bpy.context.collection.objects.link(cam)
    scene.camera = cam
cam.data.lens = 50.0

radius = 0.84
cam_z = 0.275
target = Vector((0.0, 0.0, 0.022))
total_frames = 72
start_angle = math.radians(-28.0)

# Ensure balanced 360 rim/fill visibility on rear PSUs & fans too
if "Turntable_RearFill" not in bpy.data.objects:
    ldata = bpy.data.lights.new("Turntable_RearFill", type="AREA")
    ldata.energy = 62.0
    ldata.shape = "RECTANGLE"
    ldata.size = 1.0
    ldata.size_y = 0.55
    ldata.color = (0.94, 0.97, 1.0)
    lobj = bpy.data.objects.new("Turntable_RearFill", ldata)
    bpy.context.collection.objects.link(lobj)
    lobj.location = Vector((-0.55, 0.92, 0.56))
    lobj.rotation_euler = (target - lobj.location).to_track_quat("-Z", "Y").to_euler()

rendered_now = 0
for i in range({start_idx}, {end_idx}):
    out_p = FRAMES_DIR / f"frame_{{i:04d}}.png"
    if out_p.is_file() and out_p.stat().st_size > 15000:
        continue
    theta = start_angle + i * (2.0 * math.pi / total_frames)
    cam.location = Vector((radius * math.sin(theta), -radius * math.cos(theta), cam_z))
    cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.render.filepath = str(out_p)
    bpy.ops.render.render(write_still=True)
    rendered_now += 1

report = {{
    "status": "ok",
    "chunk": [{start_idx}, {end_idx}],
    "rendered_now": rendered_now,
    "duration_sec": round(time.time() - t0, 2),
}}

if {repr(encode_final)}:
    mp4_path = job_dir / "turntable_360.mp4"
    strip_path = job_dir / "turntable_strip.jpg"
    ffmpeg_cmd = [
        "ffmpeg", "-y",
        "-framerate", "24",
        "-i", str(FRAMES_DIR / "frame_%04d.png"),
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-crf", "18",
        "-movflags", "+faststart",
        str(mp4_path),
    ]
    proc = subprocess.run(ffmpeg_cmd, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg encode failed: {{proc.stderr[-600:]}}")

    # Stitch 4-angle contact strip (0°, 90°, 180°, 270° -> frames 0, 18, 36, 54) into 960x540 JPEG
    strip_cmd = [
        "ffmpeg", "-y",
        "-i", str(FRAMES_DIR / "frame_0000.png"),
        "-i", str(FRAMES_DIR / "frame_0018.png"),
        "-i", str(FRAMES_DIR / "frame_0036.png"),
        "-i", str(FRAMES_DIR / "frame_0054.png"),
        "-filter_complex",
        "[0:v]scale=480:270[v0];[1:v]scale=480:270[v1];[2:v]scale=480:270[v2];[3:v]scale=480:270[v3];[v0][v1]hstack[top];[v2][v3]hstack[bot];[top][bot]vstack",
        "-q:v", "3",
        str(strip_path),
    ]
    sproc = subprocess.run(strip_cmd, capture_output=True, text=True, timeout=60)
    if sproc.returncode != 0:
        raise RuntimeError(f"ffmpeg strip failed: {{sproc.stderr[-600:]}}")

    report["mp4_bytes"] = mp4_path.stat().st_size
    report["mp4_mb"] = round(mp4_path.stat().st_size / (1024 * 1024), 3)
    report["strip_kb"] = round(strip_path.stat().st_size / 1024.0, 1)

(job_dir / "turntable_report.json").write_text(json.dumps(report, indent=2) + "\\n", encoding="utf-8")
print("[CRS518_TURNTABLE]", json.dumps(report))
"""


def main() -> int:
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    WORK_DIR.mkdir(parents=True, exist_ok=True)

    client = BlenderWorkerClient(timeout=900)
    st = client.status()
    if st.get("status") != "ok":
        print(json.dumps({"status": "error", "detail": st}))
        return 1

    # Chunk 1: frames 0..35 (opens crs518_master.blend cleanly)
    res1 = client.render(
        session_id=SESSION_ID,
        bpy_script=build_chunk_script(0, 36, open_master=True, encode_final=False),
        mode="preview",
        reset_scene=True,
        width=256,
        height=256,
        samples=4,
        download_artifacts=False,
    )
    if res1.get("status") != "ok":
        print(json.dumps({"status": "error", "chunk": 1, "traceback": res1.get("traceback"), "detail": str(res1)[:1000]}, indent=2))
        return 1

    # Chunk 2: frames 36..71 on SAME persistent session_id with reset_scene=False (--no-reset), + encode MP4 & strip!
    res2 = client.render(
        session_id=SESSION_ID,
        bpy_script=build_chunk_script(36, 72, open_master=False, encode_final=True),
        mode="preview",
        reset_scene=False,
        width=256,
        height=256,
        samples=4,
        download_artifacts=False,
    )
    if res2.get("status") != "ok":
        print(json.dumps({"status": "error", "chunk": 2, "traceback": res2.get("traceback"), "detail": str(res2)[:1000]}, indent=2))
        return 1

    job_id = res2.get("job_id", "")
    mp4_dest = ASSETS_DIR / "turntable_360.mp4"
    strip_dest = WORK_DIR / "turntable_strip.jpg"
    rep_dest = WORK_DIR / "turntable_report.json"

    client.download_file(SESSION_ID, f"/files/{job_id}/turntable_360.mp4", dest=mp4_dest)
    client.download_file(SESSION_ID, f"/files/{job_id}/turntable_strip.jpg", dest=strip_dest)
    client.download_file(SESSION_ID, f"/files/{job_id}/turntable_report.json", dest=rep_dest)

    rep = json.loads(rep_dest.read_text(encoding="utf-8"))
    summary = {
        "status": "ok",
        "chunk1_duration_sec": res1.get("duration_sec"),
        "chunk2_duration_sec": res2.get("duration_sec"),
        "turntable_mp4": str(mp4_dest),
        "turntable_mp4_mb": round(mp4_dest.stat().st_size / (1024 * 1024), 3),
        "turntable_strip": str(strip_dest),
        "turntable_strip_kb": round(strip_dest.stat().st_size / 1024.0, 1),
        "report": rep,
    }
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
