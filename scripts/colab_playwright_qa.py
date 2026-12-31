#!/usr/bin/env python3
"""
Multi-Device Playwright E2E QA Suite for MikroTik CRS518-16XS-2XQ-RM.
Bundles the local web app, stages it inside Google Colab via
/home/antigravity/blender-studio/blender_client.py (never hardcoding URL or token),
serves it over a local HTTP server inside Colab, and tests all 4 required viewports
in dedicated per-device Colab phases (each comfortably under Cloudflare's 100s timeout):
  1. desktop_1440  : Desktop 1440x900 (DPR=1)
  2. desktop_1280  : Desktop 1280x800 (DPR=1)
  3. iphone13      : iPhone 13 (390x844, DPR=2, mobile)
  4. pixel7        : Pixel 7 (412x915, DPR=2, mobile)

Downloads:
  - tests/playwright_test_results.json
  - docs/qa_screenshots/*.png (7 screenshots)
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import sys
import time
import zipfile
from pathlib import Path
from typing import Any

sys.path.insert(0, "/home/antigravity/blender-studio")
from blender_client import BlenderWorkerClient  # noqa: E402

PROJECT_DIR = Path("/home/antigravity/mikrotik-crs518-3d")
SCREENSHOTS_DIR = PROJECT_DIR / "docs" / "qa_screenshots"
REPORT_PATH = PROJECT_DIR / "tests" / "playwright_test_results.json"
WORK_DIR = Path("/tmp/blender-renders/mikrotik-crs518-3d/qa_playwright")
SESSION_ID = "mikrotik_crs518_qa_pw"

TEXT_AND_IMG_FILES = [
    "index.html",
    "styles.css",
    "app.js",
    "hardware_data.js",
    "manifest.webmanifest",
    "src/airflow.js",
    "src/audio-fx.js",
    "src/canvas-labels.js",
    "src/model.js",
    "src/scene.js",
    "src/switch-sim.js",
    "assets/render_assembled_front.webp",
    "assets/render_exploded_teardown.webp",
    "assets/render_rear_hotswap.webp",
    "assets/render_pcb_asic_closeup.webp",
]

LARGE_BINARY_ASSETS = {
    "assets/mikrotik_crs518_16xs_2xq.glb": [
        "/content/crs518_build/mikrotik_crs518_16xs_2xq.glb",
        "/content/crs518_qa_model/mikrotik_crs518_16xs_2xq.glb",
        "/content/crs518_pw/site/assets/mikrotik_crs518_16xs_2xq.glb",
    ],
    "assets/turntable_360.mp4": [
        "/content/crs518_build/turntable_360.mp4",
        "/content/crs518_turntable/turntable_360.mp4",
        "/content/crs518_qa_model/turntable_360.mp4",
        "/content/crs518_pw/site/assets/turntable_360.mp4",
    ],
}

PHASE_SHOTS = {
    "desktop_1440_a": [
        "desktop_1440_exploded.png",
        "desktop_1440_assembled.png",
    ],
    "desktop_1440_b": [
        "desktop_1440_schematic.png",
        "desktop_1440_gallery.png",
    ],
    "desktop_1280": ["desktop_1280x800.png"],
    "iphone13": ["iphone13_390x844.png"],
    "pixel7": ["pixel7_412x915.png"],
}

PHASE_KEY_MAP = {
    "desktop_1280": "desktop_1280x800",
    "iphone13": "iphone13_390x844",
    "pixel7": "pixel7_412x915",
}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _build_bundle_zip_b64() -> str:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for rel in TEXT_AND_IMG_FILES:
            p = PROJECT_DIR / rel
            if not p.is_file():
                raise FileNotFoundError(f"Missing required web asset: {p}")
            zf.write(p, arcname=rel)
    return base64.b64encode(buf.getvalue()).decode("ascii")


PW_WORKER_SCRIPT = r'''#!/usr/bin/env python3
import argparse
import base64
import functools
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PW_DIR = Path("/content/crs518_pw")
SITE_DIR = PW_DIR / "site"
BROWSERS_DIR = Path("/content/pw_browsers")
BROWSERS_DIR.mkdir(parents=True, exist_ok=True)
os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(BROWSERS_DIR)

CHROMIUM_BASE_ARGS = [
    "--enable-webgl",
    "--ignore-gpu-blocklist",
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--disable-gpu-sandbox",
]

CHROMIUM_WEBGL_CANDIDATES = [
    ("angle_egl_gpu", ["--use-gl=angle", "--use-angle=gl-egl", "--enable-features=Vulkan"] + CHROMIUM_BASE_ARGS),
    ("angle_vulkan_gpu", ["--use-gl=angle", "--use-angle=vulkan", "--enable-features=Vulkan"] + CHROMIUM_BASE_ARGS),
    ("angle_swiftshader", ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] + CHROMIUM_BASE_ARGS),
]


class Tracer:
    def __init__(self, path: Path):
        self.path = path
        self.t0 = time.perf_counter()
        self.lines = []
        self.path.write_text("", encoding="utf-8")

    def log(self, msg: str):
        line = f"[{time.perf_counter() - self.t0:6.2f}s] {msg}"
        self.lines.append(line)
        try:
            self.path.write_text("\n".join(self.lines[-80:]) + "\n", encoding="utf-8")
        except Exception:
            pass


class RangeHTTPRequestHandler(SimpleHTTPRequestHandler):
    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".js": "application/javascript; charset=utf-8",
        ".mjs": "application/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".html": "text/html; charset=utf-8",
        ".glb": "model/gltf-binary",
        ".webp": "image/webp",
        ".mp4": "video/mp4",
        ".webmanifest": "application/manifest+json",
        ".json": "application/json; charset=utf-8",
        ".svg": "image/svg+xml",
    }

    def address_string(self):
        return "127.0.0.1"

    def log_message(self, format, *args):
        pass

    def end_headers(self):
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self):
        range_hdr = self.headers.get("Range")
        if not range_hdr:
            return super().do_GET()
        path = self.translate_path(self.path)
        if not os.path.isfile(path):
            return super().do_GET()
        fsize = os.path.getsize(path)
        m = re.match(r"bytes=(\d*)-(\d*)", range_hdr)
        if not m:
            return super().do_GET()
        start = int(m.group(1)) if m.group(1) else 0
        end = int(m.group(2)) if m.group(2) else fsize - 1
        end = min(end, fsize - 1)
        if start > end or start >= fsize:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{fsize}")
            self.end_headers()
            return
        length = end - start + 1
        ctype = self.guess_type(path)
        self.send_response(206)
        self.send_header("Content-type", ctype)
        self.send_header("Content-Range", f"bytes {start}-{end}/{fsize}")
        self.send_header("Content-Length", str(length))
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(65536, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)


def start_local_server(root_dir: Path):
    handler = functools.partial(RangeHTTPRequestHandler, directory=str(root_dir))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    srv.daemon_threads = True
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    url = f"http://127.0.0.1:{port}/index.html"
    with urllib.request.urlopen(url, timeout=5) as resp:
        if resp.status != 200:
            raise RuntimeError(f"Local HTTP server returned {resp.status}")
    return srv, url


def ensure_playwright() -> dict:
    installed_now = []
    try:
        import playwright  # noqa: F401
        pw_ok = True
    except ImportError:
        pw_ok = False

    if not pw_ok:
        proc = subprocess.run(
            [sys.executable, "-m", "pip", "install", "-q", "playwright", "pillow"],
            capture_output=True,
            text=True,
            timeout=75,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"pip install playwright failed: {proc.stderr[-1000:]}")
        installed_now.append("playwright")

    has_chromium = any(BROWSERS_DIR.glob("chromium-*"))
    if not has_chromium:
        proc = subprocess.run(
            [sys.executable, "-m", "playwright", "install", "chromium"],
            capture_output=True,
            text=True,
            timeout=85,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"playwright install chromium failed: {proc.stderr[-1000:]}")
        installed_now.append("chromium")

    from playwright.sync_api import sync_playwright

    for attempt in range(2):
        try:
            with sync_playwright() as p:
                b_name, b_args, renderer = pick_webgl_args(p, force_probe=True)
                b = p.chromium.launch(headless=True, args=b_args)
                ver = b.version
                b.close()
                return {
                    "playwright_ready": True,
                    "chromium_version": ver,
                    "webgl_backend": b_name,
                    "webgl_renderer": renderer,
                    "installed_now": installed_now,
                }
        except Exception as exc:
            if attempt == 0:
                subprocess.run(
                    [sys.executable, "-m", "playwright", "install-deps", "chromium"],
                    capture_output=True,
                    text=True,
                    timeout=80,
                )
                installed_now.append("chromium_deps")
            else:
                raise RuntimeError(f"Chromium failed to launch: {exc}") from exc
    raise RuntimeError("Chromium launch failed")


def pick_webgl_args(p, force_probe: bool = False):
    cache_file = PW_DIR / "webgl_backend.json"
    if force_probe and cache_file.exists():
        try:
            cache_file.unlink()
        except Exception:
            pass
    if cache_file.exists() and not force_probe:
        try:
            c = json.loads(cache_file.read_text(encoding="utf-8"))
            if c.get("args"):
                return c["name"], c["args"], c.get("renderer", "cached")
        except Exception:
            pass

    for name, args in CHROMIUM_WEBGL_CANDIDATES:
        try:
            b = p.chromium.launch(headless=True, args=args)
            ctx = b.new_context(viewport={"width": 320, "height": 240})
            pg = ctx.new_page()
            info = pg.evaluate(
                """() => {
                    const c = document.createElement('canvas');
                    const gl = c.getContext('webgl2') || c.getContext('webgl');
                    if (!gl) return {ok: false, renderer: ''};
                    const ext = gl.getExtension('WEBGL_debug_renderer_info');
                    const r = ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : gl.getParameter(gl.RENDERER);
                    return {ok: true, renderer: String(r || '')};
                }"""
            )
            ctx.close()
            b.close()
            if info.get("ok"):
                rstr = info.get("renderer", "")
                is_sw = any(k in rstr.lower() for k in ("swiftshader", "llvmpipe", "softpipe")) or not rstr
                if name != "angle_swiftshader" and is_sw:
                    continue
                cache_file.write_text(
                    json.dumps({"name": name, "args": args, "renderer": rstr}, indent=2) + "\n",
                    encoding="utf-8",
                )
                return name, args, rstr
        except Exception:
            continue
    fb_name, fb_args = CHROMIUM_WEBGL_CANDIDATES[-1]
    cache_file.write_text(
        json.dumps({"name": fb_name, "args": fb_args, "renderer": "SwiftShader"}, indent=2) + "\n",
        encoding="utf-8",
    )
    return fb_name, fb_args, "SwiftShader"


def capture_png(page, cdp=None, wait_raf: bool = True) -> bytes:
    if wait_raf:
        try:
            page.evaluate("() => new Promise(r => requestAnimationFrame(() => r(true)))")
        except Exception:
            pass
    if cdp is not None:
        try:
            res = cdp.send("Page.captureScreenshot", {"format": "png", "fromSurface": True})
            return base64.b64decode(res["data"])
        except Exception:
            pass
    return page.screenshot(type="png", animations="disabled", timeout=20000)


def check_non_blank_canvas(png_bytes: bytes) -> dict:
    from PIL import Image
    import numpy as np

    im = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    arr = np.asarray(im, dtype=np.float32)
    h, w, _ = arr.shape
    crop = arr[int(h * 0.18) : int(h * 0.78), int(w * 0.12) : int(w * 0.65), :]
    std_rgb = float(crop.std())
    mean_rgb = float(crop.mean())
    return {
        "mean_rgb": round(mean_rgb, 2),
        "std_rgb": round(std_rgb, 2),
        "non_blank": std_rgb > 4.0 and mean_rgb > 3.0,
    }


def compute_diff(png_a: bytes, png_b: bytes) -> dict:
    from PIL import Image, ImageChops
    import numpy as np

    im_a = Image.open(io.BytesIO(png_a)).convert("RGB")
    im_b = Image.open(io.BytesIO(png_b)).convert("RGB")
    if im_b.size != im_a.size:
        im_b = im_b.resize(im_a.size, Image.Resampling.BILINEAR)
    diff = ImageChops.difference(im_a, im_b)
    arr = np.asarray(diff, dtype=np.float32)
    mean_abs = float(arr.mean())
    pct_changed = float((arr.max(axis=2) > 8.0).mean() * 100.0)
    return {
        "mean_abs_diff": round(mean_abs, 2),
        "pct_changed_pixels": round(pct_changed, 2),
        "pass": pct_changed > 3.0,
    }


def save_png(png_bytes: bytes, dest: Path) -> dict:
    from PIL import Image

    dest.parent.mkdir(parents=True, exist_ok=True)
    im = Image.open(io.BytesIO(png_bytes)).convert("RGB")
    im.save(dest, format="PNG", compress_level=3)
    return {
        "file": dest.name,
        "size": [im.width, im.height],
        "kb": round(dest.stat().st_size / 1024.0, 1),
    }


def fast_click(page, selector: str):
    loc = page.locator(selector).first
    loc.wait_for(state="attached", timeout=15000)
    loc.evaluate("el => { el.scrollIntoView({block: 'nearest'}); el.click(); }")


def check_dock_buttons(page) -> dict:
    return page.evaluate(
        """() => {
            const vw = window.innerWidth;
            const vh = window.innerHeight;
            const btns = Array.from(document.querySelectorAll('.dock button'));
            const clipped = [];
            for (const b of btns) {
                const st = getComputedStyle(b);
                if (st.display === 'none' || st.visibility === 'hidden') continue;
                const r = b.getBoundingClientRect();
                const ok = r.width > 0 && r.height > 0 && r.left >= -0.5 && r.top >= -0.5 && r.right <= vw + 0.5 && r.bottom <= vh + 0.5;
                if (!ok) {
                    clipped.push({
                        id: b.id || b.textContent.trim().slice(0, 20),
                        rect: {l: Math.round(r.left), t: Math.round(r.top), r: Math.round(r.right), b: Math.round(r.bottom), w: Math.round(r.width), h: Math.round(r.height)},
                        vw, vh
                    });
                }
            }
            return { total: btns.length, clipped_count: clipped.length, clipped, pass: btns.length > 0 && clipped.length === 0 };
        }"""
    )


def check_overflow(page) -> dict:
    return page.evaluate(
        """() => {
            const sw = document.documentElement.scrollWidth;
            const iw = window.innerWidth;
            return { scrollWidth: sw, innerWidth: iw, pass: sw <= iw };
        }"""
    )


def check_gallery_modal(page, cdp, tr: Tracer, screenshot_dest: Path | None = None) -> dict:
    tr.log("gallery: open")
    fast_click(page, "#btn-gallery")
    page.wait_for_function(
        "() => { const m = document.getElementById('gallery-modal'); return m && !m.classList.contains('hidden'); }",
        polling=200,
        timeout=12000,
    )
    page.evaluate(
        "() => { const img = document.querySelector('#gallery-modal .tab-panel.active img'); if (img) img.scrollIntoView({block: 'center'}); }"
    )
    page.wait_for_function(
        """() => {
            const img = document.querySelector('#gallery-modal .tab-panel.active img');
            return Boolean(img && img.complete && img.naturalWidth > 0);
        }""",
        polling=200,
        timeout=25000,
    )
    page.wait_for_timeout(150)
    info = page.evaluate(
        """() => {
            const hdr = document.querySelector('#gallery-modal .modal-header');
            const title = document.getElementById('gallery-title');
            const closeBtn = document.querySelector('#gallery-modal .modal-header .btn-icon');
            const img = document.querySelector('#gallery-modal .tab-panel.active img');
            const hr = hdr ? hdr.getBoundingClientRect() : null;
            const tr = title ? title.getBoundingClientRect() : null;
            const cr = closeBtn ? closeBtn.getBoundingClientRect() : null;
            return {
                headerHeight: hr ? Math.round(hr.height * 10) / 10 : 0,
                titleHeight: tr ? Math.round(tr.height * 10) / 10 : 0,
                closeInsideViewport: Boolean(cr && cr.right <= window.innerWidth + 0.5 && cr.left >= 0),
                imgSrc: img ? img.src : '',
                imgNaturalWidth: img ? img.naturalWidth : 0,
                imgNaturalHeight: img ? img.naturalHeight : 0,
                imgEndsWithWebp: Boolean(img && img.src.endsWith('.webp')),
            };
        }"""
    )
    shot_meta = None
    if screenshot_dest is not None:
        tr.log(f"gallery: capture {screenshot_dest.name}")
        shot_meta = save_png(capture_png(page, cdp, wait_raf=False), screenshot_dest)
    fast_click(page, '[data-close-modal="gallery-modal"]')
    page.wait_for_timeout(100)
    passed = (
        info["headerHeight"] <= 60
        and info["titleHeight"] <= 34
        and info["closeInsideViewport"]
        and info["imgNaturalWidth"] == 1920
        and info["imgNaturalHeight"] == 1080
        and info["imgEndsWithWebp"]
    )
    info["pass"] = passed
    if shot_meta:
        info["screenshot"] = shot_meta
    tr.log(f"gallery: done pass={passed}")
    return info


def attach_listeners(page, console_errors, page_errors, http_errors, tr: Tracer):
    page.on("console", lambda m: (console_errors.append(m.text[:240]), tr.log(f"CONSOLE_ERR: {m.text[:140]}")) if m.type == "error" else None)
    page.on("pageerror", lambda e: (page_errors.append(str(e)[:240]), tr.log(f"PAGE_ERR: {str(e)[:140]}")) )
    page.on("response", lambda r: (http_errors.append({"status": r.status, "url": r.url}), tr.log(f"HTTP_{r.status}: {r.url[:100]}")) if r.status >= 400 else None)


def maybe_switch_sw_quality(page, renderer: str, tr: Tracer):
    """On headless software SwiftShader WebGL, after verifying default high-tier boot,
    switch Desktop 'high' -> 'medium' (keeps 2x DPR, full KTX2 PBR + PMREM, drops 2048px CPU shadow pass)."""
    if any(k in renderer.lower() for k in ("swiftshader", "llvmpipe")):
        qt = page.evaluate("() => window.__CRS518_DEBUG__?.qualityTier")
        if qt == "high":
            fast_click(page, "#btn-quality")
            page.wait_for_timeout(120)
            tr.log("software-webgl: switched high -> medium for responsive screenshot capture")


def wait_overlay_gone(page):
    try:
        page.wait_for_function(
            "() => { const el = document.getElementById('loading-overlay'); return !el || parseFloat(getComputedStyle(el).opacity) <= 0.02; }",
            polling=150,
            timeout=5000,
        )
    except Exception:
        page.wait_for_timeout(450)


def run_desktop_1440_a(url: str, job_dir: Path, tr: Tracer) -> dict:
    from playwright.sync_api import sync_playwright

    failures, console_errors, page_errors, http_errors = [], [], [], []
    with sync_playwright() as p:
        b_name, b_args, renderer = pick_webgl_args(p)
        tr.log(f"launch desktop_1440_a backend={b_name}")
        browser = p.chromium.launch(headless=True, args=b_args)
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1, is_mobile=False, has_touch=False)
        page = ctx.new_page()
        cdp = ctx.new_cdp_session(page)
        attach_listeners(page, console_errors, page_errors, http_errors, tr)

        t0 = time.perf_counter()
        tr.log(f"goto {url}")
        page.goto(url, wait_until="commit", timeout=30000)
        tr.log("waiting loaded===true")
        page.wait_for_function("() => Boolean(window.__CRS518_DEBUG__ && window.__CRS518_DEBUG__.loaded === true)", polling=200, timeout=45000)
        load_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        tr.log(f"loaded=true in {load_ms}ms")
        page.wait_for_timeout(200)

        dbg_init = page.evaluate("() => window.__CRS518_DEBUG__")
        overflow = check_overflow(page)
        dock_chk = check_dock_buttons(page)
        tr.log(f"init: aniso={dbg_init.get('maxAnisotropy')} nodes={dbg_init.get('nodeCount')} vo={dbg_init.get('viewOffsetActive')} dock_pass={dock_chk['pass']}")

        maybe_switch_sw_quality(page, renderer, tr)

        vo_open_init = bool(dbg_init.get("viewOffsetActive"))
        fast_click(page, "#btn-sidebar-toggle")
        page.wait_for_timeout(150)
        vo_closed = bool(page.evaluate("() => window.__CRS518_DEBUG__.viewOffsetActive"))
        sidebar_is_collapsed = bool(page.evaluate("() => document.getElementById('sidebar').classList.contains('collapsed')"))
        fast_click(page, "#btn-sidebar-toggle")
        page.wait_for_timeout(150)
        vo_reopened = bool(page.evaluate("() => window.__CRS518_DEBUG__.viewOffsetActive"))
        vo_ok = vo_open_init and (not vo_closed) and sidebar_is_collapsed and vo_reopened

        ctex_list = dbg_init.get("canvasTextures") or []
        all_flip_y_false = len(ctex_list) > 0 and all(t.get("flipY") is False for t in ctex_list)
        max_aniso = int(dbg_init.get("maxAnisotropy") or 0)
        audio_muted = bool(dbg_init.get("audioMuted"))
        node_count = int(dbg_init.get("nodeCount") or 0)

        tr.log("explode -> 100%")
        fast_click(page, "#btn-exploded")
        page.wait_for_function("() => window.__CRS518_DEBUG__.explodePct >= 99", polling=200, timeout=15000)
        page.wait_for_timeout(150)
        png_exploded = capture_png(page, cdp)
        shot_exploded = save_png(png_exploded, job_dir / "desktop_1440_exploded.png")
        tr.log(f"saved desktop_1440_exploded.png ({shot_exploded['kb']} KB)")

        tr.log("assembled -> 0%")
        fast_click(page, "#btn-assembled")
        page.wait_for_function("() => window.__CRS518_DEBUG__.explodePct <= 1", polling=200, timeout=15000)
        page.wait_for_timeout(150)
        png_assembled = capture_png(page, cdp)
        shot_assembled = save_png(png_assembled, job_dir / "desktop_1440_assembled.png")
        tr.log(f"saved desktop_1440_assembled.png ({shot_assembled['kb']} KB)")

        canvas_render_chk = check_non_blank_canvas(png_assembled)
        explode_diff = compute_diff(png_assembled, png_exploded)
        tr.log(f"diff={explode_diff}")

        ctx.close()
        browser.close()

    if console_errors: failures.append(f"console_errors={console_errors}")
    if page_errors: failures.append(f"page_errors={page_errors}")
    if http_errors: failures.append(f"http_errors={http_errors}")
    if not overflow["pass"]: failures.append(f"horizontal_overflow={overflow}")
    if not canvas_render_chk["non_blank"]: failures.append(f"blank_canvas={canvas_render_chk}")
    if not vo_ok: failures.append(f"viewOffset failed: open={vo_open_init}, closed={vo_closed}, reopened={vo_reopened}")
    if max_aniso < 4: failures.append(f"maxAnisotropy={max_aniso} < 4")
    if not all_flip_y_false: failures.append(f"canvasTextures flipY not all false: {ctex_list}")
    if not audio_muted: failures.append("audioMuted not true by default")
    if node_count < 25: failures.append(f"nodeCount={node_count} < 25")
    if not dock_chk["pass"]: failures.append(f"dock buttons clipped: {dock_chk['clipped']}")
    if not explode_diff["pass"]: failures.append(f"explode pixel diff <= 3%: {explode_diff}")

    return {
        "pass": len(failures) == 0,
        "viewport": [1440, 900],
        "dpr": dbg_init.get("dpr"),
        "load_ms": load_ms,
        "console_errors": len(console_errors),
        "page_errors": len(page_errors),
        "http_errors": len(http_errors),
        "overflow": overflow,
        "canvas_render": canvas_render_chk,
        "view_offset": {"open": vo_open_init, "closed": vo_closed, "reopened": vo_reopened, "pass": vo_ok},
        "max_anisotropy": max_aniso,
        "all_canvas_textures_flipY_false": all_flip_y_false,
        "canvas_textures": ctex_list,
        "audio_muted_default": audio_muted,
        "node_count": node_count,
        "dock_buttons": {"total": dock_chk["total"], "clipped_count": dock_chk["clipped_count"], "pass": dock_chk["pass"]},
        "explode_diff": explode_diff,
        "screenshots": [shot_exploded, shot_assembled],
        "failures": failures,
    }


def run_desktop_1440_b(url: str, job_dir: Path, tr: Tracer) -> dict:
    from playwright.sync_api import sync_playwright

    failures, console_errors, page_errors, http_errors = [], [], [], []
    with sync_playwright() as p:
        b_name, b_args, renderer = pick_webgl_args(p)
        tr.log(f"launch desktop_1440_b backend={b_name}")
        browser = p.chromium.launch(headless=True, args=b_args)
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=1, is_mobile=False, has_touch=False)
        page = ctx.new_page()
        cdp = ctx.new_cdp_session(page)
        attach_listeners(page, console_errors, page_errors, http_errors, tr)

        page.goto(url, wait_until="commit", timeout=30000)
        page.wait_for_function("() => Boolean(window.__CRS518_DEBUG__ && window.__CRS518_DEBUG__.loaded === true)", polling=200, timeout=45000)
        tr.log("loaded=true")
        page.wait_for_timeout(150)
        maybe_switch_sw_quality(page, renderer, tr)

        # Select ASIC_Marvell_98DX8525
        fast_click(page, '.part-row[data-part-id="ASIC_Marvell_98DX8525"]')
        page.wait_for_timeout(150)
        sel_info = page.evaluate(
            """() => ({
                selectedPartId: window.__CRS518_DEBUG__.selectedPartId,
                detailTitle: (document.getElementById('detail-title')?.textContent || '').trim(),
            })"""
        )
        select_ok = sel_info["selectedPartId"] == "ASIC_Marvell_98DX8525" and ("98DX8525" in sel_info["detailTitle"] or "Marvell" in sel_info["detailTitle"])
        tr.log(f"selected={sel_info}")

        # Open Schema & L3HW modal -> SVG check -> screenshot -> Hot-Swap PSU2 -> FAULT check -> close
        tr.log("open lab-modal")
        fast_click(page, "#btn-lab")
        page.wait_for_function("() => !document.getElementById('lab-modal').classList.contains('hidden')", polling=200, timeout=10000)
        page.wait_for_timeout(150)
        svg_info = page.evaluate(
            """() => {
                const svg = document.getElementById('crs518-block-svg');
                const r = svg ? svg.getBoundingClientRect() : null;
                return { exists: Boolean(svg), width: r ? Math.round(r.width) : 0, height: r ? Math.round(r.height) : 0 };
            }"""
        )
        shot_schematic = save_png(capture_png(page, cdp, wait_raf=False), job_dir / "desktop_1440_schematic.png")
        tr.log(f"saved desktop_1440_schematic.png ({shot_schematic['kb']} KB)")
        svg_ok = svg_info["exists"] and svg_info["width"] > 200 and svg_info["height"] > 100

        fast_click(page, '[data-modal-tab="lab-hotswap"]')
        page.wait_for_timeout(100)
        fast_click(page, "#lab-psu2")
        page.wait_for_timeout(150)
        hs_info = page.evaluate(
            """() => {
                const tel = window.__CRS518_DEBUG__.telemetry;
                return {
                    psu2Present: tel.power.psu2.present,
                    psu1Present: tel.power.psu1.present,
                    redundancyState: tel.power.redundancyState,
                    fault: tel.fault,
                    teleStatusText: (document.getElementById('tele-status')?.textContent || '').trim(),
                };
            }"""
        )
        hotswap_ok = (hs_info["psu2Present"] is False) and (hs_info["fault"] is True) and (hs_info["teleStatusText"] == "ALARM")
        tr.log(f"hotswap_psu2={hs_info}")
        fast_click(page, '[data-close-modal="lab-modal"]')
        page.wait_for_timeout(100)

        # Gallery modal
        gallery_info = check_gallery_modal(page, cdp, tr, screenshot_dest=job_dir / "desktop_1440_gallery.png")

        ctx.close()
        browser.close()

    if console_errors: failures.append(f"console_errors={console_errors}")
    if page_errors: failures.append(f"page_errors={page_errors}")
    if http_errors: failures.append(f"http_errors={http_errors}")
    if not select_ok: failures.append(f"part selection failed: {sel_info}")
    if not svg_ok: failures.append(f"SVG schematic check failed: {svg_info}")
    if not hotswap_ok: failures.append(f"Hot-swap PSU2 failed: {hs_info}")
    if not gallery_info["pass"]: failures.append(f"Gallery modal failed: {gallery_info}")

    return {
        "pass": len(failures) == 0,
        "console_errors": len(console_errors),
        "page_errors": len(page_errors),
        "http_errors": len(http_errors),
        "part_select": {**sel_info, "pass": select_ok},
        "schematic_svg": {**svg_info, "pass": svg_ok},
        "hotswap_psu2": {**hs_info, "pass": hotswap_ok},
        "gallery_modal": gallery_info,
        "screenshots": [shot_schematic, gallery_info.get("screenshot")],
        "failures": failures,
    }


def run_desktop_1280(url: str, job_dir: Path, tr: Tracer) -> dict:
    from playwright.sync_api import sync_playwright

    failures, c2, p2, h2 = [], [], [], []
    with sync_playwright() as p:
        b_name, b_args, renderer = pick_webgl_args(p)
        tr.log(f"launch desktop_1280 backend={b_name}")
        browser = p.chromium.launch(headless=True, args=b_args)
        ctx = browser.new_context(viewport={"width": 1280, "height": 800}, device_scale_factor=1, is_mobile=False, has_touch=False)
        page = ctx.new_page()
        cdp = ctx.new_cdp_session(page)
        attach_listeners(page, c2, p2, h2, tr)

        t0 = time.perf_counter()
        page.goto(url, wait_until="commit", timeout=30000)
        page.wait_for_function("() => Boolean(window.__CRS518_DEBUG__ && window.__CRS518_DEBUG__.loaded === true)", polling=200, timeout=45000)
        load_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        tr.log(f"loaded=true in {load_ms}ms")
        wait_overlay_gone(page)

        dbg = page.evaluate("() => window.__CRS518_DEBUG__")
        ov = check_overflow(page)
        dock = check_dock_buttons(page)
        vo = bool(dbg.get("viewOffsetActive"))
        maybe_switch_sw_quality(page, renderer, tr)

        clearance = page.evaluate(
            """() => {
                const sb = document.getElementById('sidebar').getBoundingClientRect();
                const hs = document.querySelector('.hotspot[data-part-id="Chassis_Base_Tray"]') || document.querySelector('.hotspot[data-part-id="ASIC_Marvell_98DX8525"]');
                const hr = hs ? hs.getBoundingClientRect() : null;
                const cx = hr ? (hr.left + hr.right) / 2 : 0;
                return {
                    sidebarLeft: Math.round(sb.left),
                    modelCenterX: Math.round(cx),
                    clearOfSidebar: Boolean(hr && cx > 40 && cx < sb.left - 10),
                };
            }"""
        )
        png = capture_png(page, cdp)
        shot = save_png(png, job_dir / "desktop_1280x800.png")
        c_blank = check_non_blank_canvas(png)
        ctx.close()
        browser.close()

    if c2: failures.append(f"console_errors={c2}")
    if p2: failures.append(f"page_errors={p2}")
    if h2: failures.append(f"http_errors={h2}")
    if not ov["pass"]: failures.append(f"horizontal_overflow={ov}")
    if not dock["pass"]: failures.append(f"dock buttons clipped: {dock['clipped']}")
    if not vo: failures.append("viewOffsetActive !== true at 1280x800")
    if not clearance["clearOfSidebar"]: failures.append(f"model hidden behind sidebar: {clearance}")
    if not c_blank["non_blank"]: failures.append(f"blank canvas: {c_blank}")

    return {
        "pass": len(failures) == 0,
        "viewport": [1280, 800],
        "dpr": dbg.get("dpr"),
        "load_ms": load_ms,
        "console_errors": len(c2),
        "page_errors": len(p2),
        "http_errors": len(h2),
        "overflow": ov,
        "view_offset_active": vo,
        "sidebar_clearance": clearance,
        "dock_buttons": {"total": dock["total"], "clipped_count": dock["clipped_count"], "pass": dock["pass"]},
        "canvas_render": c_blank,
        "screenshot": shot,
        "failures": failures,
    }


def run_iphone13(url: str, job_dir: Path, tr: Tracer) -> dict:
    from playwright.sync_api import sync_playwright

    failures, c3, p3, h3 = [], [], [], []
    with sync_playwright() as p:
        b_name, b_args, renderer = pick_webgl_args(p)
        tr.log(f"launch iphone13 backend={b_name}")
        browser = p.chromium.launch(headless=True, args=b_args)
        ctx = browser.new_context(
            viewport={"width": 390, "height": 844},
            device_scale_factor=2,
            is_mobile=True,
            has_touch=True,
            user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1",
        )
        page = ctx.new_page()
        cdp = ctx.new_cdp_session(page)
        attach_listeners(page, c3, p3, h3, tr)

        t0 = time.perf_counter()
        page.goto(url, wait_until="commit", timeout=30000)
        page.wait_for_function("() => Boolean(window.__CRS518_DEBUG__ && window.__CRS518_DEBUG__.loaded === true)", polling=200, timeout=45000)
        load_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        tr.log(f"loaded=true in {load_ms}ms")
        wait_overlay_gone(page)

        dbg = page.evaluate("() => window.__CRS518_DEBUG__")
        ov = check_overflow(page)
        dpr = dbg.get("dpr")
        vo = bool(dbg.get("viewOffsetActive"))
        sb_init_collapsed = bool(page.evaluate("() => document.getElementById('sidebar').classList.contains('collapsed')"))

        png = capture_png(page, cdp)
        shot = save_png(png, job_dir / "iphone13_390x844.png")
        c_blank = check_non_blank_canvas(png)

        # Open & close mobile bottom sheet
        fast_click(page, "#btn-sidebar-toggle")
        page.wait_for_timeout(250)
        bs_open = page.evaluate(
            """() => {
                const sb = document.getElementById('sidebar');
                const r = sb.getBoundingClientRect();
                return {
                    collapsed: sb.classList.contains('collapsed'),
                    left: Math.round(r.left),
                    right: Math.round(r.right),
                    width: Math.round(r.width),
                    height: Math.round(r.height),
                    fitsWidth: r.left >= 0 && r.right <= window.innerWidth + 0.5,
                    scrollWidth: document.documentElement.scrollWidth,
                    innerWidth: window.innerWidth,
                };
            }"""
        )
        fast_click(page, "#btn-sidebar-close")
        page.wait_for_timeout(200)
        bs_closed_again = bool(page.evaluate("() => document.getElementById('sidebar').classList.contains('collapsed')"))
        bottom_sheet_ok = (
            sb_init_collapsed
            and (not bs_open["collapsed"])
            and bs_open["fitsWidth"]
            and bs_open["scrollWidth"] <= bs_open["innerWidth"]
            and bs_closed_again
        )

        gal = check_gallery_modal(page, cdp, tr, screenshot_dest=None)
        ctx.close()
        browser.close()

    if c3: failures.append(f"console_errors={c3}")
    if p3: failures.append(f"page_errors={p3}")
    if h3: failures.append(f"http_errors={h3}")
    if not ov["pass"]: failures.append(f"horizontal_overflow={ov}")
    if abs(float(dpr or 0) - 2.0) > 0.01: failures.append(f"dpr={dpr} != 2")
    if vo: failures.append("viewOffsetActive !== false on iPhone 13")
    if not bottom_sheet_ok: failures.append(f"bottom-sheet check failed: init={sb_init_collapsed}, open={bs_open}, closed_again={bs_closed_again}")
    if not gal["pass"]: failures.append(f"gallery check failed: {gal}")
    if not c_blank["non_blank"]: failures.append(f"blank canvas: {c_blank}")

    return {
        "pass": len(failures) == 0,
        "viewport": [390, 844],
        "dpr": dpr,
        "load_ms": load_ms,
        "console_errors": len(c3),
        "page_errors": len(p3),
        "http_errors": len(h3),
        "overflow": ov,
        "view_offset_active": vo,
        "bottom_sheet": {"init_collapsed": sb_init_collapsed, "open": bs_open, "closed_again": bs_closed_again, "pass": bottom_sheet_ok},
        "gallery_modal": gal,
        "canvas_render": c_blank,
        "screenshot": shot,
        "failures": failures,
    }


def run_pixel7(url: str, job_dir: Path, tr: Tracer) -> dict:
    from playwright.sync_api import sync_playwright

    failures, c4, p4, h4 = [], [], [], []
    with sync_playwright() as p:
        b_name, b_args, renderer = pick_webgl_args(p)
        tr.log(f"launch pixel7 backend={b_name}")
        browser = p.chromium.launch(headless=True, args=b_args)
        ctx = browser.new_context(
            viewport={"width": 412, "height": 915},
            device_scale_factor=2,
            is_mobile=True,
            has_touch=True,
            user_agent="Mozilla/5.0 (Linux; Android 14; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
        )
        page = ctx.new_page()
        cdp = ctx.new_cdp_session(page)
        attach_listeners(page, c4, p4, h4, tr)

        t0 = time.perf_counter()
        page.goto(url, wait_until="commit", timeout=30000)
        page.wait_for_function("() => Boolean(window.__CRS518_DEBUG__ && window.__CRS518_DEBUG__.loaded === true)", polling=200, timeout=45000)
        load_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        tr.log(f"loaded=true in {load_ms}ms")
        wait_overlay_gone(page)

        dbg = page.evaluate("() => window.__CRS518_DEBUG__")
        ov = check_overflow(page)
        dpr = dbg.get("dpr")
        vo = bool(dbg.get("viewOffsetActive"))

        png_asm = capture_png(page, cdp)
        c_blank = check_non_blank_canvas(png_asm)

        tr.log("pixel7 explode -> 100%")
        fast_click(page, "#btn-exploded")
        page.wait_for_function("() => window.__CRS518_DEBUG__.explodePct >= 99", polling=200, timeout=15000)
        page.wait_for_timeout(200)
        png_exp = capture_png(page, cdp)
        shot = save_png(png_exp, job_dir / "pixel7_412x915.png")
        px_diff = compute_diff(png_asm, png_exp)
        tr.log(f"pixel7 diff={px_diff}")

        fast_click(page, "#btn-assembled")
        page.wait_for_function("() => window.__CRS518_DEBUG__.explodePct <= 1", polling=200, timeout=15000)
        final_pct = page.evaluate("() => window.__CRS518_DEBUG__.explodePct")
        ctx.close()
        browser.close()

    if c4: failures.append(f"console_errors={c4}")
    if p4: failures.append(f"page_errors={p4}")
    if h4: failures.append(f"http_errors={h4}")
    if not ov["pass"]: failures.append(f"horizontal_overflow={ov}")
    if abs(float(dpr or 0) - 2.0) > 0.01: failures.append(f"dpr={dpr} != 2")
    if vo: failures.append("viewOffsetActive !== false on Pixel 7")
    if not px_diff["pass"] or final_pct > 1: failures.append(f"explode/assembled failed: diff={px_diff}, final_pct={final_pct}")
    if not c_blank["non_blank"]: failures.append(f"blank canvas: {c_blank}")

    return {
        "pass": len(failures) == 0,
        "viewport": [412, 915],
        "dpr": dpr,
        "load_ms": load_ms,
        "console_errors": len(c4),
        "page_errors": len(p4),
        "http_errors": len(h4),
        "overflow": ov,
        "view_offset_active": vo,
        "explode_diff": px_diff,
        "assembled_return_pct": final_pct,
        "canvas_render": c_blank,
        "screenshot": shot,
        "failures": failures,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", required=True, choices=["setup", "desktop_1440_a", "desktop_1440_b", "desktop_1280", "iphone13", "pixel7"])
    ap.add_argument("--job-dir", required=True)
    args = ap.parse_args()
    job_dir = Path(args.job_dir)
    job_dir.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    tr = Tracer(PW_DIR / f"trace_{args.phase}.txt")
    tr.log(f"start phase={args.phase}")

    if args.phase == "setup":
        env_info = ensure_playwright()
        out = {"phase": "setup", "status": "ok", "duration_sec": round(time.time() - t0, 2), "env": env_info}
        (job_dir / "setup_results.json").write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
        print("[CRS518_PW_SETUP]", json.dumps(out))
        return

    srv, url = start_local_server(SITE_DIR)
    tr.log(f"local server ready at {url}")
    try:
        runners = {
            "desktop_1440_a": run_desktop_1440_a,
            "desktop_1440_b": run_desktop_1440_b,
            "desktop_1280": run_desktop_1280,
            "iphone13": run_iphone13,
            "pixel7": run_pixel7,
        }
        res = runners[args.phase](url, job_dir, tr)
        out = {"phase": args.phase, "status": "ok", "duration_sec": round(time.time() - t0, 2), "result": res}
        (job_dir / f"{args.phase}_results.json").write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
        tr.log(f"done pass={res['pass']} in {out['duration_sec']}s")
        print(f"[CRS518_PW_{args.phase.upper()}]", json.dumps({"pass": res["pass"], "duration_sec": out["duration_sec"]}))
    finally:
        srv.shutdown()
        srv.server_close()


if __name__ == "__main__":
    main()
'''


def _make_stage_and_setup_bpy(bundle_b64: str, large_shas: dict[str, str], uploaded_large: dict[str, str]) -> str:
    return f"""
