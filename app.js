// MikroTik CRS518-16XS-2XQ-RM — Main Interactive 3D Application Controller
// Wires Scene, Model (KTX2 + Meshopt), Switch Telemetry Sim, Dynamic Canvas Labels,
// Airflow Streamlines, Procedural WebAudio (muted=true default), Inspector UI, Modals & QA Debug Hook.

import * as THREE from "three";
import { PARTS_DATA, CAMERA_PRESETS, ROUTEROS_CLI_PRESETS } from "./hardware_data.js";
import { createInitialSwitchState, computeTelemetry } from "./src/switch-sim.js";
import { createSceneController } from "./src/scene.js";
import { createModelController } from "./src/model.js";
import { createCanvasLabelsController } from "./src/canvas-labels.js";
import { createAirflowSystem } from "./src/airflow.js";
import { createAudioFxController } from "./src/audio-fx.js";

const canvas = document.getElementById("scene-canvas");
const hotspotsLayer = document.getElementById("hotspots-layer");
const loadingOverlay = document.getElementById("loading-overlay");
const progressFill = document.getElementById("progress-fill");
const progressText = document.getElementById("progress-text");

const sidebar = document.getElementById("sidebar");
const btnSidebarToggle = document.getElementById("btn-sidebar-toggle");
const btnSidebarClose = document.getElementById("btn-sidebar-close");
const sidebarToggleIcon = document.getElementById("sidebar-toggle-icon");

const partsListEl = document.getElementById("parts-list");
const detailIndexEl = document.getElementById("detail-index");
const detailCategoryEl = document.getElementById("detail-category");
const detailTitleEl = document.getElementById("detail-title");
const detailDescEl = document.getElementById("detail-desc");
const detailSpecsEl = document.getElementById("detail-specs");
const detailHotSwapEl = document.getElementById("detail-hotswap");
const detailActionsEl = document.getElementById("detail-actions");
const btnFocusPart = document.getElementById("btn-focus-part");
const btnTogglePart = document.getElementById("btn-toggle-part");
const btnShowAll = document.getElementById("btn-show-all");

const explodeSlider = document.getElementById("explode-slider");
const explodeValueEl = document.getElementById("explode-value");
const btnAssembled = document.getElementById("btn-assembled");
const btnExploded = document.getElementById("btn-exploded");
const btnLabels = document.getElementById("btn-labels");
const btnAirflow = document.getElementById("btn-airflow");
const btnAutoRotate = document.getElementById("btn-autorotate");
const btnReset = document.getElementById("btn-reset");
const btnQuality = document.getElementById("btn-quality");
const btnAudio = document.getElementById("btn-audio");
const btnLab = document.getElementById("btn-lab");
const btnGallery = document.getElementById("btn-gallery");

const telePowerEl = document.getElementById("tele-power");
const teleAsicEl = document.getElementById("tele-asic");
const teleL3hwEl = document.getElementById("tele-l3hw");
const teleStatusEl = document.getElementById("tele-status");

// Application State
let modelLoaded = false;
let explodePct = 0;
let explodeTween = null;
let selectedPartId = null;
let hoveredPartId = null;
let labelsVisible = true;
let activeCamPreset = "iso";

const switchState = createInitialSwitchState();
let telemetry = computeTelemetry(switchState);

const partMap = new Map(PARTS_DATA.map((p) => [p.id, p]));
const hotspotEls = new Map();
const partRowEls = new Map();

// 1. Initialize Three.js Scene Controller
const sceneCtrl = createSceneController({
  canvas,
  onWebGLError: () => {
    if (progressText) {
      progressText.textContent = "Chyba WebGL kontextu — zkontrolujte podporu GPU v prohlížeči.";
    }
  },
  onQualityChange: (preset) => {
    if (btnQuality) btnQuality.textContent = preset.label;
    if (airflowSys) airflowSys.setParticleCount(preset.airflowParticles);
  },
});

const modelCtrl = createModelController({
  renderer: sceneCtrl.renderer,
  scene: sceneCtrl.scene,
  requestRender: sceneCtrl.requestRender,
});

const canvasLabels = createCanvasLabelsController({
  renderer: sceneCtrl.renderer,
  requestRender: sceneCtrl.requestRender,
});

const airflowSys = createAirflowSystem(
  sceneCtrl.scene,
  sceneCtrl.getQualityConfig().airflowParticles
);

const audioFx = createAudioFxController();

// Sync initial quality label & audio button state
if (btnQuality) btnQuality.textContent = sceneCtrl.getQualityConfig().label;

// Sidebar Collapse & Desktop ViewOffset Compensation
function isMobileViewport() {
  return window.innerWidth <= 900;
}

