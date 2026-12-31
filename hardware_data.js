// MikroTik CRS518-16XS-2XQ-RM — Hardware Metadata, Camera Presets & RouterOS v7 CLI Reference
// Canonical 13 GLB node IDs match docs/spec.json 1:1.

export const SWITCH_SPECS = Object.freeze({
  manufacturer: "MikroTik",
  model: "CRS518-16XS-2XQ-RM",
  series: "Cloud Router Switch (CRS5xx)",
  formFactor: "1U 19\" Rackmount Enterprise Switch",
  dimensionsMm: { width: 443.0, depth: 265.0, height: 44.5, withEarsWidth: 482.6 },
  asic: {
    name: "Marvell Prestera Aldrin2 98DX8525",
    switchingCapacityTbps: 1.2,
    nonBlockingThroughputGbps: 600,
    forwardingRateMpps: 600,
    l3hwOffload: true,
  },
  cpu: {
    name: "Qualcomm Atheros QCA9531",
    arch: "MIPSBE (1 jádro, 650 MHz)",
    ramMb: 128,
    flashMb: 32,
    asicLinkGbps: 1,
    swRoutingMaxGbps: 0.45,
  },
  ports: {
    qsfp28: "2× 100G QSFP28",
    sfp28: "16× 25G SFP28",
    console: "1× RJ45 RS-232 (115200 8N1)",
    mgmt: "1× 10/100 Mbps Ethernet (MGMT/BOOT)",
    usb: "1× USB 2.0 Type-A (max 1 A, Power Reset)",
  },
  power: {
    psuModel: "12POW150",
    count: 2,
    hotSwap: true,
    redundant: "1+1",
    acInput: "100–240 V AC, 47–63 Hz (IEC C14)",
    dcOutput: "12 V DC / 12.5 A (150 W každý)",
    typicalIdleW: 45,
    maxLoadW: 77,
    peakCeilingW: 95,
  },
  cooling: {
    fanModel: "MT-HotSwapFan",
    count: 4,
    sizeMm: "40 × 40 × 28 mm",
    hotSwap: true,
    airflow: "Front-to-Back (přední V/Λ sání → 4× zadní výfuk)",
    operatingTempC: "-40 °C až +70 °C",
  },
  os: "RouterOS v7 (License level 6)",
  officialUrls: {
    product: "https://mikrotik.com/product/crs518_16xs_2xq",
    manual: "https://manual.mikrotik.com/hardware/crs518-16xs-2xq-rm/",
  },
});