import base64, hashlib, io, json, os, shutil, subprocess, sys, zipfile
from pathlib import Path

PW_DIR = Path("/content/crs518_pw")
SITE_DIR = PW_DIR / "site"
PW_DIR.mkdir(parents=True, exist_ok=True)
SITE_DIR.mkdir(parents=True, exist_ok=True)

def get_job_dir():
    last = sys.argv[-1] if len(sys.argv) > 1 else ""
    if last and os.path.isdir(last):
        d = Path(last)
    elif last and os.path.dirname(last):
        d = Path(os.path.dirname(last))
    else:
        d = PW_DIR / "out"
    d.mkdir(parents=True, exist_ok=True)
    return d

def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

job_dir = get_job_dir()

bundle_bytes = base64.b64decode({bundle_b64!r})
with zipfile.ZipFile(io.BytesIO(bundle_bytes), "r") as zf:
    zf.extractall(SITE_DIR)

large_candidates = {LARGE_BINARY_ASSETS!r}
large_shas = {large_shas!r}
uploaded_large = {uploaded_large!r}
missing_large = []
for rel, cands in large_candidates.items():
    dest = SITE_DIR / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    want_sha = large_shas[rel]
    found = False
    if dest.is_file() and sha256_file(dest) == want_sha:
        found = True
    else:
        for c in cands:
            cp = Path(c)
            if cp.is_file() and sha256_file(cp) == want_sha:
                if cp.resolve() != dest.resolve():
                    shutil.copy2(cp, dest)
                found = True
                break
    if not found and rel in uploaded_large:
        dest.write_bytes(base64.b64decode(uploaded_large[rel]))
        found = sha256_file(dest) == want_sha
    if not found:
        missing_large.append(rel)

