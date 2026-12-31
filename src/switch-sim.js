// Pure ES6 Telemetry, Power/Cooling Physics & Hardware Rules Engine for MikroTik CRS518-16XS-2XQ-RM
// ZERO DOM / ZERO Three.js dependencies — tested directly under `node --test`.

export const QSFP28_SUPPORTED_MODES = Object.freeze([
  "1x100G",
  "2x50G",
  "1x50G",
  "1x40G",
  "4x25G",
  "4x10G",
  "4x1G",
]);

export const SFP28_SUPPORTED_SPEEDS_GBPS = Object.freeze([25, 10, 2.5, 1]);

export const LED_MATERIAL_NAMES = Object.freeze([
  "MT_LED_PWR1",
  "MT_LED_PWR2",
  "MT_LED_FAULT",
  "MT_LED_USR",
  "MT_LED_QSFP_Act",
  "MT_LED_SFP_Act",
]);

export const HARDWARE_LIMITS = Object.freeze({
  psuRatedW: 150,
  psuVoltageV: 12.0,
  psuMaxCurrentA: 12.5,
  basePowerW: 45.0,
  nominalMaxPowerW: 77.0,
  peakPowerCeilingW: 95.0,
  fanMinRpm: 3200,
  fanMaxRpm: 11500,
  switchingCapacityTbps: 1.2,
  nonBlockingThroughputGbps: 600,
  maxForwardingRateMpps: 600,
  cpuSwRoutingMaxGbps: 0.45,
  mgmtPortMaxMbps: 100,
  asicInterconnectGbps: 1.0,
  maxSfp28Ports: 16,
});

const QSFP_MODE_SPEC = Object.freeze({
  "1x100G": { lanes: 1, laneSpeedGbps: 100, totalGbps: 100 },
  "2x50G": { lanes: 2, laneSpeedGbps: 50, totalGbps: 100 },
  "1x50G": { lanes: 1, laneSpeedGbps: 50, totalGbps: 50 },
  "1x40G": { lanes: 1, laneSpeedGbps: 40, totalGbps: 40 },
  "4x25G": { lanes: 4, laneSpeedGbps: 25, totalGbps: 100 },
  "4x10G": { lanes: 4, laneSpeedGbps: 10, totalGbps: 40 },
  "4x1G": { lanes: 4, laneSpeedGbps: 1, totalGbps: 4 },
});

function clamp(v, lo, hi) {
  return Math.min(hi, Math.max(lo, v));
}

function round1(v) {
  return Math.round(v * 10) / 10;
}

function round2(v) {
  return Math.round(v * 100) / 100;
}

export function createInitialSwitchState() {
  return {
    psu1Present: true,
    psu2Present: true,
    fansPresent: [true, true, true, true],
    optics: {
      qsfp1: { present: true, mode: "1x100G" },
      qsfp2: { present: false, mode: "1x100G" },
      activeSfp28Count: 12,
      sfp28SpeedGbps: 25,
    },
    l3hwOffload: true,
    ambientTempC: 24,
    trafficLoadPct: 62,
  };
}

/**
 * Validates QSFP28 breakout / speed mode against official MikroTik CRS518 hardware rules.
 * Explicitly rejects `2x40G` (not supported by Marvell Prestera 98DX8525 SerDes mapping).
 */
export function validateQsfp28Mode(mode) {
  const normalized = String(mode || "").trim();
  if (normalized.toLowerCase() === "2x40g") {
    return {
      valid: false,
      mode: normalized,
      lanes: 0,
      laneSpeedGbps: 0,
      totalGbps: 0,
      error:
        "Režim 2x40G není na CRS518-16XS-2XQ-RM podporován (povolené režimy: 1x100G, 2x50G, 1x50G, 1x40G, 4x25G, 4x10G, 4x1G).",
    };
  }
  const spec = QSFP_MODE_SPEC[normalized];
  if (!spec) {
    return {
      valid: false,
      mode: normalized,
      lanes: 0,
      laneSpeedGbps: 0,
      totalGbps: 0,
      error: `Nepodporovaný režim QSFP28 "${normalized}". Povolené režimy: ${QSFP28_SUPPORTED_MODES.join(", ")}.`,
    };
  }
  return {
    valid: true,
    mode: normalized,
    lanes: spec.lanes,
    laneSpeedGbps: spec.laneSpeedGbps,
    totalGbps: spec.totalGbps,
  };
}

