// GLB Loader (UASTC KTX2 + MeshoptDecoder), 13 Canonical + 12 Child Node Registry,
// Max Anisotropy + Trilinear Mipmap Texture Filtering, Deterministic Frame 1..60 Exploded View,
// Non-Destructive Part Selection (emissive <= 0.22), Live Hot-Swap 3D Slide Animations & 6-LED Animator

import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { KTX2Loader } from "three/addons/loaders/KTX2Loader.js";
import { MeshoptDecoder } from "three/addons/libs/meshopt_decoder.module.js";
import { PARTS_DATA } from "../hardware_data.js";
import { LED_MATERIAL_NAMES } from "./switch-sim.js";

const GLB_URL = "./assets/mikrotik_crs518_16xs_2xq.glb";
const BASIS_TRANSCODER_PATH =
  "https://cdn.jsdelivr.net/npm/three@0.170.0/examples/jsm/libs/basis/";

const DEFAULT_ANIM_START = 1 / 24;
const DEFAULT_ANIM_END = 60 / 24;

const TEXTURE_SLOTS = [
  "map",
  "normalMap",
  "roughnessMap",
  "metalnessMap",
  "emissiveMap",
  "aoMap",
];

// glTF Y-up coordinate mapping: front = +Z, rear = -Z
const HOTSWAP_SLIDE_CONFIG = Object.freeze({
  PSU_Module_1: { axis: "z", pullDeltaM: -0.09, kind: "psu", index: 1 },
  PSU_Module_2: { axis: "z", pullDeltaM: -0.09, kind: "psu", index: 2 },
  Fan_Module_1: { axis: "z", pullDeltaM: -0.055, kind: "fan", index: 0 },
  Fan_Module_2: { axis: "z", pullDeltaM: -0.055, kind: "fan", index: 1 },
  Fan_Module_3: { axis: "z", pullDeltaM: -0.055, kind: "fan", index: 2 },
  Fan_Module_4: { axis: "z", pullDeltaM: -0.055, kind: "fan", index: 3 },
  Optic_QSFP28_1: { axis: "z", pullDeltaM: 0.045, kind: "optic", key: "qsfp1" },
  Optic_SFP28_1: { axis: "z", pullDeltaM: 0.045, kind: "optic", key: "sfp1" },
  Optic_SFP28_2: { axis: "z", pullDeltaM: 0.045, kind: "optic", key: "sfp2" },
});

const CHILD_NODE_NAMES = Object.freeze([
  "Status_Telemetry_Plate",
  "Rack_Ear_Left",
  "Rack_Ear_Right",
  "Optic_QSFP28_1",
  "Optic_SFP28_1",
  "Optic_SFP28_2",
  "Fan_Module_1",
  "Fan_Module_2",
  "Fan_Module_3",
  "Fan_Module_4",
  "PSU_Module_1",
  "PSU_Module_2",
]);

function collectOwnMeshes(node, allPartIds) {
  const result = [];
  if (node.isMesh) result.push(node);
  node.children.forEach((child) => {
    if (allPartIds.has(child.name)) return;
    result.push(...collectOwnMeshes(child, allPartIds));
  });
  return result;
}

export function getWorldBox(obj) {
  const box = new THREE.Box3();
  if (!obj) return box;
  obj.updateWorldMatrix(true, true);
  box.setFromObject(obj);
  return box;
}