if missing_large:
    raise RuntimeError("NEEDS_LARGE_UPLOAD:" + json.dumps(missing_large))

worker_path = PW_DIR / "pw_worker.py"
worker_path.write_text({PW_WORKER_SCRIPT!r}, encoding="utf-8")

sys_py = shutil.which("python3") or "/usr/bin/python3"
env = os.environ.copy()
env["PLAYWRIGHT_BROWSERS_PATH"] = "/content/pw_browsers"
env["PYTHONUNBUFFERED"] = "1"
proc = subprocess.run(
    [sys_py, str(worker_path), "--phase", "setup", "--job-dir", str(job_dir)],
    env=env,
    capture_output=True,
    text=True,
    timeout=90,
)
if proc.returncode != 0:
    tail = "\\n".join((proc.stdout + "\\n" + proc.stderr).splitlines()[-40:])
    raise RuntimeError(f"Playwright setup failed (rc={{proc.returncode}}):\\n{{tail}}")
"""


def _make_phase_runner_bpy(phase: str) -> str:
    return f"""
import os, shutil, subprocess, sys
from pathlib import Path

PW_DIR = Path("/content/crs518_pw")
worker_path = PW_DIR / "pw_worker.py"
trace_path = PW_DIR / "trace_{phase}.txt"

def _reap_zombies():
    for pat in ("chrome-headless-shell", "chromium"):
        try:
            subprocess.run(["pkill", "-9", "-f", pat], capture_output=True, timeout=5)
        except Exception:
            pass