/**
 * Validates SFP28 port speed against official MikroTik CRS518 hardware rules.
 * Supports 25G, 10G, 2.5G, 1G; explicitly rejects 5G / 5GBASE-R.
 */
export function validateSfp28Speed(speedInput) {
  let num = speedInput;
  if (typeof speedInput === "string") {
    const cleaned = speedInput.trim().toUpperCase().replace(/GBPS$|G$/, "");
    num = Number(cleaned);
  }
  if (!Number.isFinite(num)) {
    return {
      valid: false,
      speedGbps: 0,
      error: `Neplatná rychlost SFP28 "${speedInput}". Povolené rychlosti: 25G, 10G, 2.5G, 1G.`,
    };
  }
  if (num === 5) {
    return {
      valid: false,
      speedGbps: 5,
      error:
        "Rychlost 5G (5GBASE-R) není na SFP28 portech CRS518-16XS-2XQ-RM podporována (povolené: 25G, 10G, 2.5G, 1G).",
    };
  }
  if (!SFP28_SUPPORTED_SPEEDS_GBPS.includes(num)) {
    return {
      valid: false,
      speedGbps: num,
      error: `Nepodporovaná rychlost SFP28 ${num}G. Povolené rychlosti: 25G, 10G, 2.5G, 1G.`,
    };
  }
  return {
    valid: true,
    speedGbps: num,
  };
}

export function validateSwitchState(state) {
  const errors = [];
  if (!state || typeof state !== "object") {
    return { valid: false, errors: ["State object is required."] };
  }
  if (!Array.isArray(state.fansPresent) || state.fansPresent.length !== 4) {
    errors.push("fansPresent must be a 4-element boolean array.");
  }
  if (!state.optics || typeof state.optics !== "object") {
    errors.push("optics configuration is required.");
  } else {
    const q1 = validateQsfp28Mode(state.optics.qsfp1?.mode ?? "1x100G");
    const q2 = validateQsfp28Mode(state.optics.qsfp2?.mode ?? "1x100G");
    const sfp = validateSfp28Speed(state.optics.sfp28SpeedGbps ?? 25);
    if (!q1.valid) errors.push(`qsfp1: ${q1.error}`);
    if (!q2.valid) errors.push(`qsfp2: ${q2.error}`);
    if (!sfp.valid) errors.push(`sfp28: ${sfp.error}`);
    const cnt = Number(state.optics.activeSfp28Count ?? 0);
    if (!Number.isInteger(cnt) || cnt < 0 || cnt > HARDWARE_LIMITS.maxSfp28Ports) {
      errors.push(`activeSfp28Count must be integer 0..${HARDWARE_LIMITS.maxSfp28Ports}.`);
    }
  }
  return { valid: errors.length === 0, errors };
}

/**
 * Computes complete deterministic switch telemetry (power, PSU failover, N+1 fan PWM curve,
 * ASIC/PCB/QSFP thermal model, L2/L3HW vs QCA9531 CPU throughput, and all 6 GLB LED states).
 */
