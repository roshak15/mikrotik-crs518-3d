// Three.js 0.170.0 Scene, RoomEnvironment PMREM, Studio/Rim Lighting,
// Quality Tiers (Crisp 2x / Balanced / Low), Desktop Sidebar ViewOffset Compensation,
// Polar Grid + Contact Shadow & Non-Destructive Selection Highlight Ring

import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";

export const QUALITY_PRESETS = Object.freeze({
  high: {
    tier: "high",
    label: "Crisp 2x",
    maxDpr: 2.0,
    shadows: true,
    shadowRes: 2048,
    airflowParticles: 900,
    contactShadowOpacity: 0.34,
  },
  medium: {
    tier: "medium",
    label: "Balanced",
    maxDpr: 2.0,
    shadows: false,
    shadowRes: 1024,
    airflowParticles: 520,
    contactShadowOpacity: 0.56,
  },
  low: {
    tier: "low",
    label: "Low",
    maxDpr: 1.0,
    shadows: false,
    shadowRes: 512,
    airflowParticles: 240,
    contactShadowOpacity: 0.62,
  },
});

export function normalizeQualityTier(q) {
  const s = String(q || "").toLowerCase().trim();
  if (s === "high" || s === "crisp" || s === "crisp2x") return "high";
  if (s === "medium" || s === "balanced") return "medium";
  if (s === "low") return "low";
  return null;
}

export function detectDefaultQuality() {
  const params = new URLSearchParams(window.location.search);
  const explicit = normalizeQualityTier(params.get("quality"));
  if (explicit) return explicit;

  const isMobile =
    /Android|iPhone|iPad|iPod/i.test(navigator.userAgent) || window.innerWidth <= 900;
  const mem = navigator.deviceMemory || 8;
  const cores = navigator.hardwareConcurrency || 8;

  if (isMobile) {
    if (mem <= 3 || cores <= 3) return "low";
    return "medium"; // Balanced 2x DPR on modern mobile
  }
  if (mem <= 4 && cores <= 4) return "medium";
  return "high"; // Crisp 2x default on desktop
}

function easeOutCubic(t) {
  return 1 - Math.pow(1 - t, 3);
}

function makeContactShadowTexture(maxAnisotropy = 1) {
  const c = document.createElement("canvas");
  c.width = 256;
  c.height = 256;
  const ctx = c.getContext("2d");
  const grad = ctx.createRadialGradient(128, 128, 14, 128, 128, 122);
  grad.addColorStop(0.0, "rgba(0, 0, 0, 0.84)");
  grad.addColorStop(0.5, "rgba(0, 0, 0, 0.44)");
  grad.addColorStop(0.82, "rgba(0, 0, 0, 0.12)");
  grad.addColorStop(1.0, "rgba(0, 0, 0, 0.0)");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 256, 256);

  const tex = new THREE.CanvasTexture(c);
  tex.flipY = false;
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.minFilter = THREE.LinearMipmapLinearFilter;
  tex.anisotropy = maxAnisotropy;
  return tex;
}