def get_job_dir():
    last = sys.argv[-1] if len(sys.argv) > 1 else ""
    if last and os.path.isdir(last):
        d = Path(last)
    elif last and os.path.dirname(last):
        d = Path(os.path.dirname(last))
    else:
        d = PW_DIR / "out"
    d.mkdir(parents=True, exist_ok=True)
    return d

_reap_zombies()
job_dir = get_job_dir()
sys_py = shutil.which("python3") or "/usr/bin/python3"
env = os.environ.copy()
env["PLAYWRIGHT_BROWSERS_PATH"] = "/content/pw_browsers"
env["PYTHONUNBUFFERED"] = "1"
try:
    proc = subprocess.run(
        [sys_py, str(worker_path), "--phase", {phase!r}, "--job-dir", str(job_dir)],
        env=env,
        capture_output=True,
        text=True,
        timeout=92,
    )
except subprocess.TimeoutExpired as exc:
    _reap_zombies()
    tr = trace_path.read_text(encoding="utf-8")[-2000:] if trace_path.exists() else "(no trace)"
    raise RuntimeError(f"Playwright phase={phase} timed out after 92s\\n--- TRACE ---\\n{{tr}}") from exc
finally:
    _reap_zombies()
if proc.returncode != 0:
    tr = trace_path.read_text(encoding="utf-8")[-1500:] if trace_path.exists() else ""
    tail = "\\n".join((proc.stdout + "\\n" + proc.stderr).splitlines()[-35:])
    raise RuntimeError(f"Playwright phase={phase} failed (rc={{proc.returncode}}):\\n{{tail}}\\n--- TRACE ---\\n{{tr}}")
