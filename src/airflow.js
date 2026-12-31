// 3D Front-to-Back Cooling Airflow Streamlines for MikroTik CRS518-16XS-2XQ-RM
// Cool cyan intake through front V/Lambda chevron vents & cages (+Z)
// -> warms across Marvell 98DX8525 ASIC & QSFP28 riding heatsinks
// -> warm amber exhaust out the 4 rear MT-HotSwapFan bays (-Z), pausing streams on pulled fan slots.

import * as THREE from "three";

// Rear fan bay centers in meters (matching docs/spec.json rear_panel_layout.fan_bays)
const FAN_BAY_CENTERS_X = [0.012, -0.046, -0.104, -0.162];
const FAN_BAY_HALF_W = 0.024;

function createSoftParticleTexture() {
  const c = document.createElement("canvas");
  c.width = 64;
  c.height = 64;
  const ctx = c.getContext("2d");
  const grad = ctx.createRadialGradient(32, 32, 2, 32, 32, 30);
  grad.addColorStop(0.0, "rgba(255, 255, 255, 1.0)");
  grad.addColorStop(0.35, "rgba(255, 255, 255, 0.72)");
  grad.addColorStop(0.75, "rgba(255, 255, 255, 0.16)");
  grad.addColorStop(1.0, "rgba(255, 255, 255, 0.0)");
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 64, 64);

  const tex = new THREE.CanvasTexture(c);
  tex.flipY = false;
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

const COLD_CYAN = new THREE.Color("#38bdf8");
const MID_TEAL = new THREE.Color("#67e8f9");
const WARM_AMBER = new THREE.Color("#f59e0b");
const HOT_ORANGE = new THREE.Color("#f97316");