function syncSidebarViewOffset() {
  const isCollapsed = sidebar.classList.contains("collapsed");
  if (!isCollapsed && window.innerWidth >= 960) {
    const w = sidebar.getBoundingClientRect().width || 332;
    sceneCtrl.updateSidebarOffset(w);
  } else {
    sceneCtrl.updateSidebarOffset(0);
  }
}

function setSidebarCollapsed(collapsed) {
  sidebar.classList.toggle("collapsed", Boolean(collapsed));
  if (sidebarToggleIcon) {
    sidebarToggleIcon.textContent = collapsed ? "☰" : "✕";
  }
  syncSidebarViewOffset();
}

// Default: open on desktop (>= 960px), collapsed on mobile/narrow screens
setSidebarCollapsed(window.innerWidth < 960);

btnSidebarToggle?.addEventListener("click", () => {
  setSidebarCollapsed(!sidebar.classList.contains("collapsed"));
});
btnSidebarClose?.addEventListener("click", () => setSidebarCollapsed(true));
window.addEventListener("resize", syncSidebarViewOffset);

// Build 13 Parts List & 3D Hotspots
function buildPartsUI() {
  partsListEl.innerHTML = "";
  hotspotsLayer.innerHTML = "";
  hotspotEls.clear();
  partRowEls.clear();

  PARTS_DATA.forEach((part) => {
    // Sidebar list item
    const row = document.createElement("div");
    row.className = "part-row";
    row.setAttribute("role", "listitem");
    row.dataset.partId = part.id;
    row.innerHTML = `
      <span class="part-num">${part.index}</span>
      <span class="part-meta">
        <span class="part-name">${part.name}</span>
        <span class="part-sub">${part.category}</span>
      </span>
      <button class="btn-eye" type="button" title="Skrýt / zobrazit díl" aria-label="Viditelnost ${part.shortName}">👁</button>
    `;
    row.addEventListener("click", (e) => {
      if (e.target.closest(".btn-eye")) return;
      selectPart(part.id, true);
    });
    row.querySelector(".btn-eye").addEventListener("click", (e) => {
      e.stopPropagation();
      togglePartVisibility(part.id);
    });
    partsListEl.appendChild(row);
    partRowEls.set(part.id, row);

    // 3D Projected Hotspot
    const hs = document.createElement("button");
    hs.type = "button";
    hs.className = "hotspot";
    hs.dataset.partId = part.id;
    hs.innerHTML = `
      <span class="hotspot-dot">${part.index}</span>
      <span class="hotspot-label">${part.shortName}</span>
    `;
    hs.addEventListener("click", () => selectPart(part.id, true));
    hs.addEventListener("mouseenter", () => {
      hoveredPartId = part.id;
      modelCtrl.updatePartHighlights(selectedPartId, hoveredPartId);
    });
    hs.addEventListener("mouseleave", () => {
      if (hoveredPartId === part.id) hoveredPartId = null;
      modelCtrl.updatePartHighlights(selectedPartId, hoveredPartId);
    });
    hotspotsLayer.appendChild(hs);
    hotspotEls.set(part.id, hs);
  });
}

function renderPartHotSwapControls(part) {
  if (!detailHotSwapEl) return;
  if (!part || !Array.isArray(part.hotSwapChildren) || part.hotSwapChildren.length === 0) {
    detailHotSwapEl.classList.add("hidden");
    detailHotSwapEl.innerHTML = "";
    return;
  }

  detailHotSwapEl.classList.remove("hidden");
  detailHotSwapEl.innerHTML = "";

  part.hotSwapChildren.forEach((child) => {
    const btn = document.createElement("button");
    btn.type = "button";
    let isSeated = true;
    if (child.psuIndex === 1) isSeated = switchState.psu1Present;
    else if (child.psuIndex === 2) isSeated = switchState.psu2Present;
    else if (typeof child.fanIndex === "number") isSeated = switchState.fansPresent[child.fanIndex];
    else if (child.slotKey === "qsfp1") isSeated = switchState.optics.qsfp1.present;
    else if (child.slotKey === "sfp1") isSeated = switchState.optics.activeSfp28Count >= 1;
    else if (child.slotKey === "sfp2") isSeated = switchState.optics.activeSfp28Count >= 4;

    btn.className = `lab-toggle${isSeated ? " on" : ""}`;
    btn.textContent = `${child.label}: ${isSeated ? "Osazen" : "Vyjmut"}`;
    btn.addEventListener("click", () => {
      if (child.psuIndex === 1) togglePsu(1);
      else if (child.psuIndex === 2) togglePsu(2);
      else if (typeof child.fanIndex === "number") toggleFan(child.fanIndex);
      else if (child.slotKey === "qsfp1") toggleQsfp(1);
      else if (child.slotKey === "sfp1" || child.slotKey === "sfp2") {
        switchState.optics.activeSfp28Count =
          switchState.optics.activeSfp28Count > 0 ? 0 : 12;
        onSwitchStateChanged(true);
      }
    });
    detailHotSwapEl.appendChild(btn);
  });
}