"""


def main() -> int:
    t0 = time.time()
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)

    bundle_b64 = _build_bundle_zip_b64()
    large_shas = {rel: _sha256(PROJECT_DIR / rel) for rel in LARGE_BINARY_ASSETS}

    client = BlenderWorkerClient(timeout=180)
    worker_status = client.status()
    if worker_status.get("status") != "ok":
        raise RuntimeError(f"Colab worker not healthy: {worker_status}")

    # Phase 0: Stage bundle & verify Playwright + Chromium
    uploaded_large: dict[str, str] = {}
    setup_res: dict[str, Any] = {}
    for attempt in range(2):
        bpy_src = _make_stage_and_setup_bpy(bundle_b64, large_shas, uploaded_large)
        setup_res = client.render(
            session_id=SESSION_ID,
            bpy_script=bpy_src,
            mode="preview",
            reset_scene=True,
            width=64,
            height=64,
            samples=1,
            download_artifacts=False,
        )
        blob = json.dumps(setup_res)
        if setup_res.get("status") == "ok" and not setup_res.get("script_error"):
            break
        if "NEEDS_LARGE_UPLOAD:" in blob and attempt == 0:
            for rel in LARGE_BINARY_ASSETS:
                uploaded_large[rel] = base64.b64encode((PROJECT_DIR / rel).read_bytes()).decode("ascii")
            continue
        raise RuntimeError(f"Playwright setup failed: {setup_res}")

    setup_job_id = setup_res.get("job_id", "")
    setup_json_path = WORK_DIR / "setup_results.json"
    client.download_file(SESSION_ID, f"/files/{setup_job_id}/setup_results.json", dest=setup_json_path)
    setup_data = json.loads(setup_json_path.read_text(encoding="utf-8"))

    # Run each viewport/subphase in its own isolated Colab phase
    phase_results: dict[str, Any] = {}
    screenshots_local: list[str] = []
    for phase in ("desktop_1440_a", "desktop_1440_b", "desktop_1280", "iphone13", "pixel7"):
        res = client.render(
            session_id=SESSION_ID,
            bpy_script=_make_phase_runner_bpy(phase),
            mode="preview",
            reset_scene=False,
            width=64,
            height=64,
            samples=1,
            download_artifacts=False,
        )
        if res.get("status") != "ok" or res.get("script_error"):
            raise RuntimeError(f"Playwright phase={phase} failed: {res}")
        job_id = res.get("job_id", "")
        res_json_path = WORK_DIR / f"{phase}_results.json"
        client.download_file(SESSION_ID, f"/files/{job_id}/{phase}_results.json", dest=res_json_path)
        phase_data = json.loads(res_json_path.read_text(encoding="utf-8"))
        phase_results[phase] = phase_data["result"]
        for shot in PHASE_SHOTS[phase]:
            dest = SCREENSHOTS_DIR / shot
            client.download_file(SESSION_ID, f"/files/{job_id}/{shot}", dest=dest)
            screenshots_local.append(str(dest))

    # Merge desktop_1440_a + desktop_1440_b into unified desktop_1440x900
    da = phase_results["desktop_1440_a"]
    db = phase_results["desktop_1440_b"]
    d1440_failures = list(da.get("failures", [])) + list(db.get("failures", []))
    devices: dict[str, Any] = {
        "desktop_1440x900": {
            **da,
            "console_errors": da["console_errors"] + db["console_errors"],
            "page_errors": da["page_errors"] + db["page_errors"],
            "http_errors": da["http_errors"] + db["http_errors"],
            "part_select": db["part_select"],
            "schematic_svg": db["schematic_svg"],
            "hotswap_psu2": db["hotswap_psu2"],
            "gallery_modal": db["gallery_modal"],
            "screenshots": da["screenshots"] + db["screenshots"],
            "failures": d1440_failures,
            "pass": len(d1440_failures) == 0,
        },
        "desktop_1280x800": phase_results["desktop_1280"],
        "iphone13_390x844": phase_results["iphone13"],
        "pixel7_412x915": phase_results["pixel7"],
    }

    all_failures = []
    for dev_name, dev_res in devices.items():
        for f in dev_res.get("failures", []):
            all_failures.append(f"{dev_name}: {f}")

    missing_shots = [p for p in screenshots_local if not Path(p).is_file()]
    if missing_shots:
        all_failures.append(f"missing_screenshots={missing_shots}")

    final_report = {
        "schema": "crs518_playwright_e2e_v1",
        "status": "PASS" if not all_failures else "FAIL",
        "duration_sec": round(time.time() - t0, 2),
        "colab_gpu": worker_status.get("gpu"),
        "env": setup_data.get("env"),
        "devices": devices,
        "screenshots": screenshots_local,
        "failures": all_failures,
    }
    REPORT_PATH.write_text(json.dumps(final_report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(final_report, indent=2))
    return 0 if not all_failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