export function computeTelemetry(inputState) {
  const defaults = createInitialSwitchState();
  const state = {
    ...defaults,
    ...(inputState || {}),
    fansPresent:
      Array.isArray(inputState?.fansPresent) && inputState.fansPresent.length === 4
        ? inputState.fansPresent.map(Boolean)
        : [...defaults.fansPresent],
    optics: {
      ...defaults.optics,
      ...(inputState?.optics || {}),
      qsfp1: { ...defaults.optics.qsfp1, ...(inputState?.optics?.qsfp1 || {}) },
      qsfp2: { ...defaults.optics.qsfp2, ...(inputState?.optics?.qsfp2 || {}) },
    },
  };

  const psu1Present = Boolean(state.psu1Present);
  const psu2Present = Boolean(state.psu2Present);
  const psuCountPresent = (psu1Present ? 1 : 0) + (psu2Present ? 1 : 0);
  const powered = psuCountPresent > 0;

  const fansPresent = state.fansPresent;
  const fansActiveCount = fansPresent.filter(Boolean).length;
  const missingFans = 4 - fansActiveCount;

  const ambientTempC = clamp(Number(state.ambientTempC ?? 24), -40, 70);
  const trafficLoadPct = clamp(Number(state.trafficLoadPct ?? 0), 0, 100);
  const l3hwOffload = Boolean(state.l3hwOffload);

  // Optics validation & active link capacity
  const q1Check = validateQsfp28Mode(state.optics.qsfp1.mode);
  const q2Check = validateQsfp28Mode(state.optics.qsfp2.mode);
  const sfpCheck = validateSfp28Speed(state.optics.sfp28SpeedGbps);
  const activeSfp28Count = clamp(
    Math.round(Number(state.optics.activeSfp28Count ?? 0)),
    0,
    HARDWARE_LIMITS.maxSfp28Ports
  );

  const qsfp1Active = powered && Boolean(state.optics.qsfp1.present) && q1Check.valid;
  const qsfp2Active = powered && Boolean(state.optics.qsfp2.present) && q2Check.valid;
  const sfp28Active = powered && activeSfp28Count > 0 && sfpCheck.valid;

  const qsfp1CapacityGbps = qsfp1Active ? q1Check.totalGbps : 0;
  const qsfp2CapacityGbps = qsfp2Active ? q2Check.totalGbps : 0;
  const sfp28CapacityGbps = sfp28Active ? activeSfp28Count * sfpCheck.speedGbps : 0;
  const activePortCapacityGbps = Math.min(
    HARDWARE_LIMITS.nonBlockingThroughputGbps,
    qsfp1CapacityGbps + qsfp2CapacityGbps + sfp28CapacityGbps
  );

  // Power draw model: 45 W base chassis + optics + dynamic SerDes/fabric load (up to 77 W nominal, 95 W peak ceiling)
  let totalPowerW = 0;
  let opticsPowerW = 0;
  if (powered) {
    const qsfpPower = (qsfp1Active ? 4.5 : 0) + (qsfp2Active ? 4.5 : 0);
    const sfpPerPortW = sfpCheck.speedGbps >= 25 ? 1.15 : sfpCheck.speedGbps >= 10 ? 0.9 : 0.65;
    const sfpPower = sfp28Active ? activeSfp28Count * sfpPerPortW : 0;
    opticsPowerW = round1(qsfpPower + sfpPower);
    const trafficDynamicW = (trafficLoadPct / 100) * (l3hwOffload ? 6.5 : 2.2);
    const fanOverheadW = missingFans > 0 && fansActiveCount > 0 ? missingFans * 2.4 : 0;
    totalPowerW = round1(
      clamp(
        HARDWARE_LIMITS.basePowerW + opticsPowerW + trafficDynamicW + fanOverheadW,
        HARDWARE_LIMITS.basePowerW,
        HARDWARE_LIMITS.peakPowerCeilingW
      )
    );
  }

  // 1+1 Redundant 12POW150 load sharing (50/50 dual, 100% single failover)
  let redundancyState = "POWER_LOSS";
  let psu1LoadW = 0;
  let psu2LoadW = 0;
  if (psu1Present && psu2Present) {
    redundancyState = "REDUNDANT_1_PLUS_1";
    psu1LoadW = round1(totalPowerW * 0.5);
    psu2LoadW = round1(totalPowerW * 0.5);
  } else if (psu1Present) {
    redundancyState = "FAILOVER_SINGLE_PSU";
    psu1LoadW = totalPowerW;
    psu2LoadW = 0;
  } else if (psu2Present) {
    redundancyState = "FAILOVER_SINGLE_PSU";
    psu1LoadW = 0;
    psu2LoadW = totalPowerW;
  }

  const psu1LoadPct = round1((psu1LoadW / HARDWARE_LIMITS.psuRatedW) * 100);
  const psu2LoadPct = round1((psu2LoadW / HARDWARE_LIMITS.psuRatedW) * 100);
  const psu1CurrentA = round2(psu1LoadW / HARDWARE_LIMITS.psuVoltageV);
  const psu2CurrentA = round2(psu2LoadW / HARDWARE_LIMITS.psuVoltageV);

  // Cooling & N+1 Fan PWM Curve (3200–11500 RPM)
  let targetFanRpm = 0;
  if (powered && fansActiveCount > 0) {
    const loadNorm = clamp(
      (totalPowerW - HARDWARE_LIMITS.basePowerW) /
        (HARDWARE_LIMITS.nominalMaxPowerW - HARDWARE_LIMITS.basePowerW),
      0,
      1.3
    );
    const ambientBoost = Math.max(0, ambientTempC - 22) * 115;
    let baseRpm = HARDWARE_LIMITS.fanMinRpm + loadNorm * 2600 + ambientBoost;

    // Automatic N+1 fan compensation when 1+ fan modules are hot-swapped out
    if (fansActiveCount === 3) {
      baseRpm = Math.max(baseRpm * 1.38, 6900);
    } else if (fansActiveCount === 2) {
      baseRpm = Math.max(baseRpm * 1.85, 9600);
    } else if (fansActiveCount === 1) {
      baseRpm = HARDWARE_LIMITS.fanMaxRpm;
    }

    targetFanRpm = Math.round(
      clamp(baseRpm, HARDWARE_LIMITS.fanMinRpm, HARDWARE_LIMITS.fanMaxRpm)
    );
  }

  const fanRpms = fansPresent.map((present, idx) => {
    if (!powered || !present) return 0;
    if (targetFanRpm >= HARDWARE_LIMITS.fanMaxRpm) return HARDWARE_LIMITS.fanMaxRpm;
    // Slight realistic +/- 45 RPM tachometer spread per physical fan
    const jitter = (idx - 1.5) * 30;
    return Math.round(
      clamp(targetFanRpm + jitter, HARDWARE_LIMITS.fanMinRpm, HARDWARE_LIMITS.fanMaxRpm)
    );
  });

  const avgActiveFanRpm =
    powered && fansActiveCount > 0
      ? Math.round(fanRpms.reduce((acc, r) => acc + r, 0) / fansActiveCount)
      : 0;

  // Thermal model: ASIC 98DX8525, PCB, QSFP28 cage, Management CPU QCA9531
  let asicTempC = ambientTempC;
  let pcbTempC = ambientTempC;
  let qsfpCageTempC = ambientTempC;
  let cpuTempC = ambientTempC;

  if (powered) {
    // Airflow effectiveness relative to 4 nominal fans
    const airflowRatio =
      fansActiveCount === 0
        ? 0.08
        : clamp((fansActiveCount / 4) * (avgActiveFanRpm / 4600), 0.22, 1.35);
    const thermalResistanceFactor = 1 / Math.pow(airflowRatio, 0.58);

    const asicRise = (18 + (totalPowerW - 45) * 0.36) * thermalResistanceFactor;
    const pcbRise = (10 + (totalPowerW - 45) * 0.22) * thermalResistanceFactor;
    const qsfpPowerFactor = (qsfp1Active ? 1 : 0) + (qsfp2Active ? 1 : 0);
    const qsfpRise =
      (11 + qsfpPowerFactor * 6.5 + (trafficLoadPct / 100) * 4.5) *
      thermalResistanceFactor;
    const cpuRise = (14 + (l3hwOffload ? 3 : 11)) * Math.min(1.4, thermalResistanceFactor);

    asicTempC = round1(clamp(ambientTempC + asicRise, ambientTempC, 108));
    pcbTempC = round1(clamp(ambientTempC + pcbRise, ambientTempC, 92));
    qsfpCageTempC = round1(clamp(ambientTempC + qsfpRise, ambientTempC, 96));
    cpuTempC = round1(clamp(ambientTempC + cpuRise, ambientTempC, 95));
  }

  const thermalWarning = powered && (asicTempC >= 72 || fansActiveCount <= 2);
  const thermalFault = powered && (asicTempC >= 85 || fansActiveCount <= 1);

  // Throughput & Forwarding Capacity (L3HW 98DX8525 vs QCA9531 CPU software routing)
  const demandedGbps = activePortCapacityGbps * (trafficLoadPct / 100);
  let liveThroughputGbps = 0;
  let maxL3RoutingGbps = 0;
  let forwardingRateMpps = 0;
  let cpuLoadPct = 0;
  let cpuBottleneck = false;

  if (powered) {
    if (l3hwOffload) {
      maxL3RoutingGbps = HARDWARE_LIMITS.nonBlockingThroughputGbps;
      liveThroughputGbps = round2(Math.min(maxL3RoutingGbps, demandedGbps));
      forwardingRateMpps = round1(
        clamp(liveThroughputGbps * 1.0, 0, HARDWARE_LIMITS.maxForwardingRateMpps)
      );
      cpuLoadPct = Math.round(clamp(5 + trafficLoadPct * 0.14, 4, 24));
      cpuBottleneck = false;
    } else {
      maxL3RoutingGbps = HARDWARE_LIMITS.cpuSwRoutingMaxGbps;
      liveThroughputGbps = round2(Math.min(maxL3RoutingGbps, demandedGbps));
      forwardingRateMpps = round2(liveThroughputGbps * 0.085);
      cpuBottleneck = demandedGbps > HARDWARE_LIMITS.cpuSwRoutingMaxGbps;
      cpuLoadPct = Math.round(
        clamp(cpuBottleneck ? 92 + (trafficLoadPct / 100) * 8 : 32 + trafficLoadPct * 0.6, 20, 100)
      );
    }
  }

  // Faults & Alerts
  const psuFailover = powered && psuCountPresent === 1;
  const fanDegraded = powered && fansActiveCount < 4;
  const fault = powered && (psuFailover || fanDegraded || thermalWarning || thermalFault);

  const alerts = [];
  if (!powered) {
    alerts.push("VÝPADEK NAPÁJENÍ: oba zdroje 12POW150 jsou vyjmuty (0 W).");
  } else {
    if (psuFailover) {
      const surviving = psu1Present ? "PSU 1" : "PSU 2";
      const missing = psu1Present ? "PSU 2" : "PSU 1";
      alerts.push(
        `FAILOVER 1+1: ${missing} vyjmut — ${surviving} převzal 100 % zátěže (${totalPowerW} W).`
      );
    }
    if (fansActiveCount === 0) {
      alerts.push("KRITICKÉ CHLAZENÍ: všechny 4 ventilátory MT-HotSwapFan vyjmuty!");
    } else if (fansActiveCount < 4) {
      alerts.push(
        `N+1 CHLAZENÍ: aktivní ${fansActiveCount}/4 ventilátory — zbývající kompenzují na ${avgActiveFanRpm} RPM.`
      );
    }
    if (thermalFault) {
      alerts.push(`TEPELNÝ ALARM: ASIC 98DX8525 dosáhl ${asicTempC} °C!`);
    } else if (thermalWarning) {
      alerts.push(`TEPELNÉ VAROVÁNÍ: zvýšená teplota ASIC (${asicTempC} °C).`);
    }
    if (cpuBottleneck) {
      alerts.push(
        "L3HW VYPNUTO: routing padá na CPU QCA9531 (úzké hrdlo ~0,45 Gbps oproti 600 Gbps na ASIC)."
      );
    }
  }

  // Canonical 6 GLB LED Materials State Map
  const leds = {
    MT_LED_PWR1: {
      on: psu1Present,
      hex: psu1Present ? 0x19f240 : 0x0b2612,
      intensity: psu1Present ? 5.5 : 0.05,
      mode: psu1Present ? "steady_on" : "off",
    },
    MT_LED_PWR2: {
      on: psu2Present,
      hex: psu2Present ? 0x19f240 : 0x0b2612,
      intensity: psu2Present ? 5.5 : 0.05,
      mode: psu2Present ? "steady_on" : "off",
    },
    MT_LED_FAULT: {
      on: fault,
      hex: !powered ? 0x261208 : thermalFault ? 0xef4444 : fault ? 0xfa590d : 0x4a1d08,
      intensity: !powered ? 0.02 : thermalFault ? 7.5 : fault ? 5.8 : 0.28,
      mode: !powered ? "off" : fault ? "alert_pulse" : "standby_dim",
    },
    MT_LED_USR: {
      on: powered,
      hex: !powered ? 0x0a1c2e : l3hwOffload ? 0x26a6ff : 0xf59e0b,
      intensity: !powered ? 0.04 : 4.2,
      mode: !powered ? "off" : l3hwOffload ? "slow_heartbeat" : "amber_pulse",
    },
    MT_LED_QSFP_Act: {
      on: qsfp1Active || qsfp2Active,
      hex: qsfp1Active || qsfp2Active ? 0x1ef252 : 0x082410,
      intensity: qsfp1Active || qsfp2Active ? 6.5 : 0.05,
      mode: qsfp1Active || qsfp2Active ? "high_speed_link_blink" : "off",
      rateHz: qsfp1Active || qsfp2Active ? round1(4 + (trafficLoadPct / 100) * 14) : 0,
    },
    MT_LED_SFP_Act: {
      on: sfp28Active,
      hex: sfp28Active ? 0x26eb59 : 0x082410,
      intensity: sfp28Active ? 6.0 : 0.05,
      mode: sfp28Active ? "traffic_burst_blink" : "off",
      rateHz: sfp28Active ? round1(3 + (trafficLoadPct / 100) * 12) : 0,
    },
  };

  return {
    powered,
    fault,
    alerts,
    power: {
      totalPowerW,
      basePowerW: powered ? HARDWARE_LIMITS.basePowerW : 0,
      opticsPowerW,
      redundancyState,
      psuCountPresent,
      psuFailover,
      psu1: {
        present: psu1Present,
        loadW: psu1LoadW,
        loadPct: psu1LoadPct,
        currentA: psu1CurrentA,
        ratedW: HARDWARE_LIMITS.psuRatedW,
      },
      psu2: {
        present: psu2Present,
        loadW: psu2LoadW,
        loadPct: psu2LoadPct,
        currentA: psu2CurrentA,
        ratedW: HARDWARE_LIMITS.psuRatedW,
      },
    },
    cooling: {
      fansActiveCount,
      fansPresent: [...fansPresent],
      fanRpms,
      avgActiveFanRpm,
      nPlusOneCompensating: powered && fansActiveCount > 0 && fansActiveCount < 4,
      ambientTempC,
      asicTempC,
      pcbTempC,
      qsfpCageTempC,
      cpuTempC,
      thermalWarning,
      thermalFault,
    },
    switching: {
      l3hwOffload,
      l2SwitchingCapacityTbps: powered ? HARDWARE_LIMITS.switchingCapacityTbps : 0,
      nonBlockingThroughputGbps: powered ? HARDWARE_LIMITS.nonBlockingThroughputGbps : 0,
      maxL3RoutingGbps,
      activePortCapacityGbps: round1(activePortCapacityGbps),
      liveThroughputGbps,
      forwardingRateMpps,
      cpuLoadPct,
      cpuBottleneck,
      mgmtPortLimitMbps: HARDWARE_LIMITS.mgmtPortMaxMbps,
      asicInterconnectGbps: HARDWARE_LIMITS.asicInterconnectGbps,
      qsfp1Valid: q1Check.valid,
      qsfp2Valid: q2Check.valid,
      sfp28Valid: sfpCheck.valid,
    },
    leds,
  };
}