function updateInspectorUI() {
  partRowEls.forEach((row, id) => {
    row.classList.toggle("active", id === selectedPartId);
    row.classList.toggle("dimmed", modelCtrl.isPartHidden(id));
  });
  hotspotEls.forEach((hs, id) => {
    hs.classList.toggle("active", id === selectedPartId);
    hs.classList.toggle("dimmed", modelCtrl.isPartHidden(id));
  });

  const part = selectedPartId ? partMap.get(selectedPartId) : null;
  if (!part) {
    detailIndexEl.textContent = "1U";
    detailCategoryEl.textContent = "Vyber díl ve 3D nebo seznamu";
    detailTitleEl.textContent = "MikroTik CRS518-16XS-2XQ-RM";
    detailDescEl.textContent =
      "Otáčej switch myší nebo prstem, posuvníkem dole plynule rozlož 13 komponent do Exploded View, nebo otestuj vytažení zdrojů PSU a ventilátorů za běhu v panelu Schéma & L3HW.";
    detailSpecsEl.innerHTML = "";
    detailHotSwapEl.classList.add("hidden");
    detailActionsEl.classList.add("hidden");
    sceneCtrl.setSelectionRing(null);
    return;
  }

  detailIndexEl.textContent = String(part.index);
  detailCategoryEl.textContent = part.category;
  detailTitleEl.textContent = part.name;
  detailDescEl.textContent = part.description;
  detailSpecsEl.innerHTML = part.specs.map((s) => `<li>${s}</li>`).join("");
  renderPartHotSwapControls(part);
  detailActionsEl.classList.remove("hidden");
  btnTogglePart.textContent = modelCtrl.isPartHidden(part.id) ? "Zobrazit díl" : "Skrýt díl";

  if (modelLoaded && !modelCtrl.isPartHidden(part.id)) {
    sceneCtrl.setSelectionRing(modelCtrl.getPartWorldBox(part.id));
  } else {
    sceneCtrl.setSelectionRing(null);
  }
}

function selectPart(partId, focusCamera = false) {
  selectedPartId = partId && partMap.has(partId) ? partId : null;
  modelCtrl.updatePartHighlights(selectedPartId, hoveredPartId);
  updateInspectorUI();

  if (focusCamera && selectedPartId && modelLoaded) {
    focusSelectedPart();
  }
}

function focusSelectedPart() {
  if (!selectedPartId || !modelLoaded) return;
  const box = modelCtrl.getPartWorldBox(selectedPartId);
  if (box.isEmpty()) return;
  const center = new THREE.Vector3();
  const size = new THREE.Vector3();
  box.getCenter(center);
  box.getSize(size);

  const radius = Math.max(0.08, size.length() * 0.65);
  const camDir = new THREE.Vector3(0.45, 0.52, selectedPartId.includes("HotSwap") ? -0.9 : 0.9).normalize();
  const pos = center.clone().addScaledVector(camDir, Math.min(0.62, Math.max(0.24, radius * 2.1)));
  sceneCtrl.tweenCamera(pos.toArray(), center.toArray(), 620, true);
}

function togglePartVisibility(partId) {
  const nextVisible = modelCtrl.isPartHidden(partId);
  modelCtrl.setPartVisibility(partId, nextVisible);
  updateInspectorUI();
}

btnFocusPart?.addEventListener("click", focusSelectedPart);
btnTogglePart?.addEventListener("click", () => {
  if (selectedPartId) togglePartVisibility(selectedPartId);
});
btnShowAll?.addEventListener("click", () => {
  PARTS_DATA.forEach((p) => modelCtrl.setPartVisibility(p.id, true));
  updateInspectorUI();
});

// Exploded View Slider & Smooth Tween
function setExplodePct(pct, updateInput = true) {
  explodePct = THREE.MathUtils.clamp(Number(pct) || 0, 0, 100);
  if (updateInput && explodeSlider) {
    explodeSlider.value = String(explodePct);
  }
  if (explodeValueEl) {
    explodeValueEl.textContent = `${Math.round(explodePct)} %`;
  }
  if (modelLoaded) {
    modelCtrl.applyExplodeNorm(explodePct / 100);
    if (selectedPartId && !modelCtrl.isPartHidden(selectedPartId)) {
      sceneCtrl.setSelectionRing(modelCtrl.getPartWorldBox(selectedPartId));
    }
  }
}

function tweenExplodeTo(targetPct, durationMs = 580) {
  if (sceneCtrl.prefersReducedMotion || durationMs <= 0) {
    explodeTween = null;
    setExplodePct(targetPct, true);
    return;
  }
  explodeTween = {
    start: explodePct,
    end: targetPct,
    startTime: performance.now(),
    duration: durationMs,
  };
  sceneCtrl.requestRender();
}