export const PARTS_DATA = Object.freeze([
  {
    index: 1,
    id: "Chassis_Top_Cover",
    name: "Horní kryt šasi (CRS Lid)",
    shortName: "Horní kryt",
    category: "Šasi & mechanika",
    description:
      "Matně bílý / světle stříbrný (#E6E8EC) práškově lakovaný ocelový kryt 1U šasi s prolisem CLOUD ROUTER SWITCH, bočními přesažnými lemy a zapuštěnými šrouby M3. Uzavírá vzduchový tunel pro nucené proudění Front-to-Back.",
    specs: [
      "Materiál: ocelový plech s matným lakem #E6E8EC",
      "Rozměr šasi: 443 × 265 × 44,5 mm (1U)",
      "Funkce: aerodynamický kanál nad chladiči ASIC a QSFP28",
      "Montáž: zapuštěné šrouby M3 po obvodu horní hrany",
    ],
  },
  {
    index: 2,
    id: "Front_IO_Faceplate",
    name: "Čelní I/O panel & V/Λ ventilace",
    shortName: "Čelní panel",
    category: "Šasi & rozhraní",
    description:
      "Přesně děrovaný čelní panel (#E4E6EA) s charakteristickou horní lištou trojúhelníkových průduchů V/Λ pro přívod studeného vzduchu, přesnými výřezy pro 2× QSFP28, 16× SFP28, RJ45 Console/MGMT, USB a integrovanou telemetrickou lištou LED.",
    specs: [
      "Sání: celošířková perforace V/Λ v horní hraně panelu",
      "Výřezy: 2× QSFP28, 16× SFP28, 2× RJ45, USB-A, Reset",
      "Indikace: PWR1, PWR2, FAULT, USR + stavová lišta",
      "Potisk: průmyslový sítotisk MikroTik CRS518-16XS-2XQ",
    ],
    children: ["Status_Telemetry_Plate"],
  },
  {
    index: 3,
    id: "Rack_Ears_K54",
    name: "Rackové úchyty K-54 (19\")",
    shortName: "Úchyty K-54",
    category: "Mechanika 19\"",
    description:
      "Pár masivních pozinkovaných ocelových úchytů MikroTik K-54 podle normy EIA-310, které rozšiřují šířku switche ze 443,0 mm na standardních 482,6 mm (19 palců) pro pevnou instalaci do datacentrového rozvaděče.",
    specs: [
      "Sada: MikroTik K-54 (levý + pravý úchyt)",
      "Celková šířka s úchyty: 482,6 mm (přesah 19,8 mm na stranu)",
      "Standard: 1U EIA-310 19\" rack, oválné montážní otvory",
      "Uchycení k šasi: 4× šroub M3 na každou stranu",
    ],
    children: ["Rack_Ear_Left", "Rack_Ear_Right"],
  },
  {
    index: 4,
    id: "Pluggable_Optics_Kit",
    name: "Optické transceivery (100G + 25G)",
    shortName: "Optika 100G/25G",
    category: "Optika & transceivery",
    description:
      "Ukázková sada osazených hot-plug modulů: 1× MikroTik XQ+85MP01D 100G QSFP28 SR4 (tyrkysové poutko) v portu qsfp28-1-1 a 2× 25G SFP28 moduly (XS+85LC01D / XS+DA0001) s barevně rozlišenými pojistkami v portech sfp28-1 a sfp28-4.",
    specs: [
      "QSFP28: XQ+85MP01D (100GBASE-SR4, MPO-12, 850 nm)",
      "SFP28: XS+85LC01D (25GBASE-SR, LC duplex) / DAC",
      "Podporovaný QSFP28 breakout: 1×100G, 2×50G, 4×25G, 4×10G",
      "Interaktivní: vysouvatelné v Hot-Swap Labu (přední +45 mm)",
    ],
    hotSwapChildren: [
      { nodeId: "Optic_QSFP28_1", label: "QSFP28-1 (100G)", slotKey: "qsfp1" },
      { nodeId: "Optic_SFP28_1", label: "SFP28-1 (25G)", slotKey: "sfp1" },
      { nodeId: "Optic_SFP28_2", label: "SFP28-4 (25G)", slotKey: "sfp2" },
    ],
  },
  {
    index: 5,
    id: "QSFP28_Cages_Heatsinks",
    name: "2× 100G QSFP28 klece & chladiče",
    shortName: "QSFP28 klece",
    category: "Vysokorychlostní porty",
    description:
      "Dvojice stíněných nerezových klecí QSFP28 s EMI pružinovými kontakty, 38pinovými pozlacenými konektory a charakteristickými vysokými žebrovanými hliníkovými chladiči (riding heatsinks) přitlačenými shora pro odvod tepla z 100G optiky.",
    specs: [
      "Porty: qsfp28-1-1 a qsfp28-2-1 (až 2× 100 Gbps full-duplex)",
      "Podporované režimy: 1×100G, 2×50G, 1×50G, 1×40G, 4×25G, 4×10G, 4×1G",
      "Nepodporováno hardwarem: režim 2×40G breakout",
      "Chlazení: horní riding heatsink + pružinová spona na kleci",
    ],
  },
  {
    index: 6,
    id: "SFP28_Stacked_Cages_16x",
    name: "16× 25G SFP28 patrové klece (2×1)",
    shortName: "16× SFP28 klece",
    category: "Vysokorychlostní porty",
    description:
      "Dva sdružené nerezové bloky 2×4 (celkem 16 patrových portů SFP28: liché nahoře, sudé dole) s obvodovým EMI těsněním, 20pinovými konektory a světlovody stavových LED pro rychlé 25G uplink/downlink spoje.",
    specs: [
      "Konfigurace: 2 bloky × 8 portů (sfp28-1 až sfp28-16)",
      "Podporované rychlosti: 25G, 10G, 2.5G, 1G",
      "Nepodporováno hardwarem: 5GBASE-R (5G)",
      "Agregátní šířka pásma SFP28: 400 Gbps full-duplex (800 Gbps)",
    ],
  },
  {
    index: 7,
    id: "ASIC_Marvell_98DX8525",
    name: "Switch ASIC Marvell 98DX8525",
    shortName: "ASIC 98DX8525",
    category: "Přepínací křemík",
    description:
      "Srdce switche — podnikový přepínací čip Marvell Prestera Aldrin2 98DX8525 s plnou neblokující přepínací kapacitou 1,2 Tbps (600 Gbps / 600 Mpps) a hardwarovou akcelerací L3 routingu (L3HW Offloading), ACL, VLAN a MLAG.",
    specs: [
      "Čip: Marvell Prestera Aldrin2 98DX8525 (BGA)",
      "Přepínací kapacita: 1,2 Tbps (600 Gbps non-blocking)",
      "Přeposílací výkon: 600 Mpps line-rate",
      "Akcelerace: L2/L3 Hardware Offloading (L3HW), MLAG, LACP, ACL",
    ],
  },
  {
    index: 8,
    id: "Mgmt_CPU_QCA9531_IO",
    name: "Management CPU QCA9531 & I/O blok",
    shortName: "CPU QCA9531",
    category: "Řídicí subsystém",
    description:
      "Řídicí procesor Qualcomm Atheros QCA9531 (650 MHz MIPSBE) se 128 MB RAM a 32 MB SPI Flash, propojený 1 Gbps interní linkou s přepínacím ASICem. Obsluhuje RouterOS v7 control-plane, 10/100 MGMT/BOOT port, sériovou konzoli RS-232 a USB 2.0.",
    specs: [
      "CPU: Qualcomm Atheros QCA9531 (1× 650 MHz, MIPSBE)",
      "Paměť: 128 MB DDR2 RAM • 32 MB Flash (RouterOS v7 L6)",
      "Propojení k ASIC: 1 Gbps interní management linka",
      "I/O: 10/100 MGMT/BOOT RJ45, RS-232 Console, USB 2.0 (1 A)",
    ],
  },
  {
    index: 9,
    id: "PCB_Main_Switchboard",
    name: "Hlavní vícevrstvá deska PCB",
    shortName: "Deska PCB",
    category: "Elektronika & PCB",
    description:
      "Tmavě smaragdová vícevrstvá FR-4 základní deska (#0E4A3E) s impedančně přizpůsobenými diferenciálními 25G SerDes sběrnicemi mezi ASICem 98DX8525 a optickými klecemi, vícefázovým VRM napájením a přesným hodinovým stromem.",
    specs: [
      "Substrát: high-speed vícevrstvá FR-4 s povrchovou úpravou ENIG",
      "Sběrnice: délkově vyrovnané 25G NRZ SerDes diferenciální páry",
      "Napájení: vícefázové DC-DC VRM měniče z 12 V hlavní sběrnice",
      "Rozměr desky: 329 × 192 mm upevněná na distančních sloupcích",
    ],
  },
  {
    index: 10,
    id: "Internal_Fan_PSU_Backplanes",
    name: "Backplane rozvod ventilátorů & PSU",
    shortName: "Backplane desky",
    category: "Elektronika & distribuce",
    description:
      "Zadní 4kanálová distribuční deska pro slepé připojení (blind-mate) hot-swap ventilátorů připojená plochým FFC/IDC kabelem a redundantní 12 V power backplane slučující výstupy obou 150 W zdrojů do silnoproudé sběrnice.",
    specs: [
      "Fan backplane: 4× blind-mate 4pin PWM + tachometr kanály",
      "PSU backplane: 2× 12 V 12,5 A redundantní OR-ing distribuce",
      "Kabeláž: silnoproudý 12 V svazek + FFC řídicí sběrnice",
      "Funkce: bezvýpadková výměna zdrojů i ventilátorů za běhu",
    ],
  },
  {
    index: 11,
    id: "HotSwap_Fans_4x",
    name: "4× Hot-Swap ventilátory (MT-HotSwapFan)",
    shortName: "4× Hot-Swap Fan",
    category: "Chlazení & airflow",
    description:
      "Čtveřice beznástrojově vyměnitelných modulů MT-HotSwapFan (40 × 40 × 28 mm) s vysokým statickým tlakem, ochrannými mřížkami a uvolňovacími západkami. Při vyjmutí jednoho modulu zbývající ventilátory automaticky zvýší otáčky (N+1).",
    specs: [
      "Model: 4× MikroTik MT-HotSwapFan (40 × 40 × 28 mm)",
      "Řízení: 4pin PWM s tachometrem (3 200 – 11 500 RPM)",
      "Redundance: N+1 automatická kompenzace otáček při výpadku",
      "Interaktivní: vysouvatelné po 1 kusu v Hot-Swap Labu (+55 mm)",
    ],
    hotSwapChildren: [
      { nodeId: "Fan_Module_1", label: "FAN 1 (šachta 1)", fanIndex: 0 },
      { nodeId: "Fan_Module_2", label: "FAN 2 (šachta 2)", fanIndex: 1 },
      { nodeId: "Fan_Module_3", label: "FAN 3 (šachta 3)", fanIndex: 2 },
      { nodeId: "Fan_Module_4", label: "FAN 4 (šachta 4)", fanIndex: 3 },
    ],
  },
  {
    index: 12,
    id: "HotSwap_PSUs_2x",
    name: "2× Hot-Swap 150 W zdroje (12POW150)",
    shortName: "2× PSU 12POW150",
    category: "Redundantní napájení",
    description:
      "Dva nezávislé redundantní (1+1) AC napájecí moduly MikroTik 12POW150 (100–240 V AC → 12 V / 12,5 A, 150 W každý) s konektory IEC C14, zelenými uvolňovacími západkami, drátovými madly a vlastní stavovou LED.",
    specs: [
      "Model: 2× MikroTik 12POW150 (Hot-Swap 1+1 redundantní)",
      "Vstup: 100–240 V AC, 47–63 Hz (IEC 60320 C14)",
      "Výstup: 12 V DC / 12,5 A (150 W na modul; odběr switche 45–77 W)",
      "Interaktivní: vysouvatelné za běhu v Hot-Swap Labu (+90 mm)",
    ],
    hotSwapChildren: [
      { nodeId: "PSU_Module_1", label: "PSU 1 (12POW150)", psuIndex: 1 },
      { nodeId: "PSU_Module_2", label: "PSU 2 (12POW150)", psuIndex: 2 },
    ],
  },
  {
    index: 13,
    id: "Chassis_Base_Tray",
    name: "Spodní ocelová vana šasi & zadní čelo",
    shortName: "Spodní šasi",
    category: "Šasi & mechanika",
    description:
      "Tuhá saténově šedá ocelová spodní vana (#7A7F88) tvořící nosný rám switche. Obsahuje lisované vodící kolejnice pro šachty PSU a ventilátorů, distanční sloupky PCB, boční průduchy a zadní zemnicí bod GND.",
    specs: [
      "Materiál: ocelový plech se saténovou úpravou #7A7F88",
      "Zadní přepážka: 2× šachta PSU + 4× šachta FAN + GND svorka",
      "Rozměr základny: 443,0 × 265,0 mm (výška profilu 42,5 mm)",
      "Mechanická tuhost: nosná základna pro 19\" uchycení K-54",
    ],
  },
]);