export function createSceneController({ canvas, onWebGLError, onQualityChange }) {
  const prefersReducedMotion = Boolean(
    window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );

  let renderer = null;
  let scene = null;
  let camera = null;
  let controls = null;
  let keyLight = null;
  let contactShadowMesh = null;
  let selectionRing = null;
  let selectionRingMat = null;

  let currentQuality = detectDefaultQuality();
  let camTween = null;
  let needsRender = true;
  let lastRenderMs = 0;
  let lastSidebarWidthPx = 0;
  let viewOffsetActive = false;

  let fps = 60;
  let fpsFrames = 0;
  let fpsLastTime = performance.now();

  function requestRender() {
    needsRender = true;
  }

  function applyQualityTier(tier) {
    const resolved = normalizeQualityTier(tier) || "high";
    const preset = QUALITY_PRESETS[resolved] || QUALITY_PRESETS.high;
    currentQuality = preset.tier;

    if (renderer) {
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, preset.maxDpr));
      renderer.shadowMap.enabled = preset.shadows;
      if (preset.shadows) {
        renderer.shadowMap.type = THREE.PCFSoftShadowMap;
      }
      renderer.shadowMap.needsUpdate = true;
    }

    if (keyLight) {
      keyLight.castShadow = preset.shadows;
      if (keyLight.shadow.mapSize.x !== preset.shadowRes) {
        keyLight.shadow.mapSize.set(preset.shadowRes, preset.shadowRes);
        if (keyLight.shadow.map) {
          keyLight.shadow.map.dispose();
          keyLight.shadow.map = null;
        }
      }
    }

    if (contactShadowMesh) {
      contactShadowMesh.material.opacity = preset.contactShadowOpacity;
    }

    if (onQualityChange) onQualityChange(preset);
    requestRender();
    return currentQuality;
  }

  function cycleQualityTier() {
    const order = ["high", "medium", "low"];
    const next = order[(order.indexOf(currentQuality) + 1) % order.length];
    return applyQualityTier(next);
  }

  /**
   * Optical centering compensation when desktop right sidebar is open (>= 960px).
   * Always calls camera.clearViewOffset() when closed or on mobile (< 960px).
   */
  function updateSidebarOffset(sidebarWidthPx = 0) {
    lastSidebarWidthPx = Math.max(0, Number(sidebarWidthPx) || 0);
    if (!camera) return false;

    const w = Math.max(1, window.innerWidth);
    const h = Math.max(1, window.innerHeight);

    if (w >= 960 && lastSidebarWidthPx > 0) {
      const offsetX = Math.round(lastSidebarWidthPx * 0.45);
      camera.setViewOffset(w, h, offsetX, 0, w, h);
      viewOffsetActive = true;
    } else {
      camera.clearViewOffset();
      viewOffsetActive = false;
    }
    camera.updateProjectionMatrix();
    requestRender();
    return viewOffsetActive;
  }

  try {
    renderer = new THREE.WebGLRenderer({
      canvas,
      antialias: true,
      alpha: true,
      powerPreference: "high-performance",
    });
    const initPreset = QUALITY_PRESETS[currentQuality];
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, initPreset.maxDpr));
    renderer.setSize(window.innerWidth, window.innerHeight);
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping =
      typeof THREE.AgXToneMapping !== "undefined"
        ? THREE.AgXToneMapping
        : THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure =
      typeof THREE.AgXToneMapping !== "undefined" ? 1.06 : 1.1;
    renderer.shadowMap.enabled = initPreset.shadows;
    renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  } catch (err) {
    console.error("WebGL initialization failed:", err);
    if (onWebGLError) onWebGLError(err);
  }

  if (renderer) {
    scene = new THREE.Scene();

    // RoomEnvironment PMREM lighting for crisp brushed steel, anodized heatsink & silkscreen contrast
    const pmrem = new THREE.PMREMGenerator(renderer);
    const envTex = pmrem.fromScene(new RoomEnvironment(), 0.03).texture;
    scene.environment = envTex;
    scene.environmentIntensity = 0.88;
    pmrem.dispose();

    camera = new THREE.PerspectiveCamera(36, window.innerWidth / Math.max(1, window.innerHeight), 0.01, 20);
    camera.position.set(0.54, 0.37, 0.64);

    controls = new OrbitControls(camera, canvas);
    controls.target.set(0.0, 0.052, 0.0);
    controls.enableDamping = true;
    controls.dampingFactor = 0.075;
    controls.minDistance = 0.14;
    controls.maxDistance = 2.4;
    controls.maxPolarAngle = Math.PI * 0.54;
    controls.autoRotateSpeed = 1.0;
    controls.addEventListener("change", requestRender);
    controls.update();

    // Crisp studio 3-point + cool cyan rim light (NO bloom wash)
    const hemiLight = new THREE.HemisphereLight(0xe0ecff, 0x0b1220, 0.55);
    scene.add(hemiLight);

    const initPreset = QUALITY_PRESETS[currentQuality];
    keyLight = new THREE.DirectionalLight(0xfffaf2, 2.35);
    keyLight.position.set(0.75, 1.35, 1.05);
    keyLight.castShadow = initPreset.shadows;
    keyLight.shadow.mapSize.set(initPreset.shadowRes, initPreset.shadowRes);
    keyLight.shadow.camera.near = 0.1;
    keyLight.shadow.camera.far = 4.0;
    const sc = 0.46;
    keyLight.shadow.camera.left = -sc;
    keyLight.shadow.camera.right = sc;
    keyLight.shadow.camera.top = sc;
    keyLight.shadow.camera.bottom = -sc;
    keyLight.shadow.bias = -0.0003;
    keyLight.shadow.normalBias = 0.004;
    scene.add(keyLight);

    // Signature crisp cyan rim light separating matte white CRS lid & stainless cages from dark bg
    const rimLight = new THREE.DirectionalLight(0x38bdf8, 1.75);
    rimLight.position.set(-0.95, 0.65, -0.9);
    scene.add(rimLight);

    const fillLight = new THREE.DirectionalLight(0xdbeafe, 0.78);
    fillLight.position.set(-0.85, 0.55, 0.85);
    scene.add(fillLight);

    // Seamless shadow catcher floor + subtle polar radar grid + radial contact shadow under Y = 0
    const floorGeo = new THREE.CircleGeometry(1.15, 64);
    floorGeo.rotateX(-Math.PI / 2);
    const floorMat = new THREE.ShadowMaterial({ opacity: 0.36 });
    const floorMesh = new THREE.Mesh(floorGeo, floorMat);
    floorMesh.position.set(0, -0.002, 0);
    floorMesh.receiveShadow = true;
    scene.add(floorMesh);

    const polarGrid = new THREE.PolarGridHelper(0.62, 12, 6, 64, 0x254061, 0x15253a);
    polarGrid.position.set(0, -0.001, 0);
    if (Array.isArray(polarGrid.material)) {
      polarGrid.material.forEach((m) => {
        m.transparent = true;
        m.opacity = 0.38;
      });
    } else if (polarGrid.material) {
      polarGrid.material.transparent = true;
      polarGrid.material.opacity = 0.38;
    }
    scene.add(polarGrid);

    const maxAniso = renderer.capabilities.getMaxAnisotropy();
    const csGeo = new THREE.PlaneGeometry(0.62, 0.42);
    csGeo.rotateX(-Math.PI / 2);
    const csMat = new THREE.MeshBasicMaterial({
      map: makeContactShadowTexture(maxAniso),
      transparent: true,
      opacity: initPreset.contactShadowOpacity,
      depthWrite: false,
    });
    contactShadowMesh = new THREE.Mesh(csGeo, csMat);
    contactShadowMesh.position.set(0, 0.0004, 0);
    scene.add(contactShadowMesh);

    // Non-destructive subtle cyan selection ring positioned dynamically beneath/around selected part
    const ringGeo = new THREE.RingGeometry(0.86, 1.0, 64);
    ringGeo.rotateX(-Math.PI / 2);
    selectionRingMat = new THREE.MeshBasicMaterial({
      color: 0x38bdf8,
      transparent: true,
      opacity: 0.72,
      side: THREE.DoubleSide,
      depthWrite: false,
    });
    selectionRing = new THREE.Mesh(ringGeo, selectionRingMat);
    selectionRing.name = "CRS518_Selection_Ring";
    selectionRing.visible = false;
    scene.add(selectionRing);
  }

  function setSelectionRing(worldBox) {
    if (!selectionRing) return;
    if (!worldBox || worldBox.isEmpty()) {
      selectionRing.visible = false;
      requestRender();
      return;
    }
    const center = new THREE.Vector3();
    const size = new THREE.Vector3();
    worldBox.getCenter(center);
    worldBox.getSize(size);

    const rx = Math.max(0.032, size.x * 0.56);
    const rz = Math.max(0.032, size.z * 0.56);
    const yPos = Math.max(0.0012, worldBox.min.y - 0.002);

    selectionRing.position.set(center.x, yPos, center.z);
    selectionRing.scale.set(rx, 1, rz);
    selectionRing.visible = true;
    requestRender();
  }

  function adjustPresetForViewport(posArr, targetArr) {
    const aspect = window.innerWidth / Math.max(1, window.innerHeight);
    const pos = new THREE.Vector3(...posArr);
    const target = new THREE.Vector3(...targetArr);
    if (aspect < 0.85) {
      const factor = THREE.MathUtils.clamp(1.06 / Math.max(aspect, 0.42), 1.45, 2.25);
      const offset = pos.clone().sub(target).multiplyScalar(factor);
      pos.copy(target).add(offset);
    }
    return { pos, target };
  }

  function tweenCamera(posArr, targetArr, durationMs = 680, applyPortraitAdapt = true) {
    if (!camera || !controls) return;
    const resolved = applyPortraitAdapt
      ? adjustPresetForViewport(posArr, targetArr)
      : { pos: new THREE.Vector3(...posArr), target: new THREE.Vector3(...targetArr) };

    if (prefersReducedMotion || durationMs <= 0) {
      camera.position.copy(resolved.pos);
      controls.target.copy(resolved.target);
      controls.update();
      camTween = null;
      requestRender();
      return;
    }

    camTween = {
      startPos: camera.position.clone(),
      endPos: resolved.pos,
      startTarget: controls.target.clone(),
      endTarget: resolved.target,
      startTime: performance.now(),
      duration: durationMs,
    };
    requestRender();
  }

  function cancelCameraTween() {
    camTween = null;
  }

  function handleResize() {
    if (!renderer || !camera) return;
    const preset = QUALITY_PRESETS[currentQuality];
    camera.aspect = window.innerWidth / Math.max(1, window.innerHeight);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, preset.maxDpr));
    renderer.setSize(window.innerWidth, window.innerHeight);
    updateSidebarOffset(lastSidebarWidthPx);
    requestRender();
  }

  window.addEventListener("resize", handleResize);

  function startLoop({ onTick }) {
    let prevNow = performance.now();

    function frame(nowMs) {
      requestAnimationFrame(frame);
      if (!renderer || !scene || !camera || !controls) return;

      const dt = Math.min(0.05, Math.max(0.001, (nowMs - prevNow) * 0.001));
      prevNow = nowMs;

      fpsFrames++;
      if (nowMs - fpsLastTime >= 500) {
        fps = Math.round((fpsFrames * 1000) / (nowMs - fpsLastTime));
        fpsFrames = 0;
        fpsLastTime = nowMs;
      }

      if (document.hidden) return;

      let activeMotion = false;
      if (camTween) {
        const t = Math.min(1, (nowMs - camTween.startTime) / camTween.duration);
        const e = easeOutCubic(t);
        camera.position.lerpVectors(camTween.startPos, camTween.endPos, e);
        controls.target.lerpVectors(camTween.startTarget, camTween.endTarget, e);
        if (t >= 1) camTween = null;
        activeMotion = true;
      }

      if (selectionRing && selectionRing.visible && selectionRingMat) {
        selectionRingMat.opacity = 0.52 + 0.24 * (0.5 + 0.5 * Math.sin(nowMs * 0.0045));
      }

      const appActive = onTick ? Boolean(onTick(dt, nowMs)) : false;
      if (appActive || controls.autoRotate) {
        activeMotion = true;
      }

      controls.update();

      const heartbeat =
        !activeMotion && !prefersReducedMotion && nowMs - lastRenderMs > 180;

      if (needsRender || activeMotion || heartbeat) {
        renderer.render(scene, camera);
        lastRenderMs = nowMs;
        needsRender = false;
      }
    }

    requestAnimationFrame(frame);
  }

  return {
    renderer,
    scene,
    camera,
    controls,
    prefersReducedMotion,
    requestRender,
    applyQualityTier,
    cycleQualityTier,
    updateSidebarOffset,
    setSelectionRing,
    tweenCamera,
    cancelCameraTween,
    getQualityTier: () => currentQuality,
    getQualityConfig: () => QUALITY_PRESETS[currentQuality],
    getPixelRatio: () => (renderer ? renderer.getPixelRatio() : 1),
    getMaxAnisotropy: () => (renderer ? renderer.capabilities.getMaxAnisotropy() : 1),
    isViewOffsetActive: () => viewOffsetActive,
    getFps: () => fps,
    startLoop,
  };
}