explodeSlider?.addEventListener("input", () => {
  explodeTween = null;
  setExplodePct(explodeSlider.value, false);
});
btnAssembled?.addEventListener("click", () => tweenExplodeTo(0));
btnExploded?.addEventListener("click", () => tweenExplodeTo(100));

// Camera Presets
function applyCameraPreset(key, durationMs = 680) {
  const preset = CAMERA_PRESETS[key];
  if (!preset) return;
  activeCamPreset = key;
  document.querySelectorAll("[data-cam]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.cam === key);
  });
  sceneCtrl.tweenCamera(preset.position, preset.target, durationMs, true);
}

document.querySelectorAll("[data-cam]").forEach((btn) => {
  btn.addEventListener("click", () => applyCameraPreset(btn.dataset.cam));
});

// Toggles: Labels, Airflow, AutoRotate, Reset, Quality, Audio
btnLabels?.addEventListener("click", () => {
  labelsVisible = !labelsVisible;
  hotspotsLayer.classList.toggle("hidden", !labelsVisible);
  btnLabels.classList.toggle("active", labelsVisible);
  btnLabels.setAttribute("aria-pressed", String(labelsVisible));
});

btnAirflow?.addEventListener("click", () => {
  const next = airflowSys.setEnabled(!airflowSys.isEnabled());
  btnAirflow.classList.toggle("active", next);
  btnAirflow.setAttribute("aria-pressed", String(next));
  sceneCtrl.requestRender();
});

btnAutoRotate?.addEventListener("click", () => {
  if (!sceneCtrl.controls) return;
  sceneCtrl.controls.autoRotate = !sceneCtrl.controls.autoRotate;
  btnAutoRotate.classList.toggle("active", sceneCtrl.controls.autoRotate);
  btnAutoRotate.setAttribute("aria-pressed", String(sceneCtrl.controls.autoRotate));
  sceneCtrl.requestRender();
});

btnQuality?.addEventListener("click", () => {
  sceneCtrl.cycleQualityTier();
});

btnAudio?.addEventListener("click", () => {
  const isMuted = audioFx.toggleMute();
  btnAudio.textContent = isMuted ? "🔇" : "🔊";
  btnAudio.classList.toggle("active", !isMuted);
  btnAudio.setAttribute("aria-pressed", String(!isMuted));
  if (!isMuted) {
    audioFx.update({
      fanRpm: telemetry.cooling.avgActiveFanRpm,
      activeFans: telemetry.cooling.fansActiveCount,
      fault: telemetry.fault,
    });
  }
});

function resetView() {
  PARTS_DATA.forEach((p) => modelCtrl.setPartVisibility(p.id, true));
  selectPart(null, false);
  tweenExplodeTo(0, 460);
  applyCameraPreset("iso", 640);
  if (sceneCtrl.controls) {
    sceneCtrl.controls.autoRotate = false;
    btnAutoRotate?.classList.remove("active");
    btnAutoRotate?.setAttribute("aria-pressed", "false");
  }
}

btnReset?.addEventListener("click", resetView);

// 3D Raycasting (Click to Select, Double-click to Reset)
const raycaster = new THREE.Raycaster();
const pointerNdc = new THREE.Vector2();
let pointerDownXY = null;

canvas.addEventListener("pointerdown", (e) => {
  pointerDownXY = { x: e.clientX, y: e.clientY };
  sceneCtrl.cancelCameraTween();
});

canvas.addEventListener("pointerup", (e) => {
  if (!pointerDownXY || !modelLoaded || !sceneCtrl.camera) return;
  const dist = Math.hypot(e.clientX - pointerDownXY.x, e.clientY - pointerDownXY.y);
  pointerDownXY = null;
  if (dist > 6) return;

  const rect = canvas.getBoundingClientRect();
  pointerNdc.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
  pointerNdc.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;

  raycaster.setFromCamera(pointerNdc, sceneCtrl.camera);
  const root = modelCtrl.getRootModel();
  if (!root) return;
  const hits = raycaster.intersectObject(root, true).filter((h) => h.object.visible);
  if (hits.length === 0) {
    selectPart(null, false);
    return;
  }

  let obj = hits[0].object;
  while (obj && !obj.userData.partId) {
    obj = obj.parent;
  }
  if (obj && obj.userData.partId) {
    selectPart(obj.userData.partId, false);
    if (isMobileViewport()) {
      setSidebarCollapsed(false);
    }
  }
});

canvas.addEventListener("dblclick", resetView);

// Hot-Swap & L3HW State Synchronizer
function togglePsu(idx) {
  if (idx === 1) switchState.psu1Present = !switchState.psu1Present;
  else switchState.psu2Present = !switchState.psu2Present;
  const inserted = idx === 1 ? switchState.psu1Present : switchState.psu2Present;
  audioFx.playHotSwapClick(inserted);
  onSwitchStateChanged(true);
}

