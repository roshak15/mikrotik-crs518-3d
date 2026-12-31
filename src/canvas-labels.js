// Live Dynamic CanvasTexture mapped onto Status_Telemetry_Plate (glTF UV space)
// Mandatory v1.2.0 rules: tex.flipY = false, maxAnisotropy, LinearMipmapLinearFilter

import * as THREE from "three";

export function createCanvasLabelsController({ renderer, requestRender }) {
  const canvas = document.createElement("canvas");
  canvas.width = 512;
  canvas.height = 192;
  const ctx = canvas.getContext("2d");

  const texture = new THREE.CanvasTexture(canvas);
  texture.name = "CRS518_Status_Telemetry_Plate_Tex";
  // MANDATORY for glTF UV mapping: prevent upside-down text/status graphics!
  texture.flipY = false;
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.minFilter = THREE.LinearMipmapLinearFilter;
  texture.magFilter = THREE.LinearFilter;
  texture.anisotropy = renderer ? renderer.capabilities.getMaxAnisotropy() : 1;
  texture.generateMipmaps = true;

  let attachedMeshes = [];
  let lastSignature = "";

  function attachToPlate(plateObj) {
    if (!plateObj) return 0;
    attachedMeshes = [];

    // Attach to the first non-LED fascia mesh of Status_Telemetry_Plate so LED spheres retain PBR emissives
    plateObj.traverse((obj) => {
      if (!obj.isMesh) return;
      const matName = Array.isArray(obj.material)
        ? obj.material.map((m) => m?.name || "").join(",")
        : obj.material?.name || "";
      if (matName.includes("MT_LED_")) return;
      attachedMeshes.push(obj);
    });

    if (attachedMeshes.length > 0) {
      const targetMesh = attachedMeshes[0];
      const plateMat = new THREE.MeshStandardMaterial({
        name: "CRS518_Status_Telemetry_DynamicMat",
        map: texture,
        emissiveMap: texture,
        emissive: new THREE.Color(0xffffff),
        emissiveIntensity: 0.32,
        roughness: 0.35,
        metalness: 0.15,
      });
      targetMesh.material = plateMat;
      if (requestRender) requestRender();
    }
    return attachedMeshes.length;
  }

  function renderTelemetry(telemetry) {
    if (!ctx || !telemetry) return;

    const powered = telemetry.powered;
    const p1 = telemetry.power.psu1.present ? "OK" : "OFF";
    const p2 = telemetry.power.psu2.present ? "OK" : "OFF";
    const asicC = Math.round(telemetry.cooling.asicTempC);
    const watts = Math.round(telemetry.power.totalPowerW);
    const l3hw = telemetry.switching.l3hwOffload ? "1.2 Tbps L3HW" : "CPU 0.45G";
    const fault = telemetry.fault ? "FAULT" : powered ? "NORM" : "DOWN";

    const sig = `${powered}|${p1}|${p2}|${asicC}|${watts}|${l3hw}|${fault}`;
    if (sig === lastSignature) return;
    lastSignature = sig;

    const w = canvas.width;
    const h = canvas.height;

    // Clean high-contrast matte chassis fascia + crisp status OLED strip
    ctx.fillStyle = "#101722";
    ctx.fillRect(0, 0, w, h);

    // Subtle metallic top/bottom border
    ctx.strokeStyle = telemetry.fault ? "#f97316" : "#38bdf8";
    ctx.lineWidth = 4;
    ctx.strokeRect(4, 4, w - 8, h - 8);

    // Header row: CRS518-16XS-2XQ + Status pill
    ctx.fillStyle = "#f1f5f9";
    ctx.font = "700 28px Inter, -apple-system, BlinkMacSystemFont, sans-serif";
    ctx.fillText("MikroTik CRS518-16XS-2XQ", 22, 46);

    const badgeColor = !powered ? "#64748b" : telemetry.fault ? "#ea580c" : "#16a34a";
    ctx.fillStyle = badgeColor;
    ctx.fillRect(w - 118, 18, 96, 36);
    ctx.fillStyle = "#ffffff";
    ctx.font = "700 20px monospace";
    ctx.fillText(fault, w - 102, 43);

    // Divider line
    ctx.fillStyle = "rgba(148, 163, 184, 0.25)";
    ctx.fillRect(22, 64, w - 44, 2);

    // Row 1: PSU1 / PSU2 + Power draw
    ctx.font = "600 24px monospace";
    ctx.fillStyle = telemetry.power.psu1.present ? "#4ade80" : "#f87171";
    ctx.fillText(`PSU1:${p1}`, 22, 106);

    ctx.fillStyle = telemetry.power.psu2.present ? "#4ade80" : "#f87171";
    ctx.fillText(`PSU2:${p2}`, 168, 106);

    ctx.fillStyle = "#e2e8f0";
    ctx.fillText(`${watts}W`, 322, 106);

    ctx.fillStyle = asicC >= 72 ? "#fb923c" : "#38bdf8";
    ctx.fillText(`ASIC ${asicC}°C`, 392, 106);

    // Row 2: Switching mode & fan count
    ctx.fillStyle = telemetry.switching.l3hwOffload ? "#38bdf8" : "#fbbf24";
    ctx.font = "700 26px monospace";
    ctx.fillText(l3hw, 22, 158);

    ctx.fillStyle = telemetry.cooling.fansActiveCount < 4 ? "#fb923c" : "#94a3b8";
    ctx.font = "600 22px monospace";
    ctx.fillText(
      `FAN ${telemetry.cooling.fansActiveCount}/4 · ${telemetry.cooling.avgActiveFanRpm} RPM`,
      260,
      158
    );

    texture.needsUpdate = true;
    if (requestRender) requestRender();
  }

  function getCanvasTextures() {
    return [texture];
  }

  return {
    texture,
    attachToPlate,
    renderTelemetry,
    getCanvasTextures,
  };
}