// Tuned to the 0.443 × 0.265 × 0.0445 m (1U) glTF Y-up switch envelope
// (+Z = front panel, -Z = rear hot-swap PSU/FAN bays, +Y = up)
export const CAMERA_PRESETS = Object.freeze({
  iso: {
    label: "Izometrie",
    position: [0.54, 0.37, 0.64],
    target: [0.0, 0.052, 0.0],
  },
  front: {
    label: "Přední I/O",
    position: [-0.02, 0.065, 0.56],
    target: [-0.02, 0.025, 0.10],
  },
  pcb: {
    label: "Deska PCB",
    position: [-0.05, 0.42, 0.22],
    target: [-0.04, 0.045, -0.01],
  },
  rear: {
    label: "Zadní Hot-Swap",
    position: [-0.25, 0.19, -0.56],
    target: [0.01, 0.028, -0.08],
  },
  top: {
    label: "Shora",
    position: [0.0, 0.56, 0.045],
    target: [0.0, 0.028, 0.0],
  },
});

export const ROUTEROS_CLI_PRESETS = Object.freeze({
  l3hw: {
    title: "L3 Hardware Offloading (98DX8525)",
    summary: "Přesměruje L3 routing, NAT a firewall FastTrack přímo do ASICu 98DX8525 (až 600 Gbps line-rate místo 0,45 Gbps na CPU QCA9531).",
    code: `/interface/ethernet/switch/set 0 l3-hw-offloading=yes
/interface/ethernet/switch/port/set [find] l3-hw-offloading=yes
/ip/route/print where hw-offloaded
/interface/ethernet/switch/l3hw-settings/monitor`,
  },
  vlan: {
    title: "VLAN 802.1Q Bridge Hardware Offload",
    summary: "Hardwarové filtrování VLAN na jednom bridge bez zatížení 650 MHz MIPSBE procesoru.",
    code: `/interface/bridge/add name=bridge1 vlan-filtering=yes
/interface/bridge/port/add bridge=bridge1 interface=qsfp28-1-1 hw=yes
/interface/bridge/port/add bridge=bridge1 interface=sfp28-1 pvid=100 hw=yes
/interface/bridge/vlan/add bridge=bridge1 tagged=qsfp28-1-1 untagged=sfp28-1 vlan-ids=100`,
  },
  mlag: {
    title: "MLAG Redundance (2× 100G Peer-Link)",
    summary: "Aktivní-aktivní redundantní přepínání přes dvojici CRS518 s hardwarovým LACP bondingem na 25G serverové porty.",
    code: `/interface/bonding/add name=peer-link mode=802.3ad slaves=qsfp28-1-1,qsfp28-2-1
/interface/bridge/port/add bridge=bridge1 interface=peer-link pvid=4094 hw=yes
/interface/bridge/mlag/set bridge=bridge1 peer-port=peer-link
/interface/bonding/add name=srv-bond1 mode=802.3ad mlag-id=10 slaves=sfp28-1`,
  },
  breakout: {
    title: "QSFP28 4×25G Breakout & SFP28 rychlosti",
    summary: "Rozdělení 100G portu na 4× 25G (pozor: 2×40G a 5G SFP28 nejsou ASICem 98DX8525 podporovány).",
    code: `# QSFP28 breakout: 1x100G | 2x50G | 1x50G | 1x40G | 4x25G | 4x10G | 4x1G
/interface/ethernet/set qsfp28-1-1,qsfp28-1-2,qsfp28-1-3,qsfp28-1-4 \\
  auto-negotiation=no speed=25G-baseCR
# SFP28 podporuje 25G / 10G / 2.5G / 1G (nikoliv 5G)
/interface/ethernet/set sfp28-1 auto-negotiation=yes fec-mode=fec91`,
  },
});