function toggleFan(idx) {
  switchState.fansPresent[idx] = !switchState.fansPresent[idx];
  audioFx.playHotSwapClick(switchState.fansPresent[idx]);
  onSwitchStateChanged(true);
}

function toggleQsfp(idx) {
  if (idx === 1) switchState.optics.qsfp1.present = !switchState.optics.qsfp1.present;
  else switchState.optics.qsfp2.present = !switchState.optics.qsfp2.present;
  const inserted = idx === 1 ? switchState.optics.qsfp1.present : switchState.optics.qsfp2.present;
  audioFx.playHotSwapClick(inserted);
  onSwitchStateChanged(true);
}

function onSwitchStateChanged(sync3d = true) {
  telemetry = computeTelemetry(switchState);
  canvasLabels.renderTelemetry(telemetry);
  if (sync3d && modelLoaded) {
    modelCtrl.syncHotSwapTargets(switchState);
  }
  audioFx.update({
    fanRpm: telemetry.cooling.avgActiveFanRpm,
    activeFans: telemetry.cooling.fansActiveCount,
    fault: telemetry.fault,
  });
  updateTelemetryDOM();
  if (selectedPartId) {
    renderPartHotSwapControls(partMap.get(selectedPartId));
  }
  sceneCtrl.requestRender();
}

