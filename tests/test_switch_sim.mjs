// Unit Tests for MikroTik CRS518-16XS-2XQ-RM Simulation Engine & Canonical Spec Cross-Check
// Run with: node --test tests/test_switch_sim.mjs

import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import {
  QSFP28_SUPPORTED_MODES,
  SFP28_SUPPORTED_SPEEDS_GBPS,
  LED_MATERIAL_NAMES,
  HARDWARE_LIMITS,
  createInitialSwitchState,
  validateQsfp28Mode,
  validateSfp28Speed,
  validateSwitchState,
  computeTelemetry,
} from "../src/switch-sim.js";
import { PARTS_DATA, CAMERA_PRESETS, ROUTEROS_CLI_PRESETS } from "../hardware_data.js";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const specPath = path.resolve(__dirname, "../docs/spec.json");
const spec = JSON.parse(fs.readFileSync(specPath, "utf-8"));

test("Default healthy 1+1 PSU state computes balanced 50/50 power, 4 active fans, and zero faults", () => {
  const state = createInitialSwitchState();
  const t = computeTelemetry(state);

  assert.equal(t.powered, true);
  assert.equal(t.fault, false);
  assert.equal(t.alerts.length, 0);
  assert.equal(t.power.redundancyState, "REDUNDANT_1_PLUS_1");
  assert.equal(t.power.psuCountPresent, 2);
  assert.ok(t.power.totalPowerW >= HARDWARE_LIMITS.basePowerW);
  assert.ok(t.power.totalPowerW <= HARDWARE_LIMITS.nominalMaxPowerW);
  assert.equal(t.power.psu1.loadW, t.power.psu2.loadW);
  assert.equal(t.cooling.fansActiveCount, 4);
  assert.equal(t.cooling.nPlusOneCompensating, false);
  assert.equal(t.cooling.fanRpms.every((r) => r >= HARDWARE_LIMITS.fanMinRpm), true);
  assert.equal(t.switching.l2SwitchingCapacityTbps, 1.2);
  assert.equal(t.switching.nonBlockingThroughputGbps, 600);
  assert.equal(t.switching.mgmtPortLimitMbps, 100);
});

test("1+1 PSU Failover: pulling PSU 1 shifts 100% load to PSU 2 and triggers FAULT alert & LEDs", () => {
  const state = createInitialSwitchState();
  state.psu1Present = false;
  const t = computeTelemetry(state);

  assert.equal(t.powered, true);
  assert.equal(t.fault, true);
  assert.equal(t.power.redundancyState, "FAILOVER_SINGLE_PSU");
  assert.equal(t.power.psuFailover, true);
  assert.equal(t.power.psu1.loadW, 0);
  assert.equal(t.power.psu2.loadW, t.power.totalPowerW);
  assert.equal(t.leds.MT_LED_PWR1.on, false);
  assert.equal(t.leds.MT_LED_PWR2.on, true);
  assert.equal(t.leds.MT_LED_FAULT.on, true);
  assert.equal(t.leds.MT_LED_FAULT.mode, "alert_pulse");
  assert.ok(t.alerts.some((a) => a.includes("FAILOVER 1+1")));
});

test("Dual PSU Blackout: pulling both PSUs cuts power, fans, throughput, and turns LEDs off", () => {
  const state = createInitialSwitchState();
  state.psu1Present = false;
  state.psu2Present = false;
  const t = computeTelemetry(state);

  assert.equal(t.powered, false);
  assert.equal(t.power.redundancyState, "POWER_LOSS");
  assert.equal(t.power.totalPowerW, 0);
  assert.equal(t.cooling.avgActiveFanRpm, 0);
  assert.deepEqual(t.cooling.fanRpms, [0, 0, 0, 0]);
  assert.equal(t.cooling.asicTempC, state.ambientTempC);
  assert.equal(t.switching.liveThroughputGbps, 0);
  assert.equal(t.switching.l2SwitchingCapacityTbps, 0);
  assert.equal(t.leds.MT_LED_PWR1.on, false);
  assert.equal(t.leds.MT_LED_PWR2.on, false);
  assert.equal(t.leds.MT_LED_QSFP_Act.on, false);
  assert.equal(t.leds.MT_LED_SFP_Act.on, false);
  assert.equal(t.leds.MT_LED_USR.on, false);
});

test("N+1 Fan Compensation: pulling 1–2 MT-HotSwapFan modules ramps remaining RPM and escalates thermal status", () => {
  const baseState = createInitialSwitchState();
  const t4 = computeTelemetry(baseState);

  const state3 = createInitialSwitchState();
  state3.fansPresent = [true, false, true, true];
  const t3 = computeTelemetry(state3);

  assert.equal(t3.cooling.fansActiveCount, 3);
  assert.equal(t3.cooling.fanRpms[1], 0);
  assert.equal(t3.cooling.nPlusOneCompensating, true);
  assert.ok(
    t3.cooling.avgActiveFanRpm > t4.cooling.avgActiveFanRpm,
    `Expected 3-fan RPM (${t3.cooling.avgActiveFanRpm}) > 4-fan RPM (${t4.cooling.avgActiveFanRpm})`
  );
  assert.equal(t3.fault, true);

  const state2 = createInitialSwitchState();
  state2.fansPresent = [true, false, false, true];
  const t2 = computeTelemetry(state2);

  assert.equal(t2.cooling.fansActiveCount, 2);
  assert.equal(t2.cooling.fanRpms[1], 0);
  assert.equal(t2.cooling.fanRpms[2], 0);
  assert.ok(t2.cooling.avgActiveFanRpm > t3.cooling.avgActiveFanRpm);
  assert.equal(t2.cooling.thermalWarning, true);

  const state1 = createInitialSwitchState();
  state1.fansPresent = [true, false, false, false];
  const t1 = computeTelemetry(state1);
  assert.equal(t1.cooling.thermalFault, true);
  assert.equal(t1.cooling.fanRpms[0], HARDWARE_LIMITS.fanMaxRpm);
});