export function createModelController({ renderer, scene, requestRender }) {
  let rootModel = null;
  let mixer = null;
  let animActions = [];
  let animStart = DEFAULT_ANIM_START;
  let animEnd = DEFAULT_ANIM_END;
  let appliedMaxAnisotropy = 1;
  let totalNodeCount = 0;

  const partNodes = new Map();
  const childNodes = new Map();
  const partMeshes = new Map();
  const partHidden = new Map();
  const loadedCanonicalNodes = [];
  const loadedChildNodes = [];

  // Original emissive storage for non-destructive selection highlighting (NEVER modifies albedo/color!)
  const originalEmissive = new WeakMap();

  // Hot-swap smooth slide state per node
  const hotSwapEntries = new Map();
  const tmpQuat = new THREE.Quaternion();
  const tmpVec = new THREE.Vector3();

  // All 6 canonical LED materials
  const ledMaterials = new Map(LED_MATERIAL_NAMES.map((n) => [n, []]));
  const ledMatSet = new WeakSet();

  PARTS_DATA.forEach((p) => partHidden.set(p.id, false));

  function worldDeltaToLocal(obj, wx, wy, wz) {
    tmpVec.set(wx, wy, wz);
    if (obj.parent) {
      obj.parent.getWorldQuaternion(tmpQuat);
      tmpQuat.invert();
      tmpVec.applyQuaternion(tmpQuat);
    }
    return tmpVec;
  }

  /**
   * Non-destructive emissive highlight (strictly capped <= 0.22; never touches PBR albedo/color).
   */
  function applyMeshEmissive(mesh, hexColor, intensity) {
    const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
    const safeIntensity = Math.min(0.22, Math.max(0, Number(intensity) || 0));
    mats.forEach((m) => {
      if (!m || !("emissive" in m) || ledMatSet.has(m)) return;
      if (!originalEmissive.has(m)) {
        originalEmissive.set(m, {
          color: m.emissive.clone(),
          intensity: m.emissiveIntensity ?? 1,
        });
      }
      const orig = originalEmissive.get(m);
      if (hexColor === null) {
        m.emissive.copy(orig.color);
        m.emissiveIntensity = orig.intensity;
      } else {
        m.emissive.setHex(hexColor);
        m.emissiveIntensity = safeIntensity;
      }
    });
  }

  function updatePartHighlights(selectedPartId, hoveredPartId) {
    PARTS_DATA.forEach((part) => {
      const meshes = partMeshes.get(part.id) || [];
      const isSelected = part.id === selectedPartId;
      const isHovered = !isSelected && part.id === hoveredPartId;
      meshes.forEach((m) => {
        if (isSelected) {
          applyMeshEmissive(m, 0x38bdf8, 0.18);
        } else if (isHovered) {
          applyMeshEmissive(m, 0x38bdf8, 0.09);
        } else {
          applyMeshEmissive(m, null, 0);
        }
      });
    });
    if (requestRender) requestRender();
  }

  function applyHotSwapOffsetsToNodes() {
    hotSwapEntries.forEach((entry) => {
      const localOff = worldDeltaToLocal(entry.obj, 0, 0, entry.currentZ);
      entry.obj.position.copy(entry.animBasePos).add(localOff);
    });
    if (rootModel) rootModel.updateMatrixWorld(true);
  }

  function applyExplodeNorm(value01) {
    const clamped = THREE.MathUtils.clamp(Number(value01) || 0, 0, 1);
    if (mixer && animActions.length > 0) {
      const t = THREE.MathUtils.lerp(animStart, animEnd, clamped);
      for (const action of animActions) {
        const clipDuration = action.getClip().duration;
        action.enabled = true;
        action.paused = true;
        action.time = THREE.MathUtils.clamp(t, 0, Math.max(0, clipDuration - 1e-4));
      }
      mixer.update(0);
      // Capture animated base position for every hot-swap child before layering live hot-swap slide
      hotSwapEntries.forEach((entry) => {
        entry.animBasePos.copy(entry.obj.position);
      });
      applyHotSwapOffsetsToNodes();
    }
    if (requestRender) requestRender();
    return clamped;
  }

  /**
   * Sets target slide positions for PSU_Module_1..2, Fan_Module_1..4, Optic_QSFP28_1, Optic_SFP28_1..2.
   */
  function syncHotSwapTargets(switchState) {
    if (!switchState) return;
    const optics = switchState.optics || {};
    const sfpCount = Number(optics.activeSfp28Count ?? 12);

    const targets = {
      PSU_Module_1: switchState.psu1Present ? 0 : HOTSWAP_SLIDE_CONFIG.PSU_Module_1.pullDeltaM,
      PSU_Module_2: switchState.psu2Present ? 0 : HOTSWAP_SLIDE_CONFIG.PSU_Module_2.pullDeltaM,
      Fan_Module_1: switchState.fansPresent?.[0] ? 0 : HOTSWAP_SLIDE_CONFIG.Fan_Module_1.pullDeltaM,
      Fan_Module_2: switchState.fansPresent?.[1] ? 0 : HOTSWAP_SLIDE_CONFIG.Fan_Module_2.pullDeltaM,
      Fan_Module_3: switchState.fansPresent?.[2] ? 0 : HOTSWAP_SLIDE_CONFIG.Fan_Module_3.pullDeltaM,
      Fan_Module_4: switchState.fansPresent?.[3] ? 0 : HOTSWAP_SLIDE_CONFIG.Fan_Module_4.pullDeltaM,
      Optic_QSFP28_1: optics.qsfp1?.present ? 0 : HOTSWAP_SLIDE_CONFIG.Optic_QSFP28_1.pullDeltaM,
      Optic_SFP28_1: sfpCount >= 1 ? 0 : HOTSWAP_SLIDE_CONFIG.Optic_SFP28_1.pullDeltaM,
      Optic_SFP28_2: sfpCount >= 4 ? 0 : HOTSWAP_SLIDE_CONFIG.Optic_SFP28_2.pullDeltaM,
    };

    hotSwapEntries.forEach((entry, name) => {
      if (name in targets) {
        entry.targetZ = targets[name];
      }
    });
    if (requestRender) requestRender();
  }

  function updateHotSwapAnimations(dt, reducedMotion = false) {
    let moving = false;
    const speed = reducedMotion ? 24 : 9.5;
    const alpha = Math.min(1, dt * speed);

    hotSwapEntries.forEach((entry) => {
      const diff = entry.targetZ - entry.currentZ;
      if (Math.abs(diff) > 0.00025) {
        entry.currentZ += diff * alpha;
        moving = true;
      } else if (entry.currentZ !== entry.targetZ) {
        entry.currentZ = entry.targetZ;
        moving = true;
      }
    });

    if (moving) {
      applyHotSwapOffsetsToNodes();
    }
    return moving;
  }

  function animateLEDs(timeSec, telemetry) {
    if (!telemetry || !telemetry.leds) return;
    const leds = telemetry.leds;

    for (const matName of LED_MATERIAL_NAMES) {
      const mats = ledMaterials.get(matName);
      const spec = leds[matName];
      if (!mats || mats.length === 0 || !spec) continue;

      let intensity = spec.intensity;
      if (spec.mode === "alert_pulse") {
        intensity = spec.intensity * (0.3 + 0.7 * (0.5 + 0.5 * Math.sin(timeSec * 8.5)));
      } else if (spec.mode === "slow_heartbeat") {
        intensity = spec.intensity * (0.55 + 0.45 * (0.5 + 0.5 * Math.sin(timeSec * 2.4)));
      } else if (spec.mode === "amber_pulse") {
        intensity = spec.intensity * (0.35 + 0.65 * (0.5 + 0.5 * Math.sin(timeSec * 6.0)));
      } else if (spec.mode === "high_speed_link_blink") {
        const hz = spec.rateHz || 10;
        const burst =
          0.45 +
          0.35 * Math.sin(timeSec * hz * 1.4) +
          0.2 * Math.cos(timeSec * hz * 2.7);
        intensity = spec.intensity * Math.max(0.18, burst);
      } else if (spec.mode === "traffic_burst_blink") {
        const hz = spec.rateHz || 8;
        const burst =
          0.4 +
          0.4 * Math.sin(timeSec * hz * 1.2 + 1.1) +
          0.2 * Math.cos(timeSec * hz * 2.3);
        intensity = spec.intensity * Math.max(0.15, burst);
      }

      mats.forEach((m) => {
        if ("emissive" in m) {
          m.emissive.setHex(spec.hex);
          m.emissiveIntensity = intensity;
        }
      });
    }
  }

  function getPartWorldBox(partId) {
    const node = partNodes.get(partId);
    if (!node) return new THREE.Box3();
    return getWorldBox(node);
  }

  function getPartWorldCenter(partId) {
    const box = getPartWorldBox(partId);
    if (box.isEmpty()) return null;
    const c = new THREE.Vector3();
    box.getCenter(c);
    return c;
  }

  function getChassisWorldBox() {
    const base = partNodes.get("Chassis_Base_Tray") || rootModel;
    return getWorldBox(base);
  }

  function setPartVisibility(partId, visible) {
    partHidden.set(partId, !visible);
    const meshes = partMeshes.get(partId) || [];
    meshes.forEach((m) => {
      m.visible = visible;
    });
    if (requestRender) requestRender();
  }

  function isPartHidden(partId) {
    return Boolean(partHidden.get(partId));
  }

  function load({ onProgress, onLoaded, onError }) {
    if (!renderer || !scene) return;

    const ktx2Loader = new KTX2Loader();
    ktx2Loader.setTranscoderPath(BASIS_TRANSCODER_PATH);
    ktx2Loader.detectSupport(renderer);

    const gltfLoader = new GLTFLoader();
    gltfLoader.setKTX2Loader(ktx2Loader);
    gltfLoader.setMeshoptDecoder(MeshoptDecoder);

    gltfLoader.load(
      GLB_URL,
      (gltf) => {
        rootModel = gltf.scene;
        scene.add(rootModel);

        appliedMaxAnisotropy = renderer.capabilities.getMaxAnisotropy();
        totalNodeCount = 0;

        rootModel.traverse((obj) => {
          totalNodeCount++;
          if (!obj.isMesh) return;
          obj.castShadow = true;
          obj.receiveShadow = true;

          const cloneAndRegister = (mat) => {
            if (!mat) return mat;
            const origName = mat.name || "";
            const cloned = mat.clone();

            // Mandatory v1.2.0 texture quality: max anisotropy + trilinear mipmap filtering on ALL loaded textures
            for (const slot of TEXTURE_SLOTS) {
              const tex = cloned[slot];
              if (tex) {
                tex.anisotropy = appliedMaxAnisotropy;
                tex.minFilter = THREE.LinearMipmapLinearFilter;
                tex.magFilter = THREE.LinearFilter;
                tex.needsUpdate = true;
              }
            }

            if (ledMaterials.has(origName)) {
              ledMaterials.get(origName).push(cloned);
              ledMatSet.add(cloned);
            }
            return cloned;
          };

          if (Array.isArray(obj.material)) {
            obj.material = obj.material.map(cloneAndRegister);
          } else if (obj.material) {
            obj.material = cloneAndRegister(obj.material);
          }
        });

        rootModel.updateMatrixWorld(true);

        // Register all 13 canonical parent nodes
        const allPartIds = new Set(PARTS_DATA.map((p) => p.id));
        PARTS_DATA.forEach((part) => {
          const node = rootModel.getObjectByName(part.id);
          if (node) {
            partNodes.set(part.id, node);
            loadedCanonicalNodes.push(part.id);
            const ownMeshes = collectOwnMeshes(node, allPartIds);
            partMeshes.set(part.id, ownMeshes);
            ownMeshes.forEach((m) => {
              m.userData.partId = part.id;
            });
          }
        });

        // Register all 12 canonical child nodes + hot-swap animation entries
        CHILD_NODE_NAMES.forEach((name) => {
          const node = rootModel.getObjectByName(name);
          if (node) {
            childNodes.set(name, node);
            loadedChildNodes.push(name);
            if (name in HOTSWAP_SLIDE_CONFIG) {
              hotSwapEntries.set(name, {
                obj: node,
                animBasePos: node.position.clone(),
                currentZ: 0,
                targetZ: 0,
                config: HOTSWAP_SLIDE_CONFIG[name],
              });
              node.traverse((o) => {
                if (o.isMesh) {
                  o.userData.hotSwapNode = name;
                }
              });
            }
          }
        });

        // Configure deterministic AnimationMixer across Frame 1..60
        if (gltf.animations && gltf.animations.length > 0) {
          mixer = new THREE.AnimationMixer(rootModel);
          let minT = Infinity;
          let maxT = -Infinity;

          animActions = gltf.animations.map((clip) => {
            clip.tracks.forEach((tr) => {
              if (tr.times && tr.times.length > 0) {
                minT = Math.min(minT, tr.times[0]);
                maxT = Math.max(maxT, tr.times[tr.times.length - 1]);
              }
            });
            const action = mixer.clipAction(clip);
            action.setLoop(THREE.LoopOnce, 1);
            action.clampWhenFinished = true;
            action.enabled = true;
            action.paused = true;
            action.play();
            return action;
          });

          if (Number.isFinite(minT) && Number.isFinite(maxT) && maxT > minT) {
            animStart = minT;
            animEnd = maxT;
          }
        }

        // Initialize at Frame 1 (0% assembled)
        applyExplodeNorm(0.0);

        ktx2Loader.dispose();
        if (onLoaded) {
          onLoaded({
            rootModel,
            loadedCanonicalNodes: [...loadedCanonicalNodes],
            loadedChildNodes: [...loadedChildNodes],
            totalNodeCount,
            appliedMaxAnisotropy,
            statusTelemetryPlate: childNodes.get("Status_Telemetry_Plate") || null,
            ledCounts: Object.fromEntries(
              Array.from(ledMaterials.entries()).map(([k, v]) => [k, v.length])
            ),
          });
        }
      },
      (xhr) => {
        if (onProgress) onProgress(xhr);
      },
      (err) => {
        ktx2Loader.dispose();
        if (onError) onError(err);
      }
    );
  }

  return {
    load,
    getRootModel: () => rootModel,
    getAppliedMaxAnisotropy: () => appliedMaxAnisotropy,
    getTotalNodeCount: () => totalNodeCount,
    partNodes,
    childNodes,
    partMeshes,
    loadedCanonicalNodes,
    loadedChildNodes,
    applyExplodeNorm,
    updatePartHighlights,
    syncHotSwapTargets,
    updateHotSwapAnimations,
    animateLEDs,
    getPartWorldBox,
    getPartWorldCenter,
    getChassisWorldBox,
    setPartVisibility,
    isPartHidden,
  };
}