function updateTelemetryDOM() {
  const { powered, fault, power, cooling, switching, alerts } = telemetry;

  // Sidebar compact telemetry strip
  if (telePowerEl) telePowerEl.textContent = `${Math.round(power.totalPowerW)} W`;
  if (teleAsicEl) {
    teleAsicEl.textContent = `${Math.round(cooling.asicTempC)} °C`;
    teleAsicEl.className = `tele-v ${
      cooling.thermalFault ? "danger" : cooling.thermalWarning ? "warn" : ""
    }`;
  }
  if (teleL3hwEl) {
    teleL3hwEl.textContent = powered
      ? `${switching.liveThroughputGbps} Gbps`
      : "0 Gbps";
    teleL3hwEl.className = `tele-v ${switching.cpuBottleneck ? "warn" : ""}`;
  }
  if (teleStatusEl) {
    teleStatusEl.textContent = !powered ? "VYP" : fault ? "ALARM" : "1+1 OK";
    teleStatusEl.className = `tele-v ${!powered ? "danger" : fault ? "warn" : "ok"}`;
  }

  // Interactive SVG live text updates
  const svgAsic = document.getElementById("svg-asic-live");
  const svgCpu = document.getElementById("svg-cpu-live");
  const svgPsu = document.getElementById("svg-psu-live");
  const svgFan = document.getElementById("svg-fan-live");

  if (svgAsic) {
    svgAsic.textContent = powered
      ? `LIVE: ${cooling.asicTempC} °C • ${switching.l3hwOffload ? "L3HW ON" : "L3HW OFF"} • ${switching.liveThroughputGbps} Gbps`
      : "LIVE: BEZ NAPÁJENÍ (0 W)";
  }
  if (svgCpu) {
    svgCpu.textContent = `SW routing limit: ~0,45 Gbps • CPU ${switching.cpuLoadPct} %`;
  }
  if (svgPsu) {
    svgPsu.textContent = `100–240 V AC → 12 V 12,5 A • PSU1 ${power.psu1.loadW} W / PSU2 ${power.psu2.loadW} W`;
  }
  if (svgFan) {
    svgFan.textContent = `40×40×28 mm PWM • Aktivní ${cooling.fansActiveCount}/4 • Průměr ${cooling.avgActiveFanRpm} RPM`;
  }

  // Lab modal buttons & metrics
  const btnPsu1 = document.getElementById("lab-psu1");
  const btnPsu2 = document.getElementById("lab-psu2");
  if (btnPsu1) {
    btnPsu1.classList.toggle("on", switchState.psu1Present);
    btnPsu1.textContent = `PSU 1: ${switchState.psu1Present ? "Osazen" : "Vyjmut"}`;
  }
  if (btnPsu2) {
    btnPsu2.classList.toggle("on", switchState.psu2Present);
    btnPsu2.textContent = `PSU 2: ${switchState.psu2Present ? "Osazen" : "Vyjmut"}`;
  }

  for (let i = 0; i < 4; i++) {
    const fBtn = document.getElementById(`lab-fan-${i}`);
    if (fBtn) {
      const ok = switchState.fansPresent[i];
      fBtn.classList.toggle("on", ok);
      fBtn.textContent = `FAN ${i + 1}: ${ok ? `${cooling.fanRpms[i]} RPM` : "Vyjmut"}`;
    }
  }

  const btnL3 = document.getElementById("lab-l3hw");
  const btnQ1 = document.getElementById("lab-qsfp1");
  const btnQ2 = document.getElementById("lab-qsfp2");
  if (btnL3) {
    btnL3.classList.toggle("on", switchState.l3hwOffload);
    btnL3.textContent = `L3HW Offload: ${switchState.l3hwOffload ? "ZAP (ASIC)" : "VYP (CPU)"}`;
  }
  if (btnQ1) {
    btnQ1.classList.toggle("on", switchState.optics.qsfp1.present);
    btnQ1.textContent = `QSFP28-1: ${switchState.optics.qsfp1.present ? "Osazen" : "Vyjmut"}`;
  }
  if (btnQ2) {
    btnQ2.classList.toggle("on", switchState.optics.qsfp2.present);
    btnQ2.textContent = `QSFP28-2: ${switchState.optics.qsfp2.present ? "Osazen" : "Prázdný"}`;
  }

  const psuMetricsEl = document.getElementById("lab-psu-metrics");
  if (psuMetricsEl) {
    psuMetricsEl.innerHTML = `
      <div class="metric-box"><span class="mk">Celkový příkon</span><span class="mv">${power.totalPowerW} W</span></div>
      <div class="metric-box"><span class="mk">Redundance</span><span class="mv">${power.redundancyState === "REDUNDANT_1_PLUS_1" ? "1+1 (50/50)" : power.redundancyState === "FAILOVER_SINGLE_PSU" ? "Failover (100 %)" : "Výpadek 0 W"}</span></div>
      <div class="metric-box"><span class="mk">PSU 1 (12POW150)</span><span class="mv">${power.psu1.loadW} W (${power.psu1.loadPct} %)</span></div>
      <div class="metric-box"><span class="mk">PSU 2 (12POW150)</span><span class="mv">${power.psu2.loadW} W (${power.psu2.loadPct} %)</span></div>
    `;
  }

  const fanMetricsEl = document.getElementById("lab-fan-metrics");
  if (fanMetricsEl) {
    fanMetricsEl.innerHTML = `
      <div class="metric-box"><span class="mk">ASIC 98DX8525</span><span class="mv">${cooling.asicTempC} °C</span></div>
      <div class="metric-box"><span class="mk">Deska PCB / QSFP</span><span class="mv">${cooling.pcbTempC} °C / ${cooling.qsfpCageTempC} °C</span></div>
      <div class="metric-box"><span class="mk">Průměrné otáčky</span><span class="mv">${cooling.avgActiveFanRpm} RPM</span></div>
      <div class="metric-box"><span class="mk">N+1 kompenzace</span><span class="mv">${cooling.nPlusOneCompensating ? "AKTIVNÍ" : "Standard"}</span></div>
    `;
  }

  const swMetricsEl = document.getElementById("lab-switch-metrics");
  if (swMetricsEl) {
    swMetricsEl.innerHTML = `
      <div class="metric-box"><span class="mk">L2 kapacita ASIC</span><span class="mv">${switching.l2SwitchingCapacityTbps} Tbps</span></div>
      <div class="metric-box"><span class="mk">Aktuální propustnost</span><span class="mv">${switching.liveThroughputGbps} Gbps</span></div>
      <div class="metric-box"><span class="mk">Přeposílání</span><span class="mv">${switching.forwardingRateMpps} Mpps</span></div>
      <div class="metric-box"><span class="mk">Zátěž CPU QCA9531</span><span class="mv">${switching.cpuLoadPct} % (MGMT 100M)</span></div>
    `;
  }

  const alertsEl = document.getElementById("lab-alerts");
  if (alertsEl) {
    if (alerts.length === 0) {
      alertsEl.innerHTML =
        '<div class="alert-item ok">Všechny subsystémy v normě: 1+1 PSU redundance, 4/4 ventilátory, L3HW aktivní.</div>';
    } else {
      alertsEl.innerHTML = alerts.map((a) => `<div class="alert-item">${a}</div>`).join("");
    }
  }
}