test("L3HW Offloading (98DX8525 600 Gbps) vs CPU QCA9531 software routing bottleneck (~0.45 Gbps)", () => {
  const hwState = createInitialSwitchState();
  hwState.l3hwOffload = true;
  hwState.trafficLoadPct = 80;
  const tHw = computeTelemetry(hwState);

  const cpuState = createInitialSwitchState();
  cpuState.l3hwOffload = false;
  cpuState.trafficLoadPct = 80;
  const tCpu = computeTelemetry(cpuState);

  assert.equal(tHw.switching.cpuBottleneck, false);
  assert.ok(tHw.switching.liveThroughputGbps > 250);
  assert.ok(tHw.switching.cpuLoadPct < 30);

  assert.equal(tCpu.switching.cpuBottleneck, true);
  assert.ok(tCpu.switching.liveThroughputGbps <= 0.45);
  assert.ok(tCpu.switching.cpuLoadPct >= 90);
  assert.equal(tCpu.leds.MT_LED_USR.mode, "amber_pulse");
  assert.ok(tCpu.alerts.some((a) => a.includes("0,45 Gbps")));
});

test("Official MikroTik QSFP28 mode rules: accepts all 7 valid modes and explicitly rejects 2x40G", () => {
  for (const mode of QSFP28_SUPPORTED_MODES) {
    const res = validateQsfp28Mode(mode);
    assert.equal(res.valid, true, `Expected ${mode} to be valid`);
    assert.ok(res.totalGbps > 0);
  }

  const bad2x40 = validateQsfp28Mode("2x40G");
  assert.equal(bad2x40.valid, false);
  assert.match(bad2x40.error, /2x40G/i);

  const badUnknown = validateQsfp28Mode("4x50G");
  assert.equal(badUnknown.valid, false);
});

test("Official MikroTik SFP28 speed rules: accepts 25G/10G/2.5G/1G and explicitly rejects 5G", () => {
  for (const spd of SFP28_SUPPORTED_SPEEDS_GBPS) {
    assert.equal(validateSfp28Speed(spd).valid, true);
    assert.equal(validateSfp28Speed(`${spd}G`).valid, true);
  }

  const bad5Num = validateSfp28Speed(5);
  assert.equal(bad5Num.valid, false);
  assert.match(bad5Num.error, /5G/i);

  const bad5Str = validateSfp28Speed("5G");
  assert.equal(bad5Str.valid, false);

  const stateInvalid = createInitialSwitchState();
  stateInvalid.optics.qsfp1.mode = "2x40G";
  stateInvalid.optics.sfp28SpeedGbps = 5;
  const check = validateSwitchState(stateInvalid);
  assert.equal(check.valid, false);
  assert.equal(check.errors.length, 2);
});

test("All 6 canonical LED materials from docs/spec.json are mapped in telemetry.leds", () => {
  const specLedNames = spec.animated_led_materials.map((m) => m.name);
  assert.deepEqual([...LED_MATERIAL_NAMES], specLedNames);

  const t = computeTelemetry(createInitialSwitchState());
  for (const name of specLedNames) {
    assert.ok(t.leds[name], `Missing LED state for ${name}`);
    assert.equal(typeof t.leds[name].hex, "number");
    assert.equal(typeof t.leds[name].intensity, "number");
  }
});

test("PARTS_DATA IDs, ordering (1..13), and hotSwapChildren match docs/spec.json 1:1", () => {
  const specNodeIds = spec.glb_nodes.map((n) => n.id);
  const dataNodeIds = PARTS_DATA.map((p) => p.id);

  assert.equal(PARTS_DATA.length, 13);
  assert.deepEqual(dataNodeIds, specNodeIds);

  PARTS_DATA.forEach((part, idx) => {
    assert.equal(part.index, idx + 1);
    assert.ok(part.name.length > 0);
    assert.ok(part.description.length > 20);
    assert.ok(Array.isArray(part.specs) && part.specs.length >= 3);
  });

  // Verify hot-swap child node IDs against docs/spec.json
  const specById = new Map(spec.glb_nodes.map((n) => [n.id, n]));
  for (const parentId of ["HotSwap_PSUs_2x", "HotSwap_Fans_4x", "Pluggable_Optics_Kit"]) {
    const part = PARTS_DATA.find((p) => p.id === parentId);
    const specNode = specById.get(parentId);
    assert.deepEqual(
      part.hotSwapChildren.map((c) => c.nodeId),
      specNode.children.map((c) => c.id)
    );
  }

  // Verify required camera presets & CLI presets exist
  for (const camKey of ["iso", "front", "pcb", "rear", "top"]) {
    assert.ok(CAMERA_PRESETS[camKey], `Missing camera preset ${camKey}`);
  }
  for (const cliKey of ["l3hw", "vlan", "mlag", "breakout"]) {
    assert.ok(ROUTEROS_CLI_PRESETS[cliKey]?.code.length > 20, `Missing CLI preset ${cliKey}`);
  }
});
