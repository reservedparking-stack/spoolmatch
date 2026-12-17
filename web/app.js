/* SpoolMatch — Client-Side Engine (Zero external dependencies / Zero CDNs)
 * - Exact CIEDE2000 perceptual color matching & optimal slot assignment
 * - Native Snapmaker U1 (4 fixed SnapSwap T1-T4, 2L + 2R) + AMS / MMU3 / ACE Pro / CFS
 * - 20 official Snapmaker color swatches + custom hex picker
 * - Smart 1-Swap Tip & Swap-Minimizing Print Queue optimizer
 * - Local browser Spool Photo Scanner (U1 2L+2R & Horizontal Row + draggable pins)
 * - Local browser .3mf ZIP + filament_colour parser (zero uploads)
 */

(function () {
  "use strict";

  /* ── 20 Core Spool Color Swatches (Snapmaker U1 official hex codes) ───── */
  const COLOR_SWATCHES = [
    { name: "Black", hex: "#080A0D" },
    { name: "Pearl White", hex: "#E2DEDB" },
    { name: "Cool White", hex: "#D9DFE5" },
    { name: "Grey", hex: "#8C9099" },
    { name: "Charcoal Gray", hex: "#485259" },
    { name: "Red", hex: "#E72F1D" },
    { name: "Burgundy Red", hex: "#911821" },
    { name: "Orange", hex: "#F97429" },
    { name: "Yellow", hex: "#F4C032" },
    { name: "Bright Yellow", hex: "#F8F81C" },
    { name: "Green", hex: "#2D9E59" },
    { name: "Olive Green", hex: "#AFC33C" },
    { name: "Mint Green", hex: "#AFD6C1" },
    { name: "Sky Blue", hex: "#5EBDDB" },
    { name: "Azure Blue", hex: "#0066D9" },
    { name: "Blue", hex: "#003776" },
    { name: "Purple", hex: "#6C5BB1" },
    { name: "Magenta", hex: "#F24574" },
    { name: "Pink", hex: "#FFC0CB" },
    { name: "Brown", hex: "#6F4C2F" }
  ];

  /* ── Printer Profiles ──────────────────────────────────────────────────── */
  const PRINTER_PROFILES = {
    "snapmaker-u1": {
      id: "snapmaker-u1",
      name: "Snapmaker U1",
      spec: "4 Fixed SnapSwap Toolheads · 2L + 2R · 5s Swap · Zero Purge",
      layout: "u1-2l2r",
      fixedSlots: true,
      minSlots: 4,
      maxSlots: 4,
      defaultScannerMode: "u1-sides",
      copyLabel: "Copy Snapmaker Orca T1–T4 Map",
      slicerName: "Snapmaker Orca",
      slotLabel: (i) => `T${i + 1}`,
      slotPosition: (i) => ["Left 1", "Left 2", "Right 1", "Right 2"][i] || `T${i + 1}`
    },
    "bambu-ams": {
      id: "bambu-ams",
      name: "Bambu Lab AMS",
      spec: "4–16 Color Slots · Chained AMS Ready",
      layout: "linear",
      fixedSlots: false,
      minSlots: 4,
      maxSlots: 16,
      defaultScannerMode: "horizontal-row",
      copyLabel: "Copy Bambu Studio AMS Map",
      slicerName: "Bambu Studio",
      slotLabel: (i) => `A${i + 1}`,
      slotPosition: (i) => `AMS ${Math.floor(i / 4) + 1} · Slot ${(i % 4) + 1}`
    },
    "prusa-mmu3": {
      id: "prusa-mmu3",
      name: "Prusa MMU3",
      spec: "5 Fixed Color Channels · S1–S5",
      layout: "linear",
      fixedSlots: true,
      minSlots: 5,
      maxSlots: 5,
      defaultScannerMode: "horizontal-row",
      copyLabel: "Copy PrusaSlicer MMU3 Map",
      slicerName: "PrusaSlicer",
      slotLabel: (i) => `S${i + 1}`,
      slotPosition: (i) => `MMU3 Channel ${i + 1}`
    },
    "anycubic-ace": {
      id: "anycubic-ace",
      name: "Anycubic ACE Pro",
      spec: "4–8 Color Bays",
      layout: "linear",
      fixedSlots: false,
      minSlots: 4,
      maxSlots: 8,
      defaultScannerMode: "horizontal-row",
      copyLabel: "Copy Anycubic Slicer ACE Map",
      slicerName: "Anycubic Slicer Next",
      slotLabel: (i) => `B${i + 1}`,
      slotPosition: (i) => `ACE Bay ${i + 1}`
    },
    "creality-cfs": {
      id: "creality-cfs",
      name: "Creality CFS",
      spec: "4–16 CFS Slots",
      layout: "linear",
      fixedSlots: false,
      minSlots: 4,
      maxSlots: 16,
      defaultScannerMode: "horizontal-row",
      copyLabel: "Copy Creality Print CFS Map",
      slicerName: "Creality Print",
      slotLabel: (i) => `C${i + 1}`,
      slotPosition: (i) => `CFS Slot ${i + 1}`
    }
  };

  /* ── Quick Color Rack Presets ──────────────────────────────────────────── */
  const QUICK_RACKS = {
    "u1-starter": [
      { name: "Black", hex: "#080A0D" },
      { name: "Pearl White", hex: "#E2DEDB" },
      { name: "Red", hex: "#E72F1D" },
      { name: "Yellow", hex: "#F4C032" }
    ],
    vibrant: [
      { name: "Sky Blue", hex: "#5EBDDB" },
      { name: "Magenta", hex: "#F24574" },
      { name: "Bright Yellow", hex: "#F8F81C" },
      { name: "Black", hex: "#080A0D" }
    ],
    earth: [
      { name: "Pearl White", hex: "#E2DEDB" },
      { name: "Green", hex: "#2D9E59" },
      { name: "Brown", hex: "#6F4C2F" },
      { name: "Orange", hex: "#F97429" }
    ]
  };

  /* ── CIELAB & Exact CIEDE2000 Math (Sharma, Wu & Dalal 2005) ──────────── */
  const REF_X = 0.95047;
  const REF_Y = 1.00000;
  const REF_Z = 1.08883;
  const EPS = 216.0 / 24389.0;
  const KAPPA = 24389.0 / 27.0;
  const DEG2RAD = Math.PI / 180.0;
  const RAD2DEG = 180.0 / Math.PI;
  const POW25_7 = Math.pow(25, 7);

  const labCache = new Map();

  function normalizeHex(raw) {
    if (!raw || typeof raw !== "string") return null;
    let c = raw.trim().replace(/^#/, "");
    if (c.length === 3) c = c[0] + c[0] + c[1] + c[1] + c[2] + c[2];
    if (c.length === 8) c = c.slice(0, 6);
    if (!/^[0-9a-fA-F]{6}$/.test(c)) return null;
    return "#" + c.toUpperCase();
  }

  function hexToRgb(hex) {
    const n = normalizeHex(hex) || "#000000";
    return [
      parseInt(n.slice(1, 3), 16),
      parseInt(n.slice(3, 5), 16),
      parseInt(n.slice(5, 7), 16)
    ];
  }

  function rgbToHex(r, g, b) {
    const clamp = (v) => Math.max(0, Math.min(255, Math.round(v)));
    return (
      "#" +
      clamp(r).toString(16).padStart(2, "0") +
      clamp(g).toString(16).padStart(2, "0") +
      clamp(b).toString(16).padStart(2, "0")
    ).toUpperCase();
  }

  function srgbToLin(c) {
    return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
  }

  function labF(t) {
    return t > EPS ? Math.cbrt(t) : (KAPPA * t + 16.0) / 116.0;
  }

  function rgbToLab(r, g, b) {
    const rl = srgbToLin(r / 255);
    const gl = srgbToLin(g / 255);
    const bl = srgbToLin(b / 255);
    const x = (0.4124564 * rl + 0.3575761 * gl + 0.1804375 * bl) / REF_X;
    const y = (0.2126729 * rl + 0.7151522 * gl + 0.0721750 * bl) / REF_Y;
    const z = (0.0193339 * rl + 0.1191920 * gl + 0.9503041 * bl) / REF_Z;
    const fx = labF(x);
    const fy = labF(y);
    const fz = labF(z);
    return [116.0 * fy - 16.0, 500.0 * (fx - fy), 200.0 * (fy - fz)];
  }

  function hexToLab(hex) {
    const norm = normalizeHex(hex) || "#000000";
    let cached = labCache.get(norm);
    if (!cached) {
      const [r, g, b] = hexToRgb(norm);
      cached = rgbToLab(r, g, b);
      labCache.set(norm, cached);
    }
    return cached;
  }

  function ciede2000(lab1, lab2) {
    const [L1, a1, b1] = lab1;
    const [L2, a2, b2] = lab2;

    const C1 = Math.hypot(a1, b1);
    const C2 = Math.hypot(a2, b2);
    const Cbar = 0.5 * (C1 + C2);
    const Cbar7 = Math.pow(Cbar, 7);
    const G = 0.5 * (1 - Math.sqrt(Cbar7 / (Cbar7 + POW25_7)));

    const a1p = (1 + G) * a1;
    const a2p = (1 + G) * a2;
    const C1p = Math.hypot(a1p, b1);
    const C2p = Math.hypot(a2p, b2);

    let h1p = b1 === 0 && a1p === 0 ? 0 : Math.atan2(b1, a1p) * RAD2DEG;
    if (h1p < 0) h1p += 360;
    let h2p = b2 === 0 && a2p === 0 ? 0 : Math.atan2(b2, a2p) * RAD2DEG;
    if (h2p < 0) h2p += 360;

    const dLp = L2 - L1;
    const dCp = C2p - C1p;
    const Cprod = C1p * C2p;

    let dhp = 0;
    if (Cprod !== 0) {
      const dh = h2p - h1p;
      if (Math.abs(dh) <= 180) dhp = dh;
      else if (dh > 180) dhp = dh - 360;
      else dhp = dh + 360;
    }

    const dHp = 2 * Math.sqrt(Cprod) * Math.sin(0.5 * dhp * DEG2RAD);
    const Lbarp = 0.5 * (L1 + L2);
    const Cbarp = 0.5 * (C1p + C2p);

    let hbarp = h1p + h2p;
    if (Cprod !== 0) {
      if (Math.abs(h1p - h2p) <= 180) hbarp = 0.5 * (h1p + h2p);
      else if (h1p + h2p < 360) hbarp = 0.5 * (h1p + h2p + 360);
      else hbarp = 0.5 * (h1p + h2p - 360);
    }

    const T =
      1 -
      0.17 * Math.cos((hbarp - 30) * DEG2RAD) +
      0.24 * Math.cos(2 * hbarp * DEG2RAD) +
      0.32 * Math.cos((3 * hbarp + 6) * DEG2RAD) -
      0.20 * Math.cos((4 * hbarp - 63) * DEG2RAD);

    const dTheta = 30 * Math.exp(-Math.pow((hbarp - 275) / 25, 2));
    const Cbarp7 = Math.pow(Cbarp, 7);
    const RC = 2 * Math.sqrt(Cbarp7 / (Cbarp7 + POW25_7));
    const Lm50sq = Math.pow(Lbarp - 50, 2);
    const SL = 1 + (0.015 * Lm50sq) / Math.sqrt(20 + Lm50sq);
    const SC = 1 + 0.045 * Cbarp;
    const SH = 1 + 0.015 * Cbarp * T;
    const RT = -Math.sin(2 * dTheta * DEG2RAD) * RC;

    const tL = dLp / SL;
    const tC = dCp / SC;
    const tH = dHp / SH;
    return Math.sqrt(tL * tL + tC * tC + tH * tH + RT * tC * tH);
  }

  function nearestOfficialSwatch(hex, pool = COLOR_SWATCHES) {
    const lab = hexToLab(hex);
    let best = pool[0];
    let bestDe = Infinity;
    for (const sw of pool) {
      const de = ciede2000(lab, hexToLab(sw.hex));
      if (de < bestDe) {
        bestDe = de;
        best = sw;
      }
    }
    return { swatch: best, deltaE: bestDe };
  }

  /* ── Optimal Bipartite Color-to-Slot Matching (CIEDE2000) ─────────────── */
  function matchColorsToRack(modelColors, rackSlots, threshold) {
    const m = modelColors.length;
    const s = rackSlots.length;
    const dists = modelColors.map((mc) => {
      const mLab = mc.lab || hexToLab(mc.hex);
      return rackSlots.map((slot) => ciede2000(mLab, slot.lab || hexToLab(slot.hex)));
    });

    // Exact branch-and-bound bipartite assignment (each slot assigned at most once)
    // Maximizes matched count, minimizes total DeltaE among matched pairs
    let bestMatched = -1;
    let bestCost = Infinity;
    let bestAssign = new Array(m).fill(-1);
    const current = new Array(m).fill(-1);
    const used = new Array(s).fill(false);

    // Precompute candidate slots per model color sorted by distance
    const candidates = dists.map((row) => {
      const list = [];
      for (let j = 0; j < s; j++) {
        if (row[j] <= threshold) list.push(j);
      }
      list.sort((a, b) => row[a] - row[b]);
      return list;
    });

    function dfs(idx, matchedCount, cost) {
      // Upper bound pruning
      if (matchedCount + (m - idx) < bestMatched) return;
      if (matchedCount + (m - idx) === bestMatched && cost >= bestCost) return;

      if (idx === m) {
        if (matchedCount > bestMatched || (matchedCount === bestMatched && cost < bestCost)) {
          bestMatched = matchedCount;
          bestCost = cost;
          bestAssign = current.slice();
        }
        return;
      }

      // Try valid unused slots for model color idx
      for (const slotIdx of candidates[idx]) {
        if (!used[slotIdx]) {
          used[slotIdx] = true;
          current[idx] = slotIdx;
          dfs(idx + 1, matchedCount + 1, cost + dists[idx][slotIdx]);
          used[slotIdx] = false;
        }
      }

      // Or leave unmatched (swap needed)
      current[idx] = -1;
      dfs(idx + 1, matchedCount, cost);
    }

    dfs(0, 0, 0);

    const assignments = modelColors.map((mc, i) => {
      const slotIndex = bestAssign[i];
      if (slotIndex >= 0) {
        return {
          modelColor: mc,
          slotIndex,
          matched: true,
          deltaE: dists[i][slotIndex]
        };
      }
      // Find closest slot for reference even if over threshold
      let nearestIdx = 0;
      let nearestDe = Infinity;
      for (let j = 0; j < s; j++) {
        if (dists[i][j] < nearestDe) {
          nearestDe = dists[i][j];
          nearestIdx = j;
        }
      }
      return {
        modelColor: mc,
        slotIndex: -1,
        nearestSlotIndex: nearestIdx,
        matched: false,
        deltaE: nearestDe
      };
    });

    const swapsNeeded = m - bestMatched;
    const avgDeltaE = bestMatched > 0 ? bestCost / bestMatched : 99.0;
    const totalDeltaE = assignments.reduce((acc, a) => acc + a.deltaE, 0) / Math.max(1, m);

    return {
      swapsNeeded,
      matchedCount: bestMatched,
      totalColors: m,
      exceedsCapacity: m > s,
      avgDeltaE,
      totalDeltaE,
      assignments
    };
  }

  /* ── Distinct Loaded Slot Detection & "Any Colors" Flexible Matching ──── */
  function selectDistinctLoadedSlots(rackSlots, minDeltaE = 16.0) {
    const n = rackSlots.length;
    if (n === 0) return [];
    const labs = rackSlots.map((s) => s.lab || hexToLab(s.hex));
    const chosen = [0];
    for (let i = 1; i < n; i++) {
      let tooClose = false;
      for (const cIdx of chosen) {
        if (ciede2000(labs[i], labs[cIdx]) < minDeltaE) {
          tooClose = true;
          break;
        }
      }
      if (!tooClose) chosen.push(i);
    }
    return chosen;
  }

  function inferFlexibleColorCount(modelColors, title) {
    const t = String(title || "");
    if (/\b(dual[\s\-]?colou?r|two[\s\-]?colou?r|2[\s\-]?colou?r|bi[\s\-]?colou?r|1\s+colou?r\s+change|chess|checkers)\b/i.test(t)) {
      return 2;
    }
    if (/\b(tri[\s\-]?colou?r|three[\s\-]?colou?r|3[\s\-]?colou?r)\b/i.test(t)) {
      return Math.min(3, Math.max(2, modelColors.length));
    }
    // Collage photos of color-flexible prints often show 5+ colorways; cap flexible spool need at 4
    return Math.max(2, Math.min(4, modelColors.length));
  }

  function matchAnyColorsToRack(modelColors, rackSlots, title = "") {
    const needed = inferFlexibleColorCount(modelColors, title);
    const effectiveColors = modelColors.slice(0, needed);
    const m = effectiveColors.length;
    const distinctIndices = selectDistinctLoadedSlots(rackSlots, 16.0);
    const available = distinctIndices.length;
    const matchedCount = Math.min(m, available);
    const swapsNeeded = Math.max(0, m - matchedCount);

    // Pair each model color channel with the closest unused contrasting loaded slot
    const remaining = distinctIndices.slice();
    const assignments = effectiveColors.map((mc) => {
      if (remaining.length === 0) {
        return {
          modelColor: mc,
          slotIndex: -1,
          matched: false,
          flexible: true,
          deltaE: 99.0
        };
      }
      const mLab = mc.lab || hexToLab(mc.hex);
      let bestPos = 0;
      let bestDe = Infinity;
      for (let k = 0; k < remaining.length; k++) {
        const sIdx = remaining[k];
        const sLab = rackSlots[sIdx].lab || hexToLab(rackSlots[sIdx].hex);
        const de = ciede2000(mLab, sLab);
        if (de < bestDe) {
          bestDe = de;
          bestPos = k;
        }
      }
      const chosenSlot = remaining.splice(bestPos, 1)[0];
      return {
        modelColor: mc,
        slotIndex: chosenSlot,
        matched: true,
        flexible: true,
        deltaE: bestDe
      };
    });

    return {
      swapsNeeded,
      matchedCount,
      totalColors: m,
      distinctLoaded: available,
      exceedsCapacity: m > rackSlots.length,
      avgDeltaE: 0,
      totalDeltaE: 0,
      assignments,
      colorMode: "any",
      isFlexible: true
    };
  }

  function matchModelToRack(model, enrichedSlots, tolerance) {
    if (model && model.colorMode === "any") {
      return matchAnyColorsToRack(model.colors, enrichedSlots, model.title);
    }
    return {
      ...matchColorsToRack(model.colors, enrichedSlots, tolerance),
      colorMode: "specific",
      isFlexible: false
    };
  }

  /* ── App State & Persistence ───────────────────────────────────────────── */
  const STORAGE_KEY = "spoolmatch_state_v1";
  const PAGE_SIZE = 36;

  const state = {
    printerId: "snapmaker-u1",
    slots: QUICK_RACKS["u1-starter"].map((s) => ({ ...s })),
    selectedSlot: 0,
    activeCategory: "All",
    colorModeFilter: "all",
    swapFilter: "all",
    tolerance: 22,
    visibleCount: PAGE_SIZE,
    catalog: null,
    models: [],
    queueIds: [],
    // Scanner state
    scannerMode: "u1-sides",
    scannerImg: null,
    scannerPins: [],
    draggingPin: -1,
    // Last .3mf check result
    last3mf: null
  };

  function hydrateState() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return;
      const saved = JSON.parse(raw);
      if (saved.printerId && PRINTER_PROFILES[saved.printerId]) {
        state.printerId = saved.printerId;
      }
      if (Array.isArray(saved.slots) && saved.slots.length >= 2) {
        const prof = PRINTER_PROFILES[state.printerId];
        state.slots = saved.slots
          .slice(0, prof.maxSlots)
          .map((s) => ({
            name: String(s.name || "Custom"),
            hex: normalizeHex(s.hex) || "#080A0D"
          }));
        while (state.slots.length < prof.minSlots) {
          state.slots.push({ ...COLOR_SWATCHES[state.slots.length % COLOR_SWATCHES.length] });
        }
      }
      if (typeof saved.tolerance === "number" && [15, 22, 30].includes(saved.tolerance)) {
        state.tolerance = saved.tolerance;
      }
      if (Array.isArray(saved.queueIds)) {
        state.queueIds = saved.queueIds.filter((id) => typeof id === "string");
      }
    } catch (_) {
      /* ignore corrupted localStorage */
    }
  }

  function persistState() {
    try {
      localStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({
          printerId: state.printerId,
          slots: state.slots.map(({ name, hex }) => ({ name, hex })),
          tolerance: state.tolerance,
          queueIds: state.queueIds
        })
      );
    } catch (_) {
      /* ignore quota errors */
    }
  }

  function getProfile() {
    return PRINTER_PROFILES[state.printerId] || PRINTER_PROFILES["snapmaker-u1"];
  }

  function enrichSlots(slots) {
    return slots.map((s) => ({ ...s, lab: hexToLab(s.hex) }));
  }

  /* ── Toast Helper ──────────────────────────────────────────────────────── */
  let toastTimer = null;
  function showToast(message) {
    const el = document.getElementById("toast");
    el.textContent = message;
    el.classList.add("is-visible");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("is-visible"), 2600);
  }

  function copyText(text, successMsg) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard
        .writeText(text)
        .then(() => showToast(successMsg))
        .catch(() => fallbackCopy(text, successMsg));
    } else {
      fallbackCopy(text, successMsg);
    }
  }

  function fallbackCopy(text, successMsg) {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try {
      document.execCommand("copy");
      showToast(successMsg);
    } catch (_) {
      showToast("Copy blocked by browser — select text manually");
    }
    document.body.removeChild(ta);
  }

  function escapeHtml(str) {
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatCompactNum(num) {
    const n = Number(num || 0);
    if (n >= 1000000) return (n / 1000000).toFixed(1) + "M";
    if (n >= 1000) return (n / 1000).toFixed(1) + "k";
    return String(n);
  }

  /* ── Snapmaker Orca T1-T4 Map Builders ─────────────────────────────────── */
  function buildRackOrcaMap() {
    const prof = getProfile();
    const lines = [`=== ${prof.slicerName} Toolhead Map (${prof.name}) ===`];
    state.slots.forEach((slot, i) => {
      lines.push(`${prof.slotLabel(i)} (${prof.slotPosition(i)}): ${slot.name} ${slot.hex}`);
    });
    return lines.join("\n");
  }

  function buildModelOrcaMap(title, match) {
    const prof = getProfile();
    const modeNote = match.isFlexible
      ? `Mode: Any Colors (color-flexible — assign any ${match.totalColors} contrasting loaded spools)`
      : `Mode: Color Matters | Avg ΔE2000: ${match.avgDeltaE < 90 ? match.avgDeltaE.toFixed(1) : "n/a"}`;
    const lines = [
      `=== ${prof.slicerName} Map: ${title} ===`,
      `Printer: ${prof.name} | Swaps Needed: ${match.swapsNeeded} | ${modeNote}`
    ];
    const usedSlots = new Set(match.assignments.filter((a) => a.matched).map((a) => a.slotIndex));
    let swapCursor = 0;

    match.assignments.forEach((a, idx) => {
      const mc = a.modelColor;
      const pctText = mc.pct ? ` (${mc.pct}%)` : "";
      if (a.matched) {
        const slot = state.slots[a.slotIndex];
        if (match.isFlexible) {
          lines.push(
            `Channel ${idx + 1} (any contrasting${pctText}): -> ${prof.slotLabel(a.slotIndex)} (${prof.slotPosition(a.slotIndex)}: ${slot.name} ${slot.hex})`
          );
        } else {
          lines.push(
            `Color ${idx + 1}: ${mc.name || mc.hex} ${mc.hex}${pctText} -> ${prof.slotLabel(a.slotIndex)} (${prof.slotPosition(a.slotIndex)}: ${slot.name}, ΔE ${a.deltaE.toFixed(1)})`
          );
        }
      } else {
        // Recommend an unused slot if available
        let targetSlot = -1;
        for (let k = swapCursor; k < state.slots.length; k++) {
          if (!usedSlots.has(k)) {
            targetSlot = k;
            usedSlots.add(k);
            swapCursor = k + 1;
            break;
          }
        }
        if (match.isFlexible) {
          const targetLabel = targetSlot >= 0 ? `Load contrasting spool into ${prof.slotLabel(targetSlot)} (${prof.slotPosition(targetSlot)})` : "Exceeds toolhead count (pause/swap)";
          lines.push(`Channel ${idx + 1} (extra contrasting color): -> SWAP (${targetLabel})`);
        } else {
          const nearSw = nearestOfficialSwatch(mc.hex, COLOR_SWATCHES).swatch;
          const targetLabel = targetSlot >= 0 ? `Load into ${prof.slotLabel(targetSlot)} (${prof.slotPosition(targetSlot)})` : "Exceeds toolhead count (pause/swap)";
          lines.push(
            `Color ${idx + 1}: ${mc.name || mc.hex} ${mc.hex}${pctText} -> SWAP (${targetLabel}; closest color: ${nearSw.name} ${nearSw.hex})`
          );
        }
      }
    });
    return lines.join("\n");
  }

  /* ── Ranking & Smart 1-Swap Engine ─────────────────────────────────────── */
  function evaluateCatalog(rackSlots = state.slots, tolerance = state.tolerance) {
    const enriched = enrichSlots(rackSlots);
    return state.models.map((model) => {
      const match = matchModelToRack(model, enriched, tolerance);
      const popNorm = Math.min(1, Number(model.popularityScore || 0) / 1000);
      const colorQuality = match.isFlexible ? 0.5 : Math.max(0, 1 - match.avgDeltaE / 40);
      const rankScore = match.isFlexible ? popNorm : popNorm * 0.62 + colorQuality * 0.38;
      return { model, match, rankScore };
    });
  }

  function sortRankedModels(entries) {
    return entries.slice().sort((a, b) => {
      if (a.match.swapsNeeded !== b.match.swapsNeeded) {
        return a.match.swapsNeeded - b.match.swapsNeeded;
      }
      if (a.match.exceedsCapacity !== b.match.exceedsCapacity) {
        return a.match.exceedsCapacity ? 1 : -1;
      }
      // Among 0-swap models in "All Multicolor", showcase exact Color Matters matches ahead of Any Colors
      if (a.match.swapsNeeded === 0 && a.match.isFlexible !== b.match.isFlexible) {
        return a.match.isFlexible ? 1 : -1;
      }
      if (Math.abs(b.rankScore - a.rankScore) > 1e-6) {
        return b.rankScore - a.rankScore;
      }
      return (b.model.popularityScore || 0) - (a.model.popularityScore || 0);
    });
  }

  function computeSmartOneSwapTip(currentRanked) {
    // Only evaluate Color Matters (specific-hue) prints — swapping hues unlocks exact-color models
    const scoped = (
      state.activeCategory === "All"
        ? currentRanked
        : currentRanked.filter((e) => e.model.category === state.activeCategory)
    ).filter((e) => e.model.colorMode !== "any");

    if (scoped.length === 0) return null;

    const baselineZeroIds = new Set(
      scoped.filter((e) => e.match.swapsNeeded === 0).map((e) => e.model.id)
    );
    const baselineZeroCount = baselineZeroIds.size;

    // Candidate colors: all 20 core color swatches not already loaded
    const loadedLabs = state.slots.map((s) => hexToLab(s.hex));
    const candidates = COLOR_SWATCHES.filter((sw) => {
      const swLab = hexToLab(sw.hex);
      return loadedLabs.every((lLab) => ciede2000(swLab, lLab) > 10.0);
    });

    // Only test against models with <= 1 swap currently (since replacing 1 spool can only turn 1-swap into 0-swap, or break a 0-swap)
    // Cap at top 350 most popular candidates so rack interactions stay instant even with 3,000+ models
    const relevantModels = scoped
      .filter((e) => e.match.swapsNeeded <= 1)
      .sort((a, b) => (b.model.popularityScore || 0) - (a.model.popularityScore || 0))
      .slice(0, 350)
      .map((e) => e.model);
    if (relevantModels.length === 0) return null;

    let bestTip = null;
    const testedSlotHexes = new Set();

    for (let slotIdx = 0; slotIdx < state.slots.length; slotIdx++) {
      const slotHex = state.slots[slotIdx].hex;
      if (testedSlotHexes.has(slotHex)) continue;
      testedSlotHexes.add(slotHex);
      for (const cand of candidates) {
        const trialSlots = state.slots.map((s, idx) => (idx === slotIdx ? { ...cand } : s));
        const enriched = enrichSlots(trialSlots);
        let newZeroCount = 0;
        let newlyUnlocked = [];
        let unlockedPop = 0;

        for (const model of relevantModels) {
          const m = matchColorsToRack(model.colors, enriched, state.tolerance);
          if (m.swapsNeeded === 0) {
            newZeroCount++;
            if (!baselineZeroIds.has(model.id)) {
              newlyUnlocked.push(model);
              unlockedPop += Number(model.popularityScore || 0);
            }
          }
        }

        const netGain = newZeroCount - baselineZeroCount;
        if (netGain <= 0 || newlyUnlocked.length === 0) continue;

        if (
          !bestTip ||
          netGain > bestTip.netGain ||
          (netGain === bestTip.netGain && unlockedPop > bestTip.unlockedPop)
        ) {
          newlyUnlocked.sort((a, b) => (b.popularityScore || 0) - (a.popularityScore || 0));
          bestTip = {
            slotIndex: slotIdx,
            fromSlot: state.slots[slotIdx],
            toSwatch: cand,
            netGain,
            newZeroCount,
            newlyUnlockedCount: newlyUnlocked.length,
            topUnlocked: newlyUnlocked.slice(0, 3),
            unlockedPop
          };
        }
      }
    }

    return bestTip;
  }

  /* ── Swap-Minimizing Print Queue Optimizer ─────────────────────────────── */
  function transitionRackForModel(rackHexes, model, threshold, futureColorHexes) {
    const slotsObj = rackHexes.map((hex) => ({ hex, lab: hexToLab(hex) }));
    const match = matchModelToRack(model, slotsObj, threshold);
    const nextRack = rackHexes.slice();

    // Any-Color models with enough contrasting loaded spools require 0 swaps and keep the rack intact
    if (match.isFlexible && match.swapsNeeded === 0) {
      return { swaps: 0, nextRack, swapActions: [], match };
    }

    const matchedSlots = new Set(match.assignments.filter((a) => a.matched).map((a) => a.slotIndex));
    const swapActions = [];

    const missing = match.assignments.filter((a) => !a.matched);
    const candidateVictimSlots = [];
    for (let i = 0; i < nextRack.length; i++) {
      if (!matchedSlots.has(i)) candidateVictimSlots.push(i);
    }

    // Score each unused slot by how many future color-specific queued models need it (replace least-needed slots first!)
    candidateVictimSlots.sort((iA, iB) => {
      const labA = hexToLab(nextRack[iA]);
      const labB = hexToLab(nextRack[iB]);
      let useA = 0;
      let useB = 0;
      for (const fh of futureColorHexes) {
        const flab = hexToLab(fh);
        if (ciede2000(labA, flab) <= threshold) useA++;
        if (ciede2000(labB, flab) <= threshold) useB++;
      }
      return useA - useB;
    });

    missing.forEach((miss, idx) => {
      const victimSlot = candidateVictimSlots[idx];
      let targetHex = miss.modelColor.hex;
      let targetName = miss.modelColor.name || nearestOfficialSwatch(miss.modelColor.hex).swatch.name;
      if (match.isFlexible) {
        // Pick a contrasting color swatch not already in nextRack
        const curLabs = nextRack.map((h) => hexToLab(h));
        const alt = COLOR_SWATCHES.find((sw) => curLabs.every((l) => ciede2000(hexToLab(sw.hex), l) >= 18.0));
        if (alt) {
          targetHex = alt.hex;
          targetName = `${alt.name} (any contrasting)`;
        }
      }
      if (victimSlot !== undefined) {
        const oldHex = nextRack[victimSlot];
        nextRack[victimSlot] = targetHex;
        swapActions.push({
          slotIndex: victimSlot,
          fromHex: oldHex,
          toHex: targetHex,
          toName: targetName
        });
      } else {
        swapActions.push({
          slotIndex: -1,
          fromHex: null,
          toHex: targetHex,
          toName: targetName
        });
      }
    });

    return { swaps: swapActions.length, nextRack, swapActions, match };
  }

  function simulateQueueOrder(modelsInOrder, initialRackHexes, threshold) {
    let rack = initialRackHexes.slice();
    let totalSwaps = 0;
    const steps = [];
    for (let i = 0; i < modelsInOrder.length; i++) {
      const futureColors = [];
      for (let j = i + 1; j < modelsInOrder.length; j++) {
        if (modelsInOrder[j].colorMode !== "any") {
          modelsInOrder[j].colors.forEach((c) => futureColors.push(c.hex));
        }
      }
      const res = transitionRackForModel(rack, modelsInOrder[i], threshold, futureColors);
      totalSwaps += res.swaps;
      steps.push({
        model: modelsInOrder[i],
        swaps: res.swaps,
        swapActions: res.swapActions,
        rackAfter: res.nextRack.slice()
      });
      rack = res.nextRack;
    }
    return { totalSwaps, steps };
  }

  function optimizePrintQueue(queuedModels) {
    const initialHexes = state.slots.map((s) => s.hex);
    if (queuedModels.length <= 1) {
      const sim = simulateQueueOrder(queuedModels, initialHexes, state.tolerance);
      return { optimized: sim, baselineSwaps: sim.totalSwaps, savedSwaps: 0 };
    }

    const baseline = simulateQueueOrder(queuedModels, initialHexes, state.tolerance);

    // Exact branch-and-bound ordering for <= 7 items (<= 5040 permutations, pruned fast);
    // greedy minimum-swap lookahead for larger queues.
    if (queuedModels.length <= 7) {
      let bestTotal = baseline.totalSwaps;
      let bestOrder = queuedModels.slice();
      const used = new Array(queuedModels.length).fill(false);
      const order = [];

      function search(currentRack, swapsSoFar) {
        if (swapsSoFar >= bestTotal) return;
        if (order.length === queuedModels.length) {
          bestTotal = swapsSoFar;
          bestOrder = order.slice();
          return;
        }
        // Order remaining models by immediate swap count ascending for aggressive pruning
        const rem = [];
        for (let i = 0; i < queuedModels.length; i++) {
          if (used[i]) continue;
          const futureColors = [];
          for (let j = 0; j < queuedModels.length; j++) {
            if (!used[j] && j !== i && queuedModels[j].colorMode !== "any") {
              queuedModels[j].colors.forEach((c) => futureColors.push(c.hex));
            }
          }
          const t = transitionRackForModel(currentRack, queuedModels[i], state.tolerance, futureColors);
          rem.push({ idx: i, t });
        }
        rem.sort((a, b) => a.t.swaps - b.t.swaps);

        for (const item of rem) {
          if (swapsSoFar + item.t.swaps >= bestTotal) break;
          used[item.idx] = true;
          order.push(queuedModels[item.idx]);
          search(item.t.nextRack, swapsSoFar + item.t.swaps);
          order.pop();
          used[item.idx] = false;
        }
      }

      search(initialHexes, 0);
      const opt = simulateQueueOrder(bestOrder, initialHexes, state.tolerance);
      return {
        optimized: opt,
        baselineSwaps: baseline.totalSwaps,
        savedSwaps: Math.max(0, baseline.totalSwaps - opt.totalSwaps)
      };
    }

    // Greedy nearest-rack ordering for > 7 models
    const remaining = queuedModels.slice();
    const chosen = [];
    let rack = initialHexes.slice();
    while (remaining.length > 0) {
      let bestIdx = 0;
      let bestTrans = null;
      for (let i = 0; i < remaining.length; i++) {
        const futureColors = [];
        for (let j = 0; j < remaining.length; j++) {
          if (j !== i && remaining[j].colorMode !== "any") {
            remaining[j].colors.forEach((c) => futureColors.push(c.hex));
          }
        }
        const t = transitionRackForModel(rack, remaining[i], state.tolerance, futureColors);
        if (!bestTrans || t.swaps < bestTrans.swaps) {
          bestTrans = t;
          bestIdx = i;
        }
      }
      chosen.push(remaining.splice(bestIdx, 1)[0]);
      rack = bestTrans.nextRack;
    }
    const opt = simulateQueueOrder(chosen, initialHexes, state.tolerance);
    return {
      optimized: opt,
      baselineSwaps: baseline.totalSwaps,
      savedSwaps: Math.max(0, baseline.totalSwaps - opt.totalSwaps)
    };
  }

  /* ── Rendering: Loaded Rack & Swatches ─────────────────────────────────── */
  function renderSlotButton(slot, index, prof) {
    const isSel = index === state.selectedSlot;

    return `
      <button type="button" class="spool-slot ${isSel ? "is-selected" : ""}" data-slot-index="${index}" aria-pressed="${isSel}">
        <span class="spool-disc" style="background:${escapeHtml(slot.hex)}" aria-hidden="true"></span>
        <span class="spool-meta">
          <span class="spool-slot-header">
            <span class="spool-slot-id">${escapeHtml(prof.slotLabel(index))} · ${escapeHtml(prof.slotPosition(index))}</span>
          </span>
          <span class="spool-name">${escapeHtml(slot.name)}</span>
          <span class="spool-hex">${escapeHtml(slot.hex)}</span>
        </span>
      </button>
    `;
  }

  function renderRack() {
    const prof = getProfile();
    const container = document.getElementById("rack-slots-container");
    document.getElementById("printer-profile-select").value = prof.id;
    document.getElementById("printer-spec-pill").textContent = prof.spec;
    document.getElementById("copy-map-label").textContent = prof.copyLabel;

    const addBtn = document.getElementById("add-slot-btn");
    const remBtn = document.getElementById("remove-slot-btn");
    addBtn.hidden = prof.fixedSlots || state.slots.length >= prof.maxSlots;
    remBtn.hidden = prof.fixedSlots || state.slots.length <= prof.minSlots;

    if (prof.layout === "u1-2l2r") {
      const leftHtml = [0, 1].map((i) => renderSlotButton(state.slots[i], i, prof)).join("");
      const rightHtml = [2, 3].map((i) => renderSlotButton(state.slots[i], i, prof)).join("");
      const headsHtml = state.slots
        .map(
          (s, i) => `
          <div class="u1-head-chip">
            <span class="u1-head-dot" style="background:${escapeHtml(s.hex)}"></span>
            <span>T${i + 1}</span>
          </div>`
        )
        .join("");

      container.innerHTML = `
        <div class="u1-gantry-layout">
          <div class="u1-side">
            <div class="u1-side-label"><span>Left Side Feeders</span><span>2 Spools · T1–T2</span></div>
            <div class="u1-side-slots">${leftHtml}</div>
          </div>
          <div class="u1-bridge" aria-hidden="true">
            <div class="u1-bridge-head">SnapSwap Dock</div>
            <div class="u1-heads-bar">${headsHtml}</div>
            <div class="u1-bridge-meta">4 preheated heads<br>270³ mm · 5s swap</div>
          </div>
          <div class="u1-side">
            <div class="u1-side-label"><span>Right Side Feeders</span><span>2 Spools · T3–T4</span></div>
            <div class="u1-side-slots">${rightHtml}</div>
          </div>
        </div>
      `;
    } else {
      container.innerHTML = `
        <div class="linear-slots-grid">
          ${state.slots.map((s, i) => renderSlotButton(s, i, prof)).join("")}
        </div>
      `;
    }

    if (state.selectedSlot >= state.slots.length) state.selectedSlot = 0;
    document.getElementById("editing-slot-label").textContent =
      `${prof.slotLabel(state.selectedSlot)} (${prof.slotPosition(state.selectedSlot)})`;

    renderSwatchDrawer();
  }

  function renderSwatchDrawer() {
    const grid = document.getElementById("swatch-grid");
    const activeSlot = state.slots[state.selectedSlot];

    document.getElementById("custom-color-picker").value = activeSlot.hex;
    document.getElementById("custom-hex-input").value = activeSlot.hex;

    grid.innerHTML = COLOR_SWATCHES
      .map((sw, idx) => {
        const isCurrent = sw.hex.toUpperCase() === activeSlot.hex.toUpperCase();
        return `
          <button type="button" class="swatch-chip ${isCurrent ? "is-current" : ""}" data-swatch-idx="${idx}">
            <span class="swatch-dot" style="background:${escapeHtml(sw.hex)}" aria-hidden="true"></span>
            <span class="swatch-chip-text">
              <span class="swatch-chip-name">${escapeHtml(sw.name)}</span>
              <span class="swatch-chip-hex">${escapeHtml(sw.hex)}</span>
            </span>
          </button>
        `;
      })
      .join("");
  }

  /* ── Rendering: Smart 1-Swap Tip, Categories, Catalog Grid ─────────────── */
  function renderSmartTip(tip) {
    const banner = document.getElementById("smart-swap-banner");
    if (!tip) {
      banner.hidden = true;
      banner.innerHTML = "";
      return;
    }
    const prof = getProfile();
    const slotTag = `${prof.slotLabel(tip.slotIndex)}`;
    const examples = tip.topUnlocked.map((m) => escapeHtml(m.title)).join(", ");
    banner.hidden = false;
    banner.innerHTML = `
      <div class="tip-main">
        <span class="tip-kicker">Smart 1-Swap Tip</span>
        <div class="tip-swatches">
          <span class="tip-pill-swatch">
            <span class="tip-dot" style="background:${escapeHtml(tip.fromSlot.hex)}"></span>
            ${escapeHtml(slotTag)} ${escapeHtml(tip.fromSlot.name)}
          </span>
          <span aria-hidden="true">→</span>
          <span class="tip-pill-swatch">
            <span class="tip-dot" style="background:${escapeHtml(tip.toSwatch.hex)}"></span>
            ${escapeHtml(tip.toSwatch.name)} (${escapeHtml(tip.toSwatch.hex)})
          </span>
        </div>
        <div class="tip-copy">
          Unlocks <strong>+${tip.netGain} Color Matters zero-swap print${tip.netGain === 1 ? "" : "s"}</strong>
          (${tip.newZeroCount} exact ready)${examples ? ` — incl. ${examples}` : ""}
        </div>
      </div>
      <button type="button" id="apply-smart-swap-btn" class="btn btn-sm btn-accent">Apply 1-Swap</button>
    `;

    document.getElementById("apply-smart-swap-btn").addEventListener("click", () => {
      state.slots[tip.slotIndex] = { ...tip.toSwatch };
      state.selectedSlot = tip.slotIndex;
      persistState();
      renderAll();
      showToast(`Swapped ${slotTag} -> ${tip.toSwatch.name} (${tip.toSwatch.hex})`);
    });
  }

  function renderModeCounts(ranked) {
    const inCat =
      state.activeCategory === "All"
        ? ranked
        : ranked.filter((e) => e.model.category === state.activeCategory);
    const specificCount = inCat.filter((e) => e.model.colorMode !== "any").length;
    const anyCount = inCat.filter((e) => e.model.colorMode === "any").length;
    const elAll = document.getElementById("mode-count-all");
    const elSpec = document.getElementById("mode-count-specific");
    const elAny = document.getElementById("mode-count-any");
    if (elAll) elAll.textContent = String(inCat.length);
    if (elSpec) elSpec.textContent = String(specificCount);
    if (elAny) elAny.textContent = String(anyCount);
  }

  function renderCategoryTabs(ranked) {
    const nav = document.getElementById("category-tabs");
    const categories = (state.catalog && state.catalog.categories) || [];
    const tabs = ["All", ...categories];
    const modeScoped =
      state.colorModeFilter === "all"
        ? ranked
        : ranked.filter((e) =>
            state.colorModeFilter === "any" ? e.model.colorMode === "any" : e.model.colorMode !== "any"
          );

    nav.innerHTML = tabs
      .map((cat) => {
        const subset = cat === "All" ? modeScoped : modeScoped.filter((e) => e.model.category === cat);
        const zeroReady = subset.filter((e) => e.match.swapsNeeded === 0).length;
        const active = state.activeCategory === cat;
        return `
          <button type="button" class="cat-tab ${active ? "is-active" : ""}" data-cat="${escapeHtml(cat)}">
            ${zeroReady > 0 ? '<span class="cat-ready-dot" title="Has 0-swap matches"></span>' : ""}
            <span>${escapeHtml(cat)}</span>
            <span class="cat-count">${zeroReady > 0 ? `${zeroReady}/${subset.length}` : subset.length}</span>
          </button>
        `;
      })
      .join("");
  }

  function renderCatalogGrid(ranked) {
    const grid = document.getElementById("model-grid");
    const pager = document.getElementById("catalog-pagination");
    const prof = getProfile();
    const queueSet = new Set(state.queueIds);

    let filtered =
      state.activeCategory === "All"
        ? ranked
        : ranked.filter((e) => e.model.category === state.activeCategory);

    if (state.colorModeFilter === "specific") {
      filtered = filtered.filter((e) => e.model.colorMode !== "any");
    } else if (state.colorModeFilter === "any") {
      filtered = filtered.filter((e) => e.model.colorMode === "any");
    }

    if (state.swapFilter !== "all") {
      const maxSwaps = Number(state.swapFilter);
      filtered = filtered.filter((e) => e.match.swapsNeeded <= maxSwaps);
    }

    const sorted = sortRankedModels(filtered);
    const exactZero = sorted.filter((e) => e.match.swapsNeeded === 0 && !e.match.isFlexible).length;
    const anyZero = sorted.filter((e) => e.match.swapsNeeded === 0 && e.match.isFlexible).length;
    const totalZero = exactZero + anyZero;
    if (state.colorModeFilter === "all") {
      document.getElementById("catalog-summary").textContent =
        `${sorted.length} models · ${totalZero} ready (${exactZero} exact · ${anyZero} any colors)`;
    } else {
      document.getElementById("catalog-summary").textContent =
        `${sorted.length} models · ${totalZero} ready (0 swaps)`;
    }

    if (sorted.length === 0) {
      pager.hidden = true;
      pager.innerHTML = "";
      grid.innerHTML = `
        <div class="empty-state" style="grid-column: 1 / -1;">
          <strong>No models match this filter right now.</strong>
          <p class="brand-sub" style="margin-top:0.35rem;">Try switching to "All Multicolor" or "All Swaps", relaxing CIEDE2000 tolerance, or applying the Smart 1-Swap Tip above.</p>
        </div>
      `;
      return;
    }

    const visibleSlice = sorted.slice(0, state.visibleCount);

    grid.innerHTML = visibleSlice
      .map(({ model, match }) => {
        let badgeClass = "is-many";
        let badgeText = `${match.swapsNeeded} Swaps`;

        if (match.isFlexible) {
          if (match.swapsNeeded === 0) {
            badgeClass = "is-flexible";
            badgeText = `Any ${match.totalColors} Colors · 0 Swaps`;
          } else {
            badgeClass = match.swapsNeeded === 1 ? "is-one" : "is-many";
            badgeText = `Need +${match.swapsNeeded} Contrasting`;
          }
        } else if (match.swapsNeeded === 0) {
          badgeClass = "is-zero";
          badgeText = "Exact Match · 0 Swaps";
        } else if (match.swapsNeeded === 1) {
          badgeClass = "is-one";
          badgeText = "1 Swap";
        }

        const colorPills = match.assignments
          .map((a) => {
            const mc = a.modelColor;
            if (match.isFlexible) {
              if (a.matched) {
                const slot = state.slots[a.slotIndex];
                return `
                  <span class="match-pill is-flexible" title="Color-flexible: prints with your loaded ${escapeHtml(prof.slotLabel(a.slotIndex))} (${escapeHtml(slot.name)} ${escapeHtml(slot.hex)})">
                    <span class="match-dot" style="background:${escapeHtml(slot.hex)}"></span>
                    <span>${escapeHtml(prof.slotLabel(a.slotIndex))}</span>
                    <span>${escapeHtml(slot.name)}</span>
                  </span>
                `;
              }
              return `
                <span class="match-pill is-swap" title="Needs another distinct contrasting spool loaded">
                  <span class="match-dot" style="background:${escapeHtml(mc.hex)}"></span>
                  <span>+1 COLOR</span>
                </span>
              `;
            }
            if (a.matched) {
              return `
                <span class="match-pill is-matched" title="Matched to ${escapeHtml(prof.slotLabel(a.slotIndex))} (ΔE2000 ${a.deltaE.toFixed(1)})">
                  <span class="match-dot" style="background:${escapeHtml(mc.hex)}"></span>
                  <span>${escapeHtml(prof.slotLabel(a.slotIndex))}</span>
                  <span>Δ${Math.round(a.deltaE)}</span>
                </span>
              `;
            }
            return `
              <span class="match-pill is-swap" title="Needs swap: ${escapeHtml(mc.name || mc.hex)} (${escapeHtml(mc.hex)})">
                <span class="match-dot" style="background:${escapeHtml(mc.hex)}"></span>
                <span>SWAP</span>
              </span>
            `;
          })
          .join("");

        const modeBadgeHtml = match.isFlexible
          ? '<span class="mode-badge is-any" title="Genuinely multicolor, but any contrasting loaded spools work">Any Colors</span>'
          : '<span class="mode-badge is-specific" title="Specific filament hues define this design">Color Matters</span>';

        const kickerRightText = match.isFlexible
          ? `Uses any ${match.totalColors} contrasting spools`
          : `${match.matchedCount}/${match.totalColors} match · avg ΔE ${match.avgDeltaE < 90 ? match.avgDeltaE.toFixed(1) : "—"}`;

        const isQueued = queueSet.has(model.id);
        const overflowHtml = match.exceedsCapacity
          ? `<div class="overflow-warning">${model.colors.length} colors detected · exceeds ${state.slots.length} ${escapeHtml(prof.name)} slots</div>`
          : "";

        return `
          <article class="model-card" data-model-id="${escapeHtml(model.id)}">
            <a class="card-media" href="${escapeHtml(model.url)}" target="_blank" rel="noopener noreferrer">
              <img src="${escapeHtml(model.thumbnailUrl)}" alt="${escapeHtml(model.title)}" loading="lazy" referrerpolicy="no-referrer">
              <div class="card-badges-top">
                <span class="swap-badge ${badgeClass}">${badgeText}</span>
                <span class="source-badge">${escapeHtml(model.source)}</span>
              </div>
            </a>
            <div class="card-body">
              <div class="card-kicker">
                <span class="card-kicker-left">
                  <span class="card-cat-tag">${escapeHtml(model.category)}</span>
                  ${modeBadgeHtml}
                </span>
                <span class="card-de-tag">${kickerRightText}</span>
              </div>
              <h2 class="card-title">
                <a href="${escapeHtml(model.url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(model.title)}</a>
              </h2>
              <div class="card-creator">
                <a href="${escapeHtml(model.creatorUrl || model.url)}" target="_blank" rel="noopener noreferrer">by ${escapeHtml(model.creator)}</a>
                <span class="card-metrics" title="Likes and downloads">
                  <span>♥ ${formatCompactNum(model.likes)}</span>
                  <span>⬇ ${formatCompactNum(model.downloads)}</span>
                </span>
              </div>
              <div class="color-match-strip">${colorPills}</div>
              ${overflowHtml}
              <div class="card-actions">
                <a class="btn btn-sm btn-primary btn-open" href="${escapeHtml(model.url)}" target="_blank" rel="noopener noreferrer">Open STL ↗</a>
                <button type="button" class="btn btn-sm" data-copy-model="${escapeHtml(model.id)}" title="Copy ${escapeHtml(prof.slicerName)} slot mapping">Copy Map</button>
                <button type="button" class="btn btn-sm ${isQueued ? "btn-queued" : ""}" data-toggle-queue="${escapeHtml(model.id)}">${isQueued ? "Queued ✓" : "+ Queue"}</button>
              </div>
            </div>
          </article>
        `;
      })
      .join("");

    const remaining = sorted.length - visibleSlice.length;
    if (remaining > 0) {
      const nextStep = Math.min(PAGE_SIZE, remaining);
      pager.hidden = false;
      pager.innerHTML = `
        <span class="pagination-meta">Showing ${visibleSlice.length} of ${sorted.length} models</span>
        <button type="button" id="load-more-btn" class="btn btn-primary">Load ${nextStep} More</button>
        <button type="button" id="show-all-btn" class="btn btn-soft">Show All (${sorted.length})</button>
      `;
      document.getElementById("load-more-btn").addEventListener("click", () => {
        state.visibleCount += PAGE_SIZE;
        renderCatalogGrid(ranked);
      });
      document.getElementById("show-all-btn").addEventListener("click", () => {
        state.visibleCount = sorted.length;
        renderCatalogGrid(ranked);
      });
    } else if (sorted.length > PAGE_SIZE) {
      pager.hidden = false;
      pager.innerHTML = `<span class="pagination-meta">Showing all ${sorted.length} models</span>`;
    } else {
      pager.hidden = true;
      pager.innerHTML = "";
    }
  }

  function updateQueueBadge() {
    document.getElementById("queue-count-badge").textContent = String(state.queueIds.length);
  }

  function renderAll() {
    renderRack();
    const ranked = evaluateCatalog();
    renderModeCounts(ranked);
    renderCategoryTabs(ranked);
    renderSmartTip(computeSmartOneSwapTip(ranked));
    renderCatalogGrid(ranked);
    updateQueueBadge();
    if (state.last3mf) render3mfResult(state.last3mf);
  }

  /* ── Print Queue Modal Rendering ───────────────────────────────────────── */
  function renderQueueModal() {
    const body = document.getElementById("queue-modal-body");
    const prof = getProfile();
    const byId = new Map(state.models.map((m) => [m.id, m]));
    const queuedModels = state.queueIds.map((id) => byId.get(id)).filter(Boolean);

    if (queuedModels.length === 0) {
      body.innerHTML = `
        <div class="empty-state">
          <strong>Your print queue is empty.</strong>
          <p class="brand-sub" style="margin-top:0.4rem;">Click <strong>+ Queue</strong> on any catalog models to compute the print sequence with the fewest total spool swaps starting from your loaded ${escapeHtml(prof.name)} rack.</p>
        </div>
      `;
      return;
    }

    const result = optimizePrintQueue(queuedModels);
    const stepsHtml = result.optimized.steps
      .map((step, idx) => {
        const swapText =
          step.swaps === 0
            ? step.model.colorMode === "any"
              ? "0 swaps (Any Colors) — uses your currently loaded contrasting spools"
              : "0 swaps — print immediately with current loaded spools"
            : step.swapActions
                .map((act) =>
                  act.slotIndex >= 0
                    ? `Swap ${prof.slotLabel(act.slotIndex)} (${act.fromHex}) → ${act.toName} ${act.toHex}`
                    : `Load ${act.toName} ${act.toHex} (extra color)`
                )
                .join("  |  ");

        return `
          <div class="queue-step">
            <div class="queue-step-top">
              <div class="filter-group">
                <span class="queue-step-num">#${idx + 1}</span>
                <a href="${escapeHtml(step.model.url)}" target="_blank" rel="noopener noreferrer"><strong>${escapeHtml(step.model.title)}</strong></a>
                <span class="mode-badge ${step.model.colorMode === "any" ? "is-any" : "is-specific"}">${step.model.colorMode === "any" ? "Any Colors" : "Color Matters"}</span>
                <span class="brand-sub">(${escapeHtml(step.model.category)})</span>
              </div>
              <button type="button" class="btn btn-sm" data-remove-queue="${escapeHtml(step.model.id)}">Remove</button>
            </div>
            <div class="queue-swap-note ${step.swaps === 0 ? "is-zero" : ""}">${escapeHtml(swapText)}</div>
          </div>
        `;
      })
      .join("");

    body.innerHTML = `
      <div class="queue-summary-bar">
        <div class="queue-stat">
          <div class="queue-stat-label">Queued Prints</div>
          <div class="queue-stat-val">${queuedModels.length}</div>
        </div>
        <div class="queue-stat">
          <div class="queue-stat-label">Optimized Swaps</div>
          <div class="queue-stat-val" style="color:var(--ready)">${result.optimized.totalSwaps}</div>
        </div>
        <div class="queue-stat">
          <div class="queue-stat-label">Swaps Saved</div>
          <div class="queue-stat-val" style="color:var(--accent)">${result.savedSwaps}</div>
        </div>
      </div>
      <div class="queue-step-list">${stepsHtml}</div>
    `;
  }

  function buildQueuePlanText() {
    const prof = getProfile();
    const byId = new Map(state.models.map((m) => [m.id, m]));
    const queuedModels = state.queueIds.map((id) => byId.get(id)).filter(Boolean);
    if (queuedModels.length === 0) return "";
    const result = optimizePrintQueue(queuedModels);
    const lines = [
      `=== SpoolMatch Print Queue (${prof.name}) ===`,
      `Total Swaps: ${result.optimized.totalSwaps} (saves ${result.savedSwaps} swaps vs. original order)`,
      ""
    ];
    result.optimized.steps.forEach((step, idx) => {
      lines.push(`${idx + 1}. ${step.model.title} — ${step.model.url}`);
      if (step.swaps === 0) {
        lines.push("   -> 0 swaps (ready now)");
      } else {
        step.swapActions.forEach((act) => {
          lines.push(
            act.slotIndex >= 0
              ? `   -> Swap ${prof.slotLabel(act.slotIndex)} (${act.fromHex}) => ${act.toName} ${act.toHex}`
              : `   -> Load ${act.toName} ${act.toHex}`
          );
        });
      }
    });
    return lines.join("\n");
  }

  /* ── Local Browser Spool Photo Scanner (Canvas + Draggable Pins) ──────── */
  const scannerCanvas = document.getElementById("scanner-canvas");
  const scannerCtx = scannerCanvas.getContext("2d", { willReadFrequently: true });
  let scannerBaseImageData = null;

  function samplePatchHex(imgData, cx, cy, radius) {
    const { width, height, data } = imgData;
    const samples = [];
    const r2 = radius * radius;
    const x0 = Math.max(0, Math.floor(cx - radius));
    const x1 = Math.min(width - 1, Math.ceil(cx + radius));
    const y0 = Math.max(0, Math.floor(cy - radius));
    const y1 = Math.min(height - 1, Math.ceil(cy + radius));

    for (let y = y0; y <= y1; y++) {
      for (let x = x0; x <= x1; x++) {
        if ((x - cx) * (x - cx) + (y - cy) * (y - cy) > r2) continue;
        const off = (y * width + x) * 4;
        const r = data[off];
        const g = data[off + 1];
        const b = data[off + 2];
        const lum = 0.2126 * r + 0.7152 * g + 0.0722 * b;
        samples.push({ r, g, b, lum });
      }
    }
    if (samples.length === 0) return "#8C9099";

    // Trim top 20% specular glare & bottom 15% deep shadow before computing median
    samples.sort((a, b) => a.lum - b.lum);
    const start = Math.floor(samples.length * 0.15);
    const end = Math.max(start + 1, Math.floor(samples.length * 0.8));
    const trimmed = samples.slice(start, end);
    const rs = trimmed.map((p) => p.r).sort((a, b) => a - b);
    const gs = trimmed.map((p) => p.g).sort((a, b) => a - b);
    const bs = trimmed.map((p) => p.b).sort((a, b) => a - b);
    const mid = Math.floor(trimmed.length / 2);
    return rgbToHex(rs[mid], gs[mid], bs[mid]);
  }

  function bestSpoolPointInRect(imgData, rx0, ry0, rx1, ry1) {
    const { width, height, data } = imgData;
    const bgLab = rgbToLab(data[0], data[1], data[2]);
    const midX = (rx0 + rx1) / 2;
    const midY = (ry0 + ry1) / 2;
    const rectW = Math.max(1, rx1 - rx0);
    const rectH = Math.max(1, ry1 - ry0);
    const patchStep = Math.max(4, Math.round(Math.min(rectW, rectH) * 0.06));

    let bestX = midX;
    let bestY = midY;
    let bestScore = -1;
    const steps = 8;

    const getRgb = (x, y) => {
      const cx = Math.min(width - 1, Math.max(0, Math.round(x)));
      const cy = Math.min(height - 1, Math.max(0, Math.round(y)));
      const off = (cy * width + cx) * 4;
      return [data[off], data[off + 1], data[off + 2]];
    };

    for (let sy = 1; sy <= steps; sy++) {
      for (let sx = 1; sx <= steps; sx++) {
        const px = Math.round(rx0 + (rectW * sx) / (steps + 1));
        const py = Math.round(ry0 + (rectH * sy) / (steps + 1));
        const [r, g, b] = getRgb(px, py);
        const lab = rgbToLab(r, g, b);

        // Measure 5-point local patch uniformity (rejects thin flange borders & hub edges)
        const neighbors = [
          getRgb(px - patchStep, py),
          getRgb(px + patchStep, py),
          getRgb(px, py - patchStep),
          getRgb(px, py + patchStep)
        ];
        let spread = 0;
        for (const [nr, ng, nb] of neighbors) {
          spread += Math.abs(nr - r) + Math.abs(ng - g) + Math.abs(nb - b);
        }
        const avgSpread = spread / 12; // 0 = perfectly uniform filament band
        const uniformity = 1 / (1 + avgSpread * 0.14);

        // Prefer filament winding annulus (slightly offset from dead-center hub) and reject frame corners
        const normDist = Math.hypot((px - midX) / (rectW * 0.5), (py - midY) / (rectH * 0.5));
        const coilPrior = Math.exp(-Math.pow((normDist - 0.32) / 0.42, 2));
        const chroma = Math.hypot(lab[1], lab[2]);
        const bgContrast = Math.min(35, ciede2000(lab, bgLab));

        // High uniformity on the filament coil beats thin high-contrast dark rims
        const score = uniformity * coilPrior * (18 + chroma * 0.45 + bgContrast * 0.35);
        if (score > bestScore) {
          bestScore = score;
          bestX = px;
          bestY = py;
        }
      }
    }
    return { x: bestX, y: bestY };
  }

  function autoDetectScannerPins() {
    if (!scannerBaseImageData) return;
    const w = scannerCanvas.width;
    const h = scannerCanvas.height;
    const prof = getProfile();
    const pins = [];

    if (state.scannerMode === "u1-sides") {
      // Snapmaker U1 physical layout: 2 spools on Left side (T1, T2) + 2 spools on Right side (T3, T4)
      const regions = [
        { label: "T1 · L1", r: [0.04, 0.12, 0.34, 0.48] },
        { label: "T2 · L2", r: [0.04, 0.52, 0.34, 0.88] },
        { label: "T3 · R1", r: [0.66, 0.12, 0.96, 0.48] },
        { label: "T4 · R2", r: [0.66, 0.52, 0.96, 0.88] }
      ];
      regions.forEach((reg, idx) => {
        const pt = bestSpoolPointInRect(
          scannerBaseImageData,
          w * reg.r[0],
          h * reg.r[1],
          w * reg.r[2],
          h * reg.r[3]
        );
        pins.push({ slotIndex: idx, label: reg.label, x: pt.x, y: pt.y, hex: "#8C9099" });
      });
    } else {
      const count = state.slots.length;
      const bandW = (w * 0.88) / count;
      for (let i = 0; i < count; i++) {
        const rx0 = w * 0.06 + i * bandW;
        const rx1 = rx0 + bandW;
        const pt = bestSpoolPointInRect(scannerBaseImageData, rx0, h * 0.22, rx1, h * 0.78);
        pins.push({ slotIndex: i, label: prof.slotLabel(i), x: pt.x, y: pt.y, hex: "#8C9099" });
      }
    }

    state.scannerPins = pins;
    refreshScannedColorsAndDraw();
  }

  function refreshScannedColorsAndDraw() {
    if (!scannerBaseImageData) return;
    const w = scannerCanvas.width;
    const h = scannerCanvas.height;
    const sampleRadius = Math.max(6, Math.round(Math.min(w, h) * 0.025));

    scannerCtx.putImageData(scannerBaseImageData, 0, 0);

    // Draw subtle layout guide for U1 Sides mode
    if (state.scannerMode === "u1-sides") {
      scannerCtx.save();
      scannerCtx.strokeStyle = "rgba(255,255,255,0.35)";
      scannerCtx.setLineDash([5, 5]);
      scannerCtx.lineWidth = 1.5;
      scannerCtx.strokeRect(w * 0.03, h * 0.06, w * 0.33, h * 0.88);
      scannerCtx.strokeRect(w * 0.64, h * 0.06, w * 0.33, h * 0.88);
      scannerCtx.restore();
    }

    state.scannerPins.forEach((pin) => {
      pin.hex = samplePatchHex(scannerBaseImageData, pin.x, pin.y, sampleRadius);
      // Draw crisp sampling reticle + label badge
      scannerCtx.save();
      scannerCtx.beginPath();
      scannerCtx.arc(pin.x, pin.y, sampleRadius + 4, 0, Math.PI * 2);
      scannerCtx.fillStyle = pin.hex;
      scannerCtx.fill();
      scannerCtx.lineWidth = 3;
      scannerCtx.strokeStyle = "#FFFFFF";
      scannerCtx.stroke();
      scannerCtx.beginPath();
      scannerCtx.arc(pin.x, pin.y, sampleRadius + 6, 0, Math.PI * 2);
      scannerCtx.lineWidth = 1.5;
      scannerCtx.strokeStyle = "#16171A";
      scannerCtx.stroke();

      // Label tag
      scannerCtx.font = "bold 12px ui-monospace, monospace";
      const tw = scannerCtx.measureText(pin.label).width;
      const bx = Math.max(4, Math.min(w - tw - 14, pin.x - tw / 2 - 5));
      const by = Math.max(22, pin.y - sampleRadius - 10);
      scannerCtx.fillStyle = "rgba(22, 23, 26, 0.88)";
      scannerCtx.fillRect(bx, by - 14, tw + 10, 18);
      scannerCtx.fillStyle = "#FFFFFF";
      scannerCtx.fillText(pin.label, bx + 5, by - 1);
      scannerCtx.restore();
    });

    const grid = document.getElementById("scanner-pins-grid");
    grid.innerHTML = state.scannerPins
      .map((pin) => {
        const nearest = nearestOfficialSwatch(pin.hex, COLOR_SWATCHES);
        return `
          <div class="pin-readout">
            <span class="pin-readout-swatch" style="background:${escapeHtml(pin.hex)}"></span>
            <div style="min-width:0">
              <div style="font-size:0.78rem;font-weight:700;font-family:var(--font-mono)">${escapeHtml(pin.label)} · ${escapeHtml(pin.hex)}</div>
              <div class="brand-sub" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis">≈ ${escapeHtml(nearest.swatch.name)} (ΔE ${nearest.deltaE.toFixed(1)})</div>
            </div>
          </div>
        `;
      })
      .join("");

    document.getElementById("apply-scanned-btn").disabled = state.scannerPins.length === 0;
  }

  function loadScannerImageSource(imgElement) {
    const maxW = 760;
    const maxH = 440;
    const scale = Math.min(1, maxW / imgElement.width, maxH / imgElement.height);
    const w = Math.max(120, Math.round(imgElement.width * scale));
    const h = Math.max(120, Math.round(imgElement.height * scale));
    scannerCanvas.width = w;
    scannerCanvas.height = h;
    scannerCtx.drawImage(imgElement, 0, 0, w, h);
    scannerBaseImageData = scannerCtx.getImageData(0, 0, w, h);
    scannerCanvas.hidden = false;
    document.getElementById("scanner-placeholder").hidden = true;
    document.getElementById("scanner-stage").classList.add("has-image");
    autoDetectScannerPins();
  }

  function renderDemoU1Photo() {
    // Synthesizes a realistic Snapmaker U1 side-spool workbench photo locally on canvas
    const off = document.createElement("canvas");
    off.width = 720;
    off.height = 420;
    const c = off.getContext("2d");

    // Neutral workbench wall
    const grad = c.createLinearGradient(0, 0, 0, 420);
    grad.addColorStop(0, "#e5e3dc");
    grad.addColorStop(1, "#cfccc2");
    c.fillStyle = grad;
    c.fillRect(0, 0, 720, 420);

    // Center U1 printer chassis silhouette
    c.fillStyle = "#2b2e35";
    c.fillRect(225, 45, 270, 330);
    c.fillStyle = "#1c1e23";
    c.fillRect(245, 75, 230, 240);
    c.fillStyle = "#e05315";
    c.fillRect(245, 63, 230, 6);
    c.fillStyle = "#9aa0ac";
    c.font = "bold 14px ui-monospace, monospace";
    c.fillText("SNAPMAKER U1", 302, 348);

    const drawSpool = (cx, cy, hex) => {
      c.save();
      c.beginPath();
      c.arc(cx, cy, 62, 0, Math.PI * 2);
      c.fillStyle = "#41454d";
      c.fill();
      c.beginPath();
      c.arc(cx, cy, 52, 0, Math.PI * 2);
      c.fillStyle = hex;
      c.fill();
      // Subtle specular highlight arc
      c.beginPath();
      c.arc(cx - 12, cy - 12, 34, -Math.PI * 0.7, -Math.PI * 0.25);
      c.strokeStyle = "rgba(255,255,255,0.22)";
      c.lineWidth = 8;
      c.stroke();
      // Inner cardboard hub
      c.beginPath();
      c.arc(cx, cy, 20, 0, Math.PI * 2);
      c.fillStyle = "#c9b394";
      c.fill();
      c.beginPath();
      c.arc(cx, cy, 10, 0, Math.PI * 2);
      c.fillStyle = "#2b2e35";
      c.fill();
      c.restore();
    };

    if (state.scannerMode === "u1-sides") {
      drawSpool(120, 125, "#2D9E59"); // T1 Left 1: Green
      drawSpool(120, 295, "#080A0D"); // T2 Left 2: Black
      drawSpool(600, 125, "#F97429"); // T3 Right 1: Orange
      drawSpool(600, 295, "#E2DEDB"); // T4 Right 2: Pearl White
    } else {
      const palette = ["#2D9E59", "#080A0D", "#F97429", "#E2DEDB", "#5EBDDB"];
      const n = state.slots.length;
      const step = 620 / n;
      for (let i = 0; i < n; i++) {
        drawSpool(50 + step * (i + 0.5), 210, palette[i % palette.length]);
      }
    }

    const img = new Image();
    img.onload = () => loadScannerImageSource(img);
    img.src = off.toDataURL("image/png");
  }

  function setupScannerPointerEvents() {
    function canvasCoords(evt) {
      const rect = scannerCanvas.getBoundingClientRect();
      return {
        x: ((evt.clientX - rect.left) * scannerCanvas.width) / rect.width,
        y: ((evt.clientY - rect.top) * scannerCanvas.height) / rect.height
      };
    }

    scannerCanvas.addEventListener("pointerdown", (evt) => {
      if (!state.scannerPins.length) return;
      const pt = canvasCoords(evt);
      let hit = -1;
      let bestDist = 30;
      state.scannerPins.forEach((pin, idx) => {
        const d = Math.hypot(pin.x - pt.x, pin.y - pt.y);
        if (d < bestDist) {
          bestDist = d;
          hit = idx;
        }
      });
      if (hit >= 0) {
        state.draggingPin = hit;
        scannerCanvas.setPointerCapture(evt.pointerId);
      }
    });

    scannerCanvas.addEventListener("pointermove", (evt) => {
      if (state.draggingPin < 0) return;
      const pt = canvasCoords(evt);
      const pin = state.scannerPins[state.draggingPin];
      pin.x = Math.max(8, Math.min(scannerCanvas.width - 8, pt.x));
      pin.y = Math.max(8, Math.min(scannerCanvas.height - 8, pt.y));
      refreshScannedColorsAndDraw();
    });

    const endDrag = () => {
      state.draggingPin = -1;
    };
    scannerCanvas.addEventListener("pointerup", endDrag);
    scannerCanvas.addEventListener("pointercancel", endDrag);
  }

  /* ── Local Browser .3mf ZIP + filament_colour Parser (Zero libraries) ─── */
  async function inflateRawBytes(compressed) {
    if (typeof DecompressionStream === "undefined") {
      throw new Error("Browser lacks DecompressionStream for deflated .3mf entries");
    }
    const ds = new DecompressionStream("deflate-raw");
    const writer = ds.writable.getWriter();
    writer.write(compressed);
    writer.close();
    const chunks = [];
    const reader = ds.readable.getReader();
    let total = 0;
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      chunks.push(value);
      total += value.byteLength;
    }
    const out = new Uint8Array(total);
    let offset = 0;
    for (const ch of chunks) {
      out.set(ch, offset);
      offset += ch.byteLength;
    }
    return out;
  }

  async function readZipTextEntries(arrayBuffer) {
    const view = new DataView(arrayBuffer);
    const bytes = new Uint8Array(arrayBuffer);
    const len = bytes.length;

    // Locate End of Central Directory (0x06054b50)
    let eocd = -1;
    const minOff = Math.max(0, len - 65557);
    for (let i = len - 22; i >= minOff; i--) {
      if (view.getUint32(i, true) === 0x06054b50) {
        eocd = i;
        break;
      }
    }
    if (eocd < 0) throw new Error("Not a valid .3mf (ZIP) archive");

    const cdCount = view.getUint16(eocd + 10, true);
    let pos = view.getUint32(eocd + 16, true);
    const decoder = new TextDecoder("utf-8");
    const entries = new Map();

    for (let i = 0; i < cdCount; i++) {
      if (view.getUint32(pos, true) !== 0x02014b50) break;
      const method = view.getUint16(pos + 10, true);
      const compSize = view.getUint32(pos + 20, true);
      const nameLen = view.getUint16(pos + 28, true);
      const extraLen = view.getUint16(pos + 30, true);
      const commentLen = view.getUint16(pos + 32, true);
      const localHeaderOff = view.getUint32(pos + 42, true);
      const name = decoder.decode(bytes.subarray(pos + 46, pos + 46 + nameLen));
      pos += 46 + nameLen + extraLen + commentLen;

      const lower = name.toLowerCase();
      const interesting =
        lower.endsWith(".config") ||
        lower.endsWith(".ini") ||
        lower.endsWith(".model");
      if (!interesting) continue;

      const lhNameLen = view.getUint16(localHeaderOff + 26, true);
      const lhExtraLen = view.getUint16(localHeaderOff + 28, true);
      const dataStart = localHeaderOff + 30 + lhNameLen + lhExtraLen;
      const rawSlice = bytes.subarray(dataStart, dataStart + compSize);

      let plain;
      if (method === 0) {
        plain = rawSlice;
      } else if (method === 8) {
        plain = await inflateRawBytes(rawSlice);
      } else {
        continue;
      }
      entries.set(lower, { name, text: decoder.decode(plain) });
    }
    return entries;
  }

  function splitSlicerList(val) {
    if (Array.isArray(val)) return val.map((v) => String(v).trim());
    if (typeof val === "string") {
      const sep = val.includes(";") ? ";" : ",";
      return val.split(sep).map((s) => s.trim().replace(/^['"]|['"]$/g, "")).filter(Boolean);
    }
    return [];
  }

  async function parse3mfArrayBuffer(arrayBuffer, fileName) {
    const entries = await readZipTextEntries(arrayBuffer);
    const parser = new DOMParser();

    // Active extruders from model_settings.config
    const activeExtruders = new Set();
    for (const key of ["metadata/model_settings.config", "metadata/slic3r_pe_model.config"]) {
      const e = entries.get(key);
      if (!e) continue;
      const doc = parser.parseFromString(e.text, "application/xml");
      doc.querySelectorAll("metadata[key='extruder']").forEach((el) => {
        const n = parseInt(el.getAttribute("value") || "", 10);
        if (n > 0) activeExtruders.add(n);
      });
    }

    // 1. Metadata/slice_info.config
    const sliceInfo = entries.get("metadata/slice_info.config");
    if (sliceInfo) {
      const doc = parser.parseFromString(sliceInfo.text, "application/xml");
      const fils = [];
      let idx = 0;
      doc.querySelectorAll("filament").forEach((el) => {
        const hx = normalizeHex(el.getAttribute("color") || "");
        if (!hx) return;
        idx++;
        const ext = parseInt(el.getAttribute("id") || String(idx), 10) || idx;
        const usedG = el.getAttribute("used_g");
        const active = usedG === null || parseFloat(usedG) > 0;
        fils.push({
          hex: hx,
          extruder: ext,
          material: el.getAttribute("type") || "PLA",
          name: nearestOfficialSwatch(hx).swatch.name,
          usedGrams: usedG !== null ? parseFloat(usedG) : null,
          active
        });
      });
      if (fils.length) {
        return { fileName, source: sliceInfo.name, filaments: fils };
      }
    }

    // 2. Metadata/project_settings.config (JSON)
    const proj = entries.get("metadata/project_settings.config");
    if (proj) {
      try {
        const data = JSON.parse(proj.text);
        const rawColors = splitSlicerList(data.filament_colour || data.extruder_colour || data.filament_color);
        const rawTypes = splitSlicerList(data.filament_type);
        const rawNames = splitSlicerList(data.filament_settings_id);
        const fils = [];
        rawColors.forEach((col, idx) => {
          const hx = normalizeHex(col);
          if (!hx) return;
          const ext = idx + 1;
          fils.push({
            hex: hx,
            extruder: ext,
            material: rawTypes[idx] || "PLA",
            name: rawNames[idx] || nearestOfficialSwatch(hx).swatch.name,
            usedGrams: null,
            active: activeExtruders.size === 0 || activeExtruders.has(ext)
          });
        });
        if (fils.length) {
          return { fileName, source: proj.name, filaments: fils };
        }
      } catch (_) {
        /* fall through */
      }
    }

    // 3. PrusaSlicer INI
    for (const key of ["metadata/slic3r_pe.config", "metadata/prusaslicer.ini"]) {
      const ini = entries.get(key);
      if (!ini) continue;
      const kv = {};
      ini.text.split(/\r?\n/).forEach((line) => {
        const clean = line.replace(/^\s*;\s*/, "").trim();
        const m = /^([a-zA-Z0-9_]+)\s*=\s*(.+)$/.exec(clean);
        if (m) kv[m[1].toLowerCase()] = m[2].trim();
      });
      const rawColors = splitSlicerList(kv.filament_colour || kv.extruder_colour);
      const rawTypes = splitSlicerList(kv.filament_type);
      const fils = [];
      rawColors.forEach((col, idx) => {
        const hx = normalizeHex(col);
        if (!hx) return;
        const ext = idx + 1;
        fils.push({
          hex: hx,
          extruder: ext,
          material: rawTypes[idx] || "PLA",
          name: nearestOfficialSwatch(hx).swatch.name,
          usedGrams: null,
          active: activeExtruders.size === 0 || activeExtruders.has(ext)
        });
      });
      if (fils.length) {
        return { fileName, source: ini.name, filaments: fils };
      }
    }

    // 4. Standard 3MF Core XML materials
    for (const [lower, entry] of entries.entries()) {
      if (!lower.endsWith(".model")) continue;
      const doc = parser.parseFromString(entry.text, "application/xml");
      const seen = new Set();
      const fils = [];
      doc.querySelectorAll("base, color").forEach((el) => {
        const hx = normalizeHex(el.getAttribute("displaycolor") || el.getAttribute("color") || "");
        if (!hx || seen.has(hx)) return;
        seen.add(hx);
        fils.push({
          hex: hx,
          extruder: fils.length + 1,
          material: "PLA",
          name: el.getAttribute("name") || nearestOfficialSwatch(hx).swatch.name,
          usedGrams: null,
          active: true
        });
      });
      if (fils.length) {
        return { fileName, source: entry.name, filaments: fils };
      }
    }

    throw new Error("No filament_colour or 3MF material colors found inside archive");
  }

  // Pure JS minimal uncompressed ZIP builder (CRC32 + local & central directory) for Sample .3mf button
  function buildStoredZip(files) {
    const enc = new TextEncoder();
    const crcTable = new Uint32Array(256);
    for (let i = 0; i < 256; i++) {
      let c = i;
      for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
      crcTable[i] = c >>> 0;
    }
    const crc32 = (arr) => {
      let c = 0xffffffff;
      for (let i = 0; i < arr.length; i++) c = crcTable[(c ^ arr[i]) & 0xff] ^ (c >>> 8);
      return (c ^ 0xffffffff) >>> 0;
    };

    const localParts = [];
    const centralParts = [];
    let offset = 0;

    for (const f of files) {
      const nameBytes = enc.encode(f.name);
      const dataBytes = enc.encode(f.content);
      const crc = crc32(dataBytes);

      const lh = new ArrayBuffer(30 + nameBytes.length);
      const lv = new DataView(lh);
      lv.setUint32(0, 0x04034b50, true);
      lv.setUint16(4, 20, true);
      lv.setUint16(8, 0, true); // STORE
      lv.setUint32(14, crc, true);
      lv.setUint32(18, dataBytes.length, true);
      lv.setUint32(22, dataBytes.length, true);
      lv.setUint16(26, nameBytes.length, true);
      new Uint8Array(lh, 30).set(nameBytes);
      localParts.push(new Uint8Array(lh), dataBytes);

      const ch = new ArrayBuffer(46 + nameBytes.length);
      const cv = new DataView(ch);
      cv.setUint32(0, 0x02014b50, true);
      cv.setUint16(4, 20, true);
      cv.setUint16(6, 20, true);
      cv.setUint32(16, crc, true);
      cv.setUint32(20, dataBytes.length, true);
      cv.setUint32(24, dataBytes.length, true);
      cv.setUint16(28, nameBytes.length, true);
      cv.setUint32(42, offset, true);
      new Uint8Array(ch, 46).set(nameBytes);
      centralParts.push(new Uint8Array(ch));

      offset += 30 + nameBytes.length + dataBytes.length;
    }

    const cdSize = centralParts.reduce((a, b) => a + b.length, 0);
    const eocd = new ArrayBuffer(22);
    const ev = new DataView(eocd);
    ev.setUint32(0, 0x06054b50, true);
    ev.setUint16(8, files.length, true);
    ev.setUint16(10, files.length, true);
    ev.setUint32(12, cdSize, true);
    ev.setUint32(16, offset, true);

    const totalLen = offset + cdSize + 22;
    const out = new Uint8Array(totalLen);
    let cursor = 0;
    for (const part of [...localParts, ...centralParts, new Uint8Array(eocd)]) {
      out.set(part, cursor);
      cursor += part.length;
    }
    return out.buffer;
  }

  function render3mfResult(parsed) {
    const out = document.getElementById("threemf-output");
    out.hidden = false;
    const prof = getProfile();
    const activeFils = parsed.filaments.filter((f) => f.active);
    const modelColors = (activeFils.length ? activeFils : parsed.filaments).map((f) => ({
      hex: f.hex,
      name: f.name,
      material: f.material,
      extruder: f.extruder,
      usedGrams: f.usedGrams,
      lab: hexToLab(f.hex)
    }));
    const match = matchColorsToRack(modelColors, enrichSlots(state.slots), state.tolerance);
    const mapText = buildModelOrcaMap(parsed.fileName, match);

    const rowsHtml = match.assignments
      .map((a) => {
        const mc = a.modelColor;
        const grams = mc.usedGrams != null ? ` · ${mc.usedGrams.toFixed(1)}g` : "";
        const statusHtml = a.matched
          ? `<span class="match-pill is-matched">Mapped → ${escapeHtml(prof.slotLabel(a.slotIndex))} (${escapeHtml(state.slots[a.slotIndex].name)}, ΔE ${a.deltaE.toFixed(1)})</span>`
          : `<span class="match-pill is-swap">SWAP NEEDED · closest ${escapeHtml(nearestOfficialSwatch(mc.hex).swatch.name)}</span>`;

        return `
          <div class="threemf-row">
            <div class="filter-group">
              <span class="swatch-dot" style="background:${escapeHtml(mc.hex)}"></span>
              <strong>Ext #${mc.extruder}</strong>
              <span>${escapeHtml(mc.name)}</span>
              <span class="spool-hex">${escapeHtml(mc.hex)}${grams}</span>
            </div>
            ${statusHtml}
          </div>
        `;
      })
      .join("");

    out.innerHTML = `
      <div class="threemf-result-card">
        <div class="filter-toolbar">
          <div>
            <strong>${escapeHtml(parsed.fileName)}</strong>
            <div class="brand-sub">Parsed <code>${escapeHtml(parsed.source)}</code> · ${modelColors.length} active color${modelColors.length === 1 ? "" : "s"}</div>
          </div>
          <span class="swap-badge ${match.swapsNeeded === 0 ? "is-zero" : match.swapsNeeded === 1 ? "is-one" : "is-many"}">
            ${match.swapsNeeded === 0 ? "0 Swaps · Print Ready" : `${match.swapsNeeded} Swap${match.swapsNeeded === 1 ? "" : "s"} Needed`}
          </span>
        </div>
        <div class="threemf-rows">${rowsHtml}</div>
        <pre class="code-block">${escapeHtml(mapText)}</pre>
        <div class="filter-group">
          <button type="button" id="copy-3mf-map-btn" class="btn btn-sm btn-accent">Copy ${escapeHtml(prof.slicerName)} Map</button>
          <button type="button" id="load-3mf-rack-btn" class="btn btn-sm btn-primary">Load .3mf Colors into Rack</button>
        </div>
      </div>
    `;

    document.getElementById("copy-3mf-map-btn").addEventListener("click", () => {
      copyText(mapText, `Copied ${prof.slicerName} map for ${parsed.fileName}`);
    });
    document.getElementById("load-3mf-rack-btn").addEventListener("click", () => {
      modelColors.slice(0, state.slots.length).forEach((mc, idx) => {
        const near = nearestOfficialSwatch(mc.hex, COLOR_SWATCHES);
        state.slots[idx] = {
          name: mc.name || near.swatch.name,
          hex: mc.hex
        };
      });
      persistState();
      renderAll();
      showToast(`Loaded ${Math.min(modelColors.length, state.slots.length)} .3mf colors into rack`);
    });
  }

  async function handle3mfFile(file) {
    try {
      const buf = await file.arrayBuffer();
      const parsed = await parse3mfArrayBuffer(buf, file.name);
      state.last3mf = parsed;
      render3mfResult(parsed);
    } catch (err) {
      const out = document.getElementById("threemf-output");
      out.hidden = false;
      out.innerHTML = `<div class="overflow-warning">Could not parse .3mf: ${escapeHtml(err.message || err)}</div>`;
    }
  }

  /* ── Modal Helpers ─────────────────────────────────────────────────────── */
  function openModal(id) {
    document.getElementById(id).classList.add("is-open");
  }
  function closeModal(id) {
    document.getElementById(id).classList.remove("is-open");
  }

  /* ── Event Wiring ──────────────────────────────────────────────────────── */
  function bindEvents() {
    // Printer profile switcher
    document.getElementById("printer-profile-select").addEventListener("change", (e) => {
      const nextId = e.target.value;
      const prof = PRINTER_PROFILES[nextId];
      if (!prof) return;
      state.printerId = nextId;
      state.scannerMode = prof.defaultScannerMode;
      document.getElementById("scanner-mode-select").value = state.scannerMode;

      while (state.slots.length < prof.minSlots) {
        state.slots.push({ ...COLOR_SWATCHES[state.slots.length % COLOR_SWATCHES.length] });
      }
      if (state.slots.length > prof.maxSlots) {
        state.slots = state.slots.slice(0, prof.maxSlots);
      }
      state.selectedSlot = 0;
      persistState();
      renderAll();
    });

    // Quick Color Rack Presets
    document.getElementById("preset-u1-starter").addEventListener("click", () => {
      applyQuickRack("u1-starter", "Loaded U1 Starter Box (Black, Pearl White, Red, Yellow)");
    });
    document.getElementById("preset-vibrant").addEventListener("click", () => {
      applyQuickRack("vibrant", "Loaded Vibrant palette");
    });
    document.getElementById("preset-earth").addEventListener("click", () => {
      applyQuickRack("earth", "Loaded Earth & Nature palette");
    });

    function applyQuickRack(key, toastMsg) {
      const preset = QUICK_RACKS[key];
      const prof = getProfile();
      const targetLen = Math.max(prof.minSlots, Math.min(prof.maxSlots, Math.max(4, state.slots.length)));
      state.slots = Array.from({ length: targetLen }, (_, i) => ({
        ...preset[i % preset.length]
      }));
      state.selectedSlot = 0;
      persistState();
      renderAll();
      showToast(toastMsg);
    }

    // Add / Remove slots for expandable printers (AMS / ACE Pro / CFS)
    document.getElementById("add-slot-btn").addEventListener("click", () => {
      const prof = getProfile();
      if (prof.fixedSlots || state.slots.length >= prof.maxSlots) return;
      const nextSw = COLOR_SWATCHES[(state.slots.length + 5) % COLOR_SWATCHES.length];
      state.slots.push({ ...nextSw });
      state.selectedSlot = state.slots.length - 1;
      persistState();
      renderAll();
    });

    document.getElementById("remove-slot-btn").addEventListener("click", () => {
      const prof = getProfile();
      if (prof.fixedSlots || state.slots.length <= prof.minSlots) return;
      state.slots.pop();
      state.selectedSlot = Math.min(state.selectedSlot, state.slots.length - 1);
      persistState();
      renderAll();
    });

    // Copy Snapmaker Orca T1-T4 Map
    document.getElementById("copy-orca-map-btn").addEventListener("click", () => {
      copyText(buildRackOrcaMap(), `Copied ${getProfile().slicerName} rack map!`);
    });

    // Slot selection (delegated)
    document.getElementById("rack-slots-container").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-slot-index]");
      if (!btn) return;
      state.selectedSlot = Number(btn.dataset.slotIndex);
      renderRack();
    });

    // Color swatch click (delegated)
    document.getElementById("swatch-grid").addEventListener("click", (e) => {
      const chip = e.target.closest("[data-swatch-idx]");
      if (!chip) return;
      const sw = COLOR_SWATCHES[Number(chip.dataset.swatchIdx)];
      if (!sw) return;
      state.slots[state.selectedSlot] = { ...sw };
      persistState();
      renderAll();
    });

    // Inline custom hex picker
    const colorPicker = document.getElementById("custom-color-picker");
    const hexInput = document.getElementById("custom-hex-input");
    colorPicker.addEventListener("input", () => {
      hexInput.value = colorPicker.value.toUpperCase();
    });
    hexInput.addEventListener("input", () => {
      const norm = normalizeHex(hexInput.value);
      if (norm) colorPicker.value = norm;
    });
    document.getElementById("apply-custom-swatch-btn").addEventListener("click", () => {
      const norm = normalizeHex(hexInput.value) || colorPicker.value.toUpperCase();
      const nearestName = nearestOfficialSwatch(norm).swatch.name;
      state.slots[state.selectedSlot] = { name: nearestName, hex: norm };
      persistState();
      renderAll();
      showToast(`Assigned ${norm} to ${getProfile().slotLabel(state.selectedSlot)}`);
    });

    // Category tabs
    document.getElementById("category-tabs").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-cat]");
      if (!btn) return;
      state.activeCategory = btn.dataset.cat;
      state.visibleCount = PAGE_SIZE;
      renderAll();
    });

    // Color Mode filter pills (All Multicolor / Color Matters / Any Colors)
    document.querySelectorAll("[data-color-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.colorModeFilter = btn.dataset.colorMode;
        state.visibleCount = PAGE_SIZE;
        document.querySelectorAll("[data-color-mode]").forEach((b) => {
          b.classList.toggle("is-active", b === btn);
        });
        renderAll();
      });
    });

    // Swap filter pills
    document.querySelectorAll("[data-swap-filter]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.swapFilter = btn.dataset.swapFilter;
        state.visibleCount = PAGE_SIZE;
        document.querySelectorAll("[data-swap-filter]").forEach((b) => {
          b.classList.toggle("is-active", b === btn);
        });
        renderAll();
      });
    });

    // CIEDE2000 tolerance select
    document.getElementById("tolerance-select").addEventListener("change", (e) => {
      state.tolerance = Number(e.target.value);
      state.visibleCount = PAGE_SIZE;
      persistState();
      renderAll();
    });

    // Model card actions (Copy Map + Queue Toggle)
    document.getElementById("model-grid").addEventListener("click", (e) => {
      const copyBtn = e.target.closest("[data-copy-model]");
      if (copyBtn) {
        const model = state.models.find((m) => m.id === copyBtn.dataset.copyModel);
        if (!model) return;
        const match = matchModelToRack(model, enrichSlots(state.slots), state.tolerance);
        copyText(buildModelOrcaMap(model.title, match), `Copied ${getProfile().slicerName} map!`);
        return;
      }

      const qBtn = e.target.closest("[data-toggle-queue]");
      if (qBtn) {
        const id = qBtn.dataset.toggleQueue;
        const idx = state.queueIds.indexOf(id);
        if (idx >= 0) {
          state.queueIds.splice(idx, 1);
          showToast("Removed from Print Queue");
        } else {
          state.queueIds.push(id);
          showToast("Added to Swap-Minimizing Print Queue");
        }
        persistState();
        renderAll();
      }
    });

    // Header modal triggers
    document.getElementById("open-scanner-btn").addEventListener("click", () => {
      state.scannerMode = getProfile().defaultScannerMode;
      document.getElementById("scanner-mode-select").value = state.scannerMode;
      openModal("scanner-modal");
    });
    document.getElementById("open-3mf-btn").addEventListener("click", () => openModal("threemf-modal"));
    document.getElementById("open-queue-btn").addEventListener("click", () => {
      renderQueueModal();
      openModal("queue-modal");
    });

    // Close modals
    document.querySelectorAll("[data-close-modal]").forEach((btn) => {
      btn.addEventListener("click", () => closeModal(btn.dataset.closeModal));
    });
    document.querySelectorAll(".modal-backdrop").forEach((backdrop) => {
      backdrop.addEventListener("click", (e) => {
        if (e.target === backdrop) backdrop.classList.remove("is-open");
      });
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") {
        document.querySelectorAll(".modal-backdrop.is-open").forEach((el) => el.classList.remove("is-open"));
      }
    });

    // Scanner modal controls
    document.getElementById("scanner-mode-select").addEventListener("change", (e) => {
      state.scannerMode = e.target.value;
      if (scannerBaseImageData) autoDetectScannerPins();
    });
    document.getElementById("scanner-redetect-btn").addEventListener("click", autoDetectScannerPins);
    document.getElementById("scanner-demo-btn").addEventListener("click", renderDemoU1Photo);
    document.getElementById("scanner-file-input").addEventListener("change", (e) => {
      const file = e.target.files && e.target.files[0];
      if (!file) return;
      const url = URL.createObjectURL(file);
      const img = new Image();
      img.onload = () => {
        loadScannerImageSource(img);
        URL.revokeObjectURL(url);
      };
      img.src = url;
    });
    document.getElementById("apply-scanned-btn").addEventListener("click", () => {
      state.scannerPins.slice(0, state.slots.length).forEach((pin, i) => {
        const near = nearestOfficialSwatch(pin.hex, COLOR_SWATCHES);
        const snapOfficial = near.deltaE < 11.0;
        state.slots[i] = snapOfficial
          ? { ...near.swatch }
          : { name: near.swatch.name, hex: pin.hex };
      });
      persistState();
      closeModal("scanner-modal");
      renderAll();
      showToast(`Applied ${Math.min(state.scannerPins.length, state.slots.length)} scanned colors to rack!`);
    });
    setupScannerPointerEvents();

    // .3mf Dropzone & Sample
    const dropzone = document.getElementById("threemf-dropzone");
    ["dragenter", "dragover"].forEach((evtName) => {
      dropzone.addEventListener(evtName, (e) => {
        e.preventDefault();
        dropzone.classList.add("is-dragover");
      });
    });
    ["dragleave", "drop"].forEach((evtName) => {
      dropzone.addEventListener(evtName, (e) => {
        e.preventDefault();
        dropzone.classList.remove("is-dragover");
      });
    });
    dropzone.addEventListener("drop", (e) => {
      const file = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if (file) handle3mfFile(file);
    });
    document.getElementById("threemf-file-input").addEventListener("change", (e) => {
      const file = e.target.files && e.target.files[0];
      if (file) handle3mfFile(file);
    });
    document.getElementById("threemf-sample-btn").addEventListener("click", async () => {
      const sampleBuf = buildStoredZip([
        {
          name: "Metadata/project_settings.config",
          content: JSON.stringify({
            filament_colour: ["#080A0D", "#E2DEDB", "#E72F1D", "#2D9E59"],
            filament_settings_id: ["Black", "Pearl White", "Red", "Green"]
          })
        },
        {
          name: "Metadata/model_settings.config",
          content:
            '<config><object id="1"><metadata key="extruder" value="1"/><part id="2"><metadata key="extruder" value="2"/></part><part id="3"><metadata key="extruder" value="3"/></part><part id="4"><metadata key="extruder" value="4"/></part></object></config>'
        }
      ]);
      const parsed = await parse3mfArrayBuffer(sampleBuf, "Snapmaker-U1-Flexi-Sample.3mf");
      state.last3mf = parsed;
      render3mfResult(parsed);
    });

    // Queue Modal Actions
    document.getElementById("queue-modal-body").addEventListener("click", (e) => {
      const rem = e.target.closest("[data-remove-queue]");
      if (!rem) return;
      state.queueIds = state.queueIds.filter((id) => id !== rem.dataset.removeQueue);
      persistState();
      renderQueueModal();
      renderAll();
    });
    document.getElementById("clear-queue-btn").addEventListener("click", () => {
      state.queueIds = [];
      persistState();
      renderQueueModal();
      renderAll();
      showToast("Cleared print queue");
    });
    document.getElementById("copy-queue-plan-btn").addEventListener("click", () => {
      const plan = buildQueuePlanText();
      if (!plan) {
        showToast("Queue is empty");
        return;
      }
      copyText(plan, "Copied swap-minimizing print plan!");
    });
  }

  /* ── Catalog Bootstrap ─────────────────────────────────────────────────── */
  async function loadCatalog() {
    try {
      const resp = await fetch("./data/catalog.json", { cache: "no-cache" });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const data = await resp.json();
      state.catalog = data;
      state.models = (data.models || []).map((m) => ({
        ...m,
        colors: (m.colors || []).map((c) => ({
          ...c,
          hex: normalizeHex(c.hex) || "#8C9099",
          lab: hexToLab(c.hex)
        }))
      }));

      const activeSources = (data.sources || []).filter((s) => s.active).map((s) => s.name).join(", ");
      const updated = data.generatedAt ? new Date(data.generatedAt).toUTCString() : "today";
      const specCount = state.models.filter((m) => m.colorMode !== "any").length;
      const anyCount = state.models.length - specCount;
      document.getElementById("footer-meta").textContent =
        `SpoolMatch · ${state.models.length} popular multicolor models (${specCount} Color Matters · ${anyCount} Any Colors · ${activeSources || "Printables"}) · Last polled ${updated}`;
    } catch (err) {
      document.getElementById("model-grid").innerHTML = `
        <div class="empty-state" style="grid-column: 1 / -1;">
          <strong>Catalog data could not be loaded (${escapeHtml(err.message)}).</strong>
          <p class="brand-sub" style="margin-top:0.4rem;">Serve <code>web/</code> over HTTP or GitHub Pages so <code>./data/catalog.json</code> can be fetched.</p>
        </div>
      `;
    }
    renderAll();
  }

  /* ── Init ──────────────────────────────────────────────────────────────── */
  hydrateState();
  document.getElementById("tolerance-select").value = String(state.tolerance);
  bindEvents();
  renderRack();
  loadCatalog();
})();