// Wire Lab Modal Interactive Controls
function wireLabControls() {
  document.getElementById("lab-psu1")?.addEventListener("click", () => togglePsu(1));
  document.getElementById("lab-psu2")?.addEventListener("click", () => togglePsu(2));
  for (let i = 0; i < 4; i++) {
    document.getElementById(`lab-fan-${i}`)?.addEventListener("click", () => toggleFan(i));
  }
  document.getElementById("lab-l3hw")?.addEventListener("click", () => {
    switchState.l3hwOffload = !switchState.l3hwOffload;
    onSwitchStateChanged(false);
  });
  document.getElementById("lab-qsfp1")?.addEventListener("click", () => toggleQsfp(1));
  document.getElementById("lab-qsfp2")?.addEventListener("click", () => toggleQsfp(2));

  const qModeSel = document.getElementById("lab-qsfp-mode");
  qModeSel?.addEventListener("change", () => {
    switchState.optics.qsfp1.mode = qModeSel.value;
    switchState.optics.qsfp2.mode = qModeSel.value;
    onSwitchStateChanged(false);
  });

  const sfpSpeedSel = document.getElementById("lab-sfp-speed");
  sfpSpeedSel?.addEventListener("change", () => {
    switchState.optics.sfp28SpeedGbps = Number(sfpSpeedSel.value);
    onSwitchStateChanged(false);
  });

  const sfpCountInput = document.getElementById("lab-sfp-count");
  const sfpCountVal = document.getElementById("lab-sfp-count-val");
  sfpCountInput?.addEventListener("input", () => {
    switchState.optics.activeSfp28Count = Number(sfpCountInput.value);
    if (sfpCountVal) sfpCountVal.textContent = String(switchState.optics.activeSfp28Count);
    onSwitchStateChanged(true);
  });

  const trafficInput = document.getElementById("lab-traffic");
  const trafficVal = document.getElementById("lab-traffic-val");
  trafficInput?.addEventListener("input", () => {
    switchState.trafficLoadPct = Number(trafficInput.value);
    if (trafficVal) trafficVal.textContent = `${switchState.trafficLoadPct} %`;
    onSwitchStateChanged(false);
  });

  // Clicking SVG blocks selects part in 3D and closes modal
  document.querySelectorAll(".svg-node[data-focus-part]").forEach((el) => {
    el.addEventListener("click", () => {
      const partId = el.getAttribute("data-focus-part");
      closeModal("lab-modal");
      if (partId) selectPart(partId, true);
    });
  });

  // RouterOS v7 CLI Preset Tabs
  const cliTitle = document.getElementById("cli-title");
  const cliSummary = document.getElementById("cli-summary");
  const cliCode = document.getElementById("cli-code");
  const cliCopyBtn = document.getElementById("btn-cli-copy");

  function renderCliPreset(key) {
    const preset = ROUTEROS_CLI_PRESETS[key] || ROUTEROS_CLI_PRESETS.l3hw;
    if (cliTitle) cliTitle.textContent = preset.title;
    if (cliSummary) cliSummary.textContent = preset.summary;
    if (cliCode) cliCode.textContent = preset.code;
    document.querySelectorAll("[data-cli-key]").forEach((b) => {
      b.classList.toggle("active", b.dataset.cliKey === key);
    });
  }

  document.querySelectorAll("[data-cli-key]").forEach((btn) => {
    btn.addEventListener("click", () => renderCliPreset(btn.dataset.cliKey));
  });

  cliCopyBtn?.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(cliCode?.textContent || "");
      cliCopyBtn.textContent = "Zkopírováno ✓";
      setTimeout(() => {
        cliCopyBtn.textContent = "Kopírovat";
      }, 1400);
    } catch {
      cliCopyBtn.textContent = "Kopírovat";
    }
  });

  renderCliPreset("l3hw");
}

// Modals Open / Close / Tabs
function openModal(modalId) {
  const modal = document.getElementById(modalId);
  if (modal) modal.classList.remove("hidden");
}

function closeModal(modalId) {
  const modal = document.getElementById(modalId);
  if (modal) modal.classList.add("hidden");
  if (modalId === "gallery-modal") {
    const vid = document.getElementById("turntable-video");
    if (vid && !vid.paused) vid.pause();
  }
}

btnLab?.addEventListener("click", () => openModal("lab-modal"));
btnGallery?.addEventListener("click", () => openModal("gallery-modal"));

document.querySelectorAll("[data-close-modal]").forEach((el) => {
  el.addEventListener("click", () => closeModal(el.dataset.closeModal));
});

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    closeModal("lab-modal");
    closeModal("gallery-modal");
  }
});

// Lab modal tabs
document.querySelectorAll("[data-modal-tab]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const target = btn.dataset.modalTab;
    document.querySelectorAll("[data-modal-tab]").forEach((b) => {
      b.classList.toggle("active", b.dataset.modalTab === target);
    });
    document.querySelectorAll("[data-modal-panel]").forEach((p) => {
      p.classList.toggle("active", p.dataset.modalPanel === target);
    });
  });
});

// Gallery modal tabs
document.querySelectorAll("[data-gallery-tab]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const target = btn.dataset.galleryTab;
    document.querySelectorAll("[data-gallery-tab]").forEach((b) => {
      b.classList.toggle("active", b.dataset.galleryTab === target);
    });
    document.querySelectorAll("[data-gallery-panel]").forEach((p) => {
      p.classList.toggle("active", p.dataset.galleryPanel === target);
    });
    if (target !== "video") {
      const vid = document.getElementById("turntable-video");
      if (vid && !vid.paused) vid.pause();
    }
  });
});

