// Procedural WebAudio API Acoustic Synth for 4× 40mm MT-HotSwapFan Modules + Hot-Swap Latch FX
// STRICT DEFAULT: muted = true (zero sound until user explicitly clicks sound toggle).

export function createAudioFxController() {
  let muted = true;
  let ctx = null;
  let masterGain = null;
  let bladeOsc1 = null;
  let bladeOsc2 = null;
  let toneGain = null;
  let noiseFilter = null;
  let noiseGain = null;

  function ensureGraph() {
    if (ctx || typeof window === "undefined") return Boolean(ctx);
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) return false;

    ctx = new AudioCtx();
    masterGain = ctx.createGain();
    masterGain.gain.value = 0.0;
    masterGain.connect(ctx.destination);

    toneGain = ctx.createGain();
    toneGain.gain.value = 0.025;
    toneGain.connect(masterGain);

    bladeOsc1 = ctx.createOscillator();
    bladeOsc1.type = "sawtooth";
    bladeOsc1.frequency.value = 380;

    bladeOsc2 = ctx.createOscillator();
    bladeOsc2.type = "triangle";
    bladeOsc2.frequency.value = 362;

    const toneFilter = ctx.createBiquadFilter();
    toneFilter.type = "lowpass";
    toneFilter.frequency.value = 1450;

    bladeOsc1.connect(toneFilter);
    bladeOsc2.connect(toneFilter);
    toneFilter.connect(toneGain);
    bladeOsc1.start();
    bladeOsc2.start();

    // Filtered airflow noise
    const bufSize = ctx.sampleRate * 2;
    const buffer = ctx.createBuffer(1, bufSize, ctx.sampleRate);
    const ch = buffer.getChannelData(0);
    for (let i = 0; i < bufSize; i++) {
      ch[i] = Math.random() * 2 - 1;
    }

    const noiseSrc = ctx.createBufferSource();
    noiseSrc.buffer = buffer;
    noiseSrc.loop = true;

    noiseFilter = ctx.createBiquadFilter();
    noiseFilter.type = "bandpass";
    noiseFilter.frequency.value = 820;
    noiseFilter.Q.value = 0.9;

    noiseGain = ctx.createGain();
    noiseGain.gain.value = 0.05;

    noiseSrc.connect(noiseFilter);
    noiseFilter.connect(noiseGain);
    noiseGain.connect(masterGain);
    noiseSrc.start();

    return true;
  }

  function playHotSwapClick(inserted = true) {
    if (muted || !ctx) return;
    const now = ctx.currentTime;
    const osc = ctx.createOscillator();
    const g = ctx.createGain();
    osc.type = "square";
    osc.frequency.setValueAtTime(inserted ? 260 : 185, now);
    osc.frequency.exponentialRampToValueAtTime(inserted ? 95 : 52, now + 0.045);
    g.gain.setValueAtTime(0.14, now);
    g.gain.exponentialRampToValueAtTime(0.0001, now + 0.05);
    osc.connect(g);
    g.connect(ctx.destination);
    osc.start(now);
    osc.stop(now + 0.055);
  }

  function setMuted(nextMuted) {
    muted = Boolean(nextMuted);
    if (!muted) {
      if (ensureGraph() && ctx.state === "suspended") {
        ctx.resume().catch(() => {});
      }
    }
    if (ctx && masterGain) {
      masterGain.gain.setTargetAtTime(muted ? 0.0 : 0.2, ctx.currentTime, 0.06);
    }
    return muted;
  }

  function toggleMute() {
    return setMuted(!muted);
  }

  function update({ fanRpm = 0, activeFans = 0, fault = false } = {}) {
    if (muted || !ctx || !masterGain) return;
    const now = ctx.currentTime;

    if (fanRpm <= 100 || activeFans <= 0) {
      masterGain.gain.setTargetAtTime(0.0, now, 0.08);
      return;
    }

    const rpmNorm = Math.max(0, Math.min(1, (fanRpm - 2500) / 9000));
    // 40mm 7-blade pass frequency scaled gently into realistic acoustic band
    const bpfHz = Math.max(210, Math.min(1380, (fanRpm / 60) * 7 * 0.56));
    bladeOsc1.frequency.setTargetAtTime(bpfHz, now, 0.09);
    bladeOsc2.frequency.setTargetAtTime(bpfHz * 0.945, now, 0.09);

    const faultBoost = fault ? 1.25 : 1.0;
    toneGain.gain.setTargetAtTime((0.012 + Math.pow(rpmNorm, 1.55) * 0.052) * faultBoost, now, 0.09);
    noiseGain.gain.setTargetAtTime((0.02 + Math.pow(rpmNorm, 1.3) * 0.075) * faultBoost, now, 0.09);
    noiseFilter.frequency.setTargetAtTime(640 + rpmNorm * 1450, now, 0.09);
    masterGain.gain.setTargetAtTime(0.2, now, 0.08);
  }

  return {
    isMuted: () => muted,
    setMuted,
    toggleMute,
    playHotSwapClick,
    update,
  };
}
