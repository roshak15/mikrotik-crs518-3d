# MikroTik CRS518-16XS-2XQ-RM — Interaktivní 3D model

Interaktivní webová 3D aplikace (Three.js `0.170.0`, bez build kroku) pro detailní průzkum 1U podnikového switche **MikroTik CRS518-16XS-2XQ-RM** (*Cloud Router Switch*: `2× 100G QSFP28`, `16× 25G SFP28`, přepínací ASIC **Marvell Prestera Aldrin2 98DX8525** `1,2 Tbps`, řídicí CPU **Qualcomm QCA9531** `650 MHz MIPSBE`, `2× Hot-Swap 150 W PSU 12POW150`, `4× Hot-Swap Fan MT-HotSwapFan`).

## Hlavní funkce

- **Plynulý 3D Exploded View (`0–100 %`)**: deterministický `AnimationMixer` přes 13 kanonických uzlů a 12 poduzlů (kryt, čelní V/Λ panel, K-54 rackové úchyty, 100G/25G optika, QSFP28 & 16× SFP28 klece, ASIC `98DX8525`, CPU `QCA9531`, PCB, backplane desky, 4× ventilátor, 2× PSU, spodní vana).
- **Živý Hot-Swap & L3HW Lab**:
  - Vytažení `PSU 1` / `PSU 2` s reálnou 3D animací vysunutí vzadu (`-90 mm`), 1+1 failoverem `50/50 → 100 %` a simulací výpadku.
  - Vytažení jednotlivých ventilátorů `FAN 1–4` (`-55 mm`) s automatickou N+1 kompenzací otáček (`3 200 – 11 500 RPM`) a zastavením příslušné větve 3D proudění vzduchu (`Airflow`).
  - Přepínání **L3 Hardware Offloading** (`600 Gbps / 600 Mpps` na ASIC `98DX8525` vs. `~0,45 Gbps` SW routing bottleneck na CPU `QCA9531`) + validace oficiálních pravidel portů (QSFP28 bez `2×40G`, SFP28 bez `5G`).
- **Interaktivní vektorové SVG blokové schéma & RouterOS v7 CLI**: klikatelné blokové schéma, přehled konfigurací pro L3HW, VLAN 802.1Q, MLAG a QSFP28 breakout.
- **Kvalita vykreslování & výkon (v1.2.0)**:
  - `KTX2Loader` (UASTC) + `MeshoptDecoder`, vynucená maximální hardwarová anizotropie a trilineární mipmap filtrace.
  - Přepínač kvality `Crisp 2x / Balanced / Low` s nativním HiDPI `2× DPR`.
  - Nedestruktivní výběr dílů (jemný emisivní akcent `≤ 0,22` + světelný kroužek pod vybranou komponentou).
  - Optické vycentrování 3D modelu při otevřeném pravém panelu na desktopu (`camera.setViewOffset`, automatický `clearViewOffset` na mobilu nebo po zavření).
  - Procedurální WebAudio syntéza 40mm serverových ventilátorů (výchozí **ztlumeno** `🔇`).
  - Galerie Blender Cycles renderů ve formátu `.webp` a 360° turntable videa `.mp4`.

## Architektura projektu

```text
mikrotik-crs518-3d/
├── index.html                   # Struktura aplikace, importmap Three.js 0.170.0, modály
├── styles.css                   # Responzivní tmavé glassmorphism UI (desktop + mobil bottom-sheet)
├── app.js                       # Hlavní orchestrátor 3D scény, telemetrie a UI
├── hardware_data.js             # 13 kanonických dílů, kamerové presety, RouterOS v7 CLI
├── src/
│   ├── switch-sim.js            # Čistý ES6 fyzikální & telemetrický engine (bez DOM/Three.js)
│   ├── scene.js                 # WebGLRenderer, RoomEnvironment PMREM, DPR presety, setViewOffset
│   ├── model.js                 # GLTF/KTX2/Meshopt loader, AnimationMixer, Hot-Swap 3D, 6 LED
│   ├── canvas-labels.js         # Dynamická CanvasTexture (flipY=false) na Status_Telemetry_Plate
│   ├── airflow.js               # 3D proudění vzduchu Front-to-Back (V/Λ sání → 4× MT-HotSwapFan)
│   └── audio-fx.js              # Procedurální WebAudio syntéza (výchozí muted=true)
├── docs/spec.json               # Jediný zdroj pravdy pro rozměry, uzly, LED a limity
├── tests/test_switch_sim.mjs    # Jednotkové testy (node --test)
└── assets/                      # Komprimovaný GLB (UASTC KTX2 + Meshopt), WebP rendery, MP4
```

## Lokální ověření & testy

```bash
# Kontrola syntaxe všech ES6 modulů
node --check app.js && node --check hardware_data.js && for f in src/*.js; do node --check "$f"; done

# Spuštění jednotkových testů simulátoru a parity s docs/spec.json
node --test tests/test_switch_sim.mjs

# Lokální HTTP server
python3 -m http.server 8080
```

## Oficiální podklady

- [MikroTik CRS518-16XS-2XQ-RM — produktová stránka](https://mikrotik.com/product/crs518_16xs_2xq)
- [MikroTik CRS518-16XS-2XQ-RM — hardwarový manuál](https://manual.mikrotik.com/hardware/crs518-16xs-2xq-rm/)