// Project 3D Hotspots to Screen Coordinates
const projVec = new THREE.Vector3();
function updateHotspotsProjection() {
  if (!labelsVisible || !modelLoaded || !sceneCtrl.camera) return;
  const w = window.innerWidth;
  const h = window.innerHeight;

  PARTS_DATA.forEach((part) => {
    const el = hotspotEls.get(part.id);
    if (!el) return;
    if (modelCtrl.isPartHidden(part.id)) {
      el.style.display = "none";
      return;
    }
    const center = modelCtrl.getPartWorldCenter(part.id);
    if (!center) {
      el.style.display = "none";
      return;
    }
    projVec.copy(center).project(sceneCtrl.camera);
    const inFront = projVec.z >= -1 && projVec.z <= 1;
    if (!inFront) {
      el.style.display = "none";
      return;
    }
    const sx = (projVec.x * 0.5 + 0.5) * w;
    const sy = (-projVec.y * 0.5 + 0.5) * h;
    el.style.display = "inline-flex";
    el.style.transform = `translate3d(${sx.toFixed(1)}px, ${sy.toFixed(1)}px, 0) translate(-50%, -50%)`;
  });
}

// Read-only Automated Playwright QA Debug Hook
Object.defineProperty(window, "__CRS518_DEBUG__", {
  enumerable: true,
  configurable: true,
  get() {
    const canvasTexList = canvasLabels.getCanvasTextures();
    const allFlipYFalse = canvasTexList.every((t) => t.flipY === false);
    return Object.freeze({
      loaded: modelLoaded,
      dpr: sceneCtrl.getPixelRatio(),
      maxAnisotropy: modelCtrl.getAppliedMaxAnisotropy() || sceneCtrl.getMaxAnisotropy(),
      qualityTier: sceneCtrl.getQualityTier(),
      qualityLabel: sceneCtrl.getQualityConfig().label,
      audioMuted: audioFx.isMuted(),
      canvasTexturesFlipY: !allFlipYFalse,
      canvasTextures: canvasTexList.map((t) => ({ name: t.name, flipY: t.flipY })),
      viewOffsetActive: sceneCtrl.isViewOffsetActive(),
      explodePct,
      selectedPartId,
      activeCamPreset,
      nodeCount: modelCtrl.getTotalNodeCount(),
      canonicalNodeCount: modelCtrl.loadedCanonicalNodes.length,
      childNodeCount: modelCtrl.loadedChildNodes.length,
      telemetry,
    });
  },
});

// Boot UI & Load GLB Asset
buildPartsUI();
wireLabControls();
onSwitchStateChanged(false);

modelCtrl.load({
  onProgress: (xhr) => {
    if (xhr.lengthComputable && xhr.total > 0) {
      const pct = Math.min(100, Math.round((xhr.loaded / xhr.total) * 100));
      if (progressFill) progressFill.style.width = `${pct}%`;
      if (progressText) progressText.textContent = `${pct} %`;
    }
  },
  onLoaded: (info) => {
    modelLoaded = true;
    if (info.statusTelemetryPlate) {
      canvasLabels.attachToPlate(info.statusTelemetryPlate);
      canvasLabels.renderTelemetry(telemetry);
    }
    modelCtrl.syncHotSwapTargets(switchState);
    setExplodePct(0, true);
    applyCameraPreset("iso", 0);
    syncSidebarViewOffset();
    if (progressFill) progressFill.style.width = "100%";
    if (progressText) progressText.textContent = "100 %";
    loadingOverlay?.classList.add("done");
    sceneCtrl.requestRender();
  },
  onError: (err) => {
    console.error("Failed to load CRS518 GLB:", err);
    if (progressText) {
      progressText.textContent = "Model GLB se nepodařilo načíst (zkontrolujte ./assets/mikrotik_crs518_16xs_2xq.glb).";
    }
  },
});

// Main Render-on-Demand Tick Loop
sceneCtrl.startLoop({
  onTick: (dt, nowMs) => {
    let busy = false;

    if (explodeTween) {
      const t = Math.min(1, (nowMs - explodeTween.startTime) / explodeTween.duration);
      const e = 1 - Math.pow(1 - t, 3);
      setExplodePct(THREE.MathUtils.lerp(explodeTween.start, explodeTween.end, e), true);
      if (t >= 1) explodeTween = null;
      busy = true;
    }

    if (modelLoaded) {
      if (modelCtrl.updateHotSwapAnimations(dt, sceneCtrl.prefersReducedMotion)) {
        busy = true;
        if (selectedPartId && !modelCtrl.isPartHidden(selectedPartId)) {
          sceneCtrl.setSelectionRing(modelCtrl.getPartWorldBox(selectedPartId));
        }
      }
      modelCtrl.animateLEDs(nowMs * 0.001, telemetry);

      if (airflowSys.isEnabled()) {
        airflowSys.update(
          dt,
          nowMs * 0.001,
          modelCtrl.getChassisWorldBox(),
          telemetry,
          sceneCtrl.prefersReducedMotion
        );
        busy = true;
      }

      updateHotspotsProjection();
    }

    return busy;
  },
});