export function createAirflowSystem(scene, initialCount = 600) {
  let enabled = false;
  let count = Math.max(120, initialCount);

  const spriteTex = createSoftParticleTexture();
  const group = new THREE.Group();
  group.name = "CRS518_Airflow_Streamlines";
  group.visible = false;
  if (scene) scene.add(group);

  let points = null;
  let geometry = null;
  let material = null;

  let pU = new Float32Array(0);
  let pFanSlot = new Uint8Array(0); // 0..3 -> rear MT-HotSwapFan bays, 4 -> right PSU exhaust lane
  let pJitterX = new Float32Array(0);
  let pLaneY = new Float32Array(0);
  let pSpeed = new Float32Array(0);
  let pPhase = new Float32Array(0);

  const tmpColor = new THREE.Color();

  function buildGeometry(particleCount) {
    if (points) {
      group.remove(points);
      geometry.dispose();
      material.dispose();
    }

    count = Math.max(120, Math.round(particleCount));
    pU = new Float32Array(count);
    pFanSlot = new Uint8Array(count);
    pJitterX = new Float32Array(count);
    pLaneY = new Float32Array(count);
    pSpeed = new Float32Array(count);
    pPhase = new Float32Array(count);

    const positions = new Float32Array(count * 3);
    const colors = new Float32Array(count * 3);

    for (let i = 0; i < count; i++) {
      pU[i] = Math.random();
      // 80% routed through the 4 rear MT-HotSwapFan bays, 20% through dual 12POW150 PSU bays
      if (i % 5 !== 4) {
        pFanSlot[i] = i % 4;
      } else {
        pFanSlot[i] = 4;
      }
      pJitterX[i] = (Math.random() - 0.5) * 2.0;
      pLaneY[i] = (Math.random() - 0.5) * 0.72;
      pSpeed[i] = 0.75 + Math.random() * 0.52;
      pPhase[i] = Math.random() * Math.PI * 2;
    }

    geometry = new THREE.BufferGeometry();
    geometry.setAttribute("position", new THREE.BufferAttribute(positions, 3));
    geometry.setAttribute("color", new THREE.BufferAttribute(colors, 3));

    material = new THREE.PointsMaterial({
      size: 0.011,
      map: spriteTex,
      vertexColors: true,
      transparent: true,
      opacity: 0.88,
      depthWrite: false,
      blending: THREE.AdditiveBlending,
      sizeAttenuation: true,
    });

    points = new THREE.Points(geometry, material);
    points.frustumCulled = false;
    group.add(points);
  }

  buildGeometry(count);

  function setEnabled(on) {
    enabled = Boolean(on);
    group.visible = enabled;
    return enabled;
  }

  function setParticleCount(newCount) {
    if (Math.abs(newCount - count) < 16) return;
    buildGeometry(newCount);
  }

  function update(dt, timeSec, chassisBox, telemetry, reducedMotion = false) {
    if (!enabled || !points) return;

    const posAttr = geometry.attributes.position;
    const colAttr = geometry.attributes.color;
    const posArr = posAttr.array;
    const colArr = colAttr.array;

    const powered = telemetry ? telemetry.powered : true;
    const fansPresent = telemetry?.cooling?.fansPresent || [true, true, true, true];
    const psu1Present = telemetry ? telemetry.power.psu1.present : true;
    const psu2Present = telemetry ? telemetry.power.psu2.present : true;
    const avgRpm = telemetry?.cooling?.avgActiveFanRpm ?? 4500;
    const asicTempC = telemetry?.cooling?.asicTempC ?? 46;

    const hasBox = chassisBox && !chassisBox.isEmpty();
    const baseY = hasBox ? chassisBox.min.y + 0.023 : 0.023;
    const frontZ = (hasBox ? chassisBox.max.z : 0.1325) + 0.068;
    const rearZ = (hasBox ? chassisBox.min.z : -0.1325) - 0.088;
    const spanZ = frontZ - rearZ;

    const rpmScale = powered ? THREE.MathUtils.clamp(avgRpm / 5200, 0.45, 2.2) : 0.0;
    const heatNorm = THREE.MathUtils.clamp((asicTempC - 35) / 48, 0, 1);
    const speedBase = (reducedMotion ? 0.35 : 1.0) * 0.62 * rpmScale;

    for (let i = 0; i < count; i++) {
      const slot = pFanSlot[i];
      const slotActive =
        powered &&
        (slot < 4 ? Boolean(fansPresent[slot]) : Boolean(psu1Present || psu2Present));

      const i3 = i * 3;
      if (!slotActive) {
        // Pause and hide stream on pulled fan/PSU bays
        colArr[i3] = 0;
        colArr[i3 + 1] = 0;
        colArr[i3 + 2] = 0;
        continue;
      }

      let u = pU[i] + dt * speedBase * pSpeed[i];
      if (u > 1.0) u -= 1.0;
      pU[i] = u;

      let laneCenterX;
      if (slot < 4) {
        laneCenterX = FAN_BAY_CENTERS_X[slot];
      } else {
        // PSU right side (+0.06..+0.21 m)
        laneCenterX = psu1Present && !psu2Present ? 0.175 : !psu1Present && psu2Present ? 0.097 : 0.136;
      }

      const spread = slot < 4 ? FAN_BAY_HALF_W : 0.048;
      let x = laneCenterX + pJitterX[i] * spread;
      let y = baseY + pLaneY[i] * 0.022;
      const z = frontZ - u * spanZ;

      // Subtle turbulence through front chevron intake & rear fan exhaust plume
      if (u < 0.22) {
        y += 0.008 * (1 - u / 0.22); // enters near upper V/Lambda chevron vents
      } else if (u > 0.72) {
        const ex = (u - 0.72) / 0.28;
        y += Math.sin(timeSec * 9.0 + pPhase[i]) * 0.005 * ex + ex * 0.008;
        x += Math.cos(timeSec * 7.5 + pPhase[i]) * 0.006 * ex;
      }

      posArr[i3] = x;
      posArr[i3 + 1] = y;
      posArr[i3 + 2] = z;

      if (u < 0.36) {
        tmpColor.copy(COLD_CYAN).lerp(MID_TEAL, u / 0.36);
      } else if (u < 0.7) {
        const k = (u - 0.36) / 0.34;
        tmpColor.copy(MID_TEAL).lerp(WARM_AMBER, k * (0.65 + heatNorm * 0.35));
      } else {
        const k = (u - 0.7) / 0.3;
        tmpColor.copy(WARM_AMBER).lerp(HOT_ORANGE, Math.min(1, k * (0.6 + heatNorm * 0.6)));
      }

      const edgeAlpha = u < 0.1 ? u / 0.1 : u > 0.86 ? (1.0 - u) / 0.14 : 1.0;
      colArr[i3] = tmpColor.r * edgeAlpha;
      colArr[i3 + 1] = tmpColor.g * edgeAlpha;
      colArr[i3 + 2] = tmpColor.b * edgeAlpha;
    }

    posAttr.needsUpdate = true;
    colAttr.needsUpdate = true;
  }

  return {
    group,
    setEnabled,
    isEnabled: () => enabled,
    setParticleCount,
    update,
  };
}
