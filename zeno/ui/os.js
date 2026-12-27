(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const TOKEN = document.querySelector('meta[name="zeno-token"]')?.content || '';
  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text !== undefined && text !== null) n.textContent = String(text);
    return n;
  };
  let toastTimer = null;
  let toastUndoFn = null;
  function toast(msg, undoFn = null) {
    const t = $('os-toast'), tx = $('os-toast-text'), ub = $('os-toast-undo');
    if (!t) return;
    if (tx) tx.textContent = String(msg || '');
    else t.textContent = String(msg || '');
    toastUndoFn = typeof undoFn === 'function' ? undoFn : null;
    if (ub) ub.hidden = !toastUndoFn;
    t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { t.hidden = true; toastUndoFn = null; if (ub) ub.hidden = true; }, undoFn ? 6500 : 2800);
  }
  $('os-toast-undo')?.addEventListener('click', async () => {
    const fn = toastUndoFn;
    toastUndoFn = null;
    if ($('os-toast')) $('os-toast').hidden = true;
    if (fn) { try { await fn(); } catch (err) { toast(err.message); } }
  });
  async function api(path, body, timeoutMs = 45000) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      const opts = {
        method: body === undefined ? 'GET' : 'POST',
        headers: { 'X-Zeno-Token': TOKEN },
        signal: ctrl.signal,
      };
      if (body !== undefined) {
        opts.headers['Content-Type'] = 'application/json';
        opts.body = JSON.stringify(body);
      }
      const res = await fetch(path, opts);
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.error || `Request failed (${res.status})`);
      return data;
    } finally {
      clearTimeout(timer);
    }
  }
  /* Auto Barge-In: cut audio immediately when user speaks, sends, or hits Esc */
  function stopSpeechSilent() {
    fetch('/api/speech/stop', {
      method: 'POST',
      headers: { 'X-Zeno-Token': TOKEN, 'Content-Type': 'application/json' },
      body: '{}',
    }).catch(() => {});
  }
  document.addEventListener('keydown', ev => {
    if (ev.key === 'Escape' && !document.querySelector('dialog[open]')) {
      if ($('agent-modal-backdrop') && !$('agent-modal-backdrop').hidden) $('agent-modal-backdrop').hidden = true;
      else if ($('bot-modal-backdrop') && !$('bot-modal-backdrop').hidden) $('bot-modal-backdrop').hidden = true;
      else if (!$('app-drawer-backdrop').hidden) closeDrawer();
      else if ($('sched-modal-backdrop') && !$('sched-modal-backdrop').hidden) $('sched-modal-backdrop').hidden = true;
      else stopSpeechSilent();
    }
  });

  /* ── Specialist Heads (3D Multi-Sphere Constellation) ────────────────── */
  const HEADS = [
    { id: 'zeno',      agentId: 'operator',   name: 'ZENO',      role: 'Chief of Staff',    rgb: [44, 186, 212],  hex: '#2cbad4', cues: [], agentIds: ['operator', 'critic', 'evolver', 'guardian', 'memory'] },
    { id: 'marketing', agentId: 'marketer',   name: 'MARKETING', role: 'Growth & Content',  rgb: [148, 120, 210], hex: '#9478d2', cues: ['market', 'instagram', 'reel', 'post', 'ad', 'brand', 'content', 'seo', 'campaign', 'copy'], agentIds: ['marketer', 'creator'] },
    { id: 'trading',   agentId: 'trader',     name: 'TRADING',   role: 'Risk & Markets',    rgb: [212, 158, 92],  hex: '#d49e5c', cues: ['trade', 'stock', 'crypto', 'position', 'risk', 'journal', 'market', 'chart', 'profit', 'loss'], agentIds: ['trader'] },
    { id: 'research',  agentId: 'researcher', name: 'RESEARCH',  role: 'Analyst & Intel',   rgb: [82, 168, 212],  hex: '#52a8d4', cues: ['research', 'analyze', 'compare', 'competitor', 'study', 'data', 'report', 'inspect', 'brief'], agentIds: ['researcher', 'architect'] },
    { id: 'sales',     agentId: 'sales',      name: 'SALES',     role: 'Leads & Outreach',  rgb: [208, 112, 148], hex: '#d07094', cues: ['sale', 'lead', 'deal', 'client', 'quote', 'invoice', 'email', 'followup', 'customer', 'crm'], agentIds: ['sales'] },
    { id: 'ops',       agentId: 'operator',   name: 'OPS & PA',  role: 'Calls & Workflows', rgb: [74, 188, 174],  hex: '#4abcae', cues: ['call', 'phone', 'flow', 'schedule', 'automate', 'reminder', 'ops', 'meeting', 'calendar'], agentIds: ['operator', 'builder', 'school'] },
  ];
  const DEPT_COLOR = {
    executive: '#3dff9a', central: '#3dff9a', growth: '#b08dff', content: '#c8a2ff',
    trading: '#ffbe6b', research: '#5cc8ff', software: '#5cc8ff', ops: '#55ead4', school: '#ff9ec2',
  };
  let botCache = { total: 0, running: 0, done: 0, by_agent: {}, bots: [], presets: {} };
  let agentListCache = [];
  let customCache = { custom_agents: [], templates: [], colors: ['#3dff9a', '#5cc8ff', '#b08dff', '#ffbe6b', '#ff7ea8', '#55ead4'] };
  const BASE_HEAD_COUNT = HEADS.length;
  function syncCustomHeads() {
    const curId = HEADS[activeHeadIdx]?.id || 'zeno';
    HEADS.splice(BASE_HEAD_COUNT);
    for (const ca of customCache.custom_agents || []) {
      if (ca.show_orb === false || ca.enabled === false) continue;
      HEADS.push({
        id: ca.id,
        agentId: ca.id,
        name: String(ca.name || 'AGENT').toUpperCase().slice(0, 14),
        role: ca.role || ca.department || 'Custom',
        rgb: Array.isArray(ca.rgb) && ca.rgb.length === 3 ? ca.rgb : [92, 200, 255],
        hex: ca.color || '#5cc8ff',
        cues: Array.isArray(ca.cues) ? ca.cues : [],
        agentIds: [ca.id],
        custom: true,
      });
    }
    const found = HEADS.findIndex(h => h.id === curId);
    activeHeadIdx = found >= 0 ? found : 0;
    selectHead(activeHeadIdx);
  }
  const workers = () => [...(botCache.starters || []), ...(botCache.bots || [])];
  const workerCount = id => workers().filter(b => b.agent_id === id).length;
  function headBotCount(h) {
    return (h.agentIds || []).reduce((acc, aid) => acc + workerCount(aid), 0);
  }
  function updateBotBadges() {
    const total = workers().length;
    const nb = $('nav-bots-badge');
    if (nb) { nb.hidden = total === 0; nb.textContent = String(total); }
    if ($('hud-bots-count')) $('hud-bots-count').textContent = String(total);
    if ($('team-stat-bots')) $('team-stat-bots').textContent = String(total);
    if ($('team-stat-run')) $('team-stat-run').textContent = String(workers().filter(b => b.status === 'running').length);
    if ($('team-stat-done')) $('team-stat-done').textContent = String(workers().reduce((a, b) => a + Number(b.runs_count || 0), 0));
    const tag = $('orb-bot-tag');
    const curBots = headBotCount(HEADS[activeHeadIdx] || HEADS[0]);
    if (tag) { tag.hidden = curBots === 0; tag.textContent = `${curBots} BOT${curBots === 1 ? '' : 'S'}`; }
  }
  let activeHeadIdx = 0;
  let renderHeads = () => {};
  /* Live Audio Reactivity State (time-synced 25ms WAV envelope + live mic RMS + direct Web Audio preview) */
  const audioReact = {
    phase: 'idle',
    level: 0,
    speechLevel: 0,
    previewLevel: 0,
    previewAnalyser: null,
    previewBins: null,
    previewActive: false,
    env: [],
    envFrameMs: 25,
    envAnchorMs: 0,
    envSentenceStart: 0,
    envSeq: -1,
    awake: false,
    energy: 0,
    manualBusy: false,
    eqVals: [0, 0, 0, 0, 0, 0, 0],
    lvVals: [0, 0, 0, 0, 0],
  };
  function sampleSpeechEnv() {
    if (!audioReact.env || !audioReact.env.length) return audioReact.speechLevel;
    const pos = (performance.now() - audioReact.envAnchorMs) / audioReact.envFrameMs;
    if (pos < 0) return audioReact.env[0] || 0;
    const i0 = Math.floor(pos);
    if (i0 >= audioReact.env.length) return 0;
    const v0 = audioReact.env[i0] || 0;
    const v1 = i0 + 1 < audioReact.env.length ? (audioReact.env[i0 + 1] || 0) : 0;
    const frac = pos - i0;
    return v0 + (v1 - v0) * frac;
  }

  function selectHead(idx) {
    activeHeadIdx = (idx + HEADS.length) % HEADS.length;
    const h = HEADS[activeHeadIdx];
    if ($('orb-active-name')) { $('orb-active-name').textContent = h.name; $('orb-active-name').style.color = h.hex; }
    $('orb-role').textContent = h.role;
    const picker = $('orb-picker');
    picker.replaceChildren(...HEADS.map((head, i) => new Option(head.name + ' · ' + head.role, String(i))));
    picker.value = String(activeHeadIdx);
    picker.title = 'Choose a specialist for your next bot';
    $('home-add-bot').title = 'Create a worker bot for ' + h.name;
    $('orb-stage').style.setProperty('--head', h.hex);
    updateBotBadges(); renderHeads();
  }
  $('home-add-agent').addEventListener('click', () => openAgentModal());
  $('home-add-bot').addEventListener('click', () => openBotModal(HEADS[activeHeadIdx].agentId));
  $('orb-picker').addEventListener('change', ev => selectHead(Number(ev.target.value)));
  $('orb-prev')?.addEventListener('click', () => selectHead(activeHeadIdx - 1));
  $('orb-next')?.addEventListener('click', () => selectHead(activeHeadIdx + 1));

  /* ── App Integration Metadata ───────────────────────────────────────── */
  // Use the same setup instructions and field definitions in both dashboards.
  const APP_CATALOG = {
    gmail: ['Gmail', 'Messaging', '#ff9085', 'M3 6h18v13H3z M3 6l9 7 9-7'],
    discord: ['Discord', 'Messaging', '#98a7ff', 'M3 4h18v13H9l-6 4z M7 10h2m2 0h2m2 0h2'],
    instagram: ['Instagram', 'Social', '#ff87b6', 'M8 3h8q5 0 5 5v8q0 5-5 5H8q-5 0-5-5V8q0-5 5-5z M16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0 M17 7h.2'],
    woocommerce: ['WooCommerce', 'Commerce', '#c29bff', 'M2 4h3l3 12h11l2-8H6 M10 20h.1M18 20h.1'],
    spotify: ['Spotify', 'Media', '#62ed9a', 'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0 M6 9q6-2 12 1M7 12q5-1.5 10 1M8 15q4-1 8 1'],
    smart_home: ['Home Assistant', 'Smart home', '#68ceff', 'M2 11l10-9 10 9M5 9v12h14V9M12 21v-7l4-3m-4 3-4-3'],
    broker: ['Alpaca', 'Paper trading', '#ffcf69', 'M3 3v17h18M6 15l5-6 4 3 6-7M16 5h5v5'],
    tuya: ['Tuya LAN', 'Smart home', '#ffaf70', 'M9 17h6c0-4 4-4 4-9a7 7 0 0 0-14 0c0 5 4 5 4 9zM10 21h4'],
    android: ['Android USB', 'Devices', '#69efcb', 'M7 2h10a1 1 0 0 1 1 1v18a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1M10 18h4'],
  };
  function actionButton(label, fn, cls = 'os-btn') {
    const b = el('button', cls, label);
    b.type = 'button';
    b.addEventListener('click', fn);
    return b;
  }
  function guideLink(label, href) {
    const a = el('a', 'guide-link', label + ' ↗');
    a.href = href; a.target = '_blank'; a.rel = 'noopener noreferrer';
    return a;
  }
  function confirmChange(message, label) {
    const dialog = el('dialog', 'confirm-change');
    return new Promise(resolve => {
      const buttons = el('div', 'os-actions');
      buttons.append(actionButton('Cancel', () => dialog.close()),
        actionButton(label, () => dialog.close('yes'), 'os-btn os-btn-danger'));
      dialog.append(el('p', '', message), buttons);
      dialog.addEventListener('close', () => { dialog.remove(); resolve(dialog.returnValue === 'yes'); });
      document.body.append(dialog);
      dialog.showModal();
    });
  }
  const NODE_META = {
    trigger:      { label: 'Trigger',   icon: '⚡' },
    command:      { label: 'Command',   icon: '>' },
    if_contains:  { label: 'Condition', icon: '?' },
    http_request: { label: 'Webhook',   icon: '⇄' },
    email:        { label: 'Email',     icon: '@' },
    note:         { label: 'Note',      icon: '¶' },
  };

  /* ── 3D Organic Morphing Multi-Sphere Renderer ──────────────────────── */
  (() => {
    const canvas = $('os-orb');
    const ctx = canvas?.getContext('2d');
    if (!ctx) return;
    const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
    const tau = Math.PI * 2;
    const stage = $('orb-stage'), targets = $('orb-targets');
    let positions = [], hovered = -1, pointerX = 0, pointerY = 0;
    let leanX = 0, leanY = 0, pulse = 0, previous = -1;
    let scheduled = false, lastTime = 0, dirtyScene = true;
    // Integrate speed, never multiply an old timestamp by a new voice level.
    let rotation = 0, velocity = .24, twist = .09, breath = 0, colorMix = 1;
    const ease = (ms, duration) => 1 - Math.exp(-ms / duration);
    function redraw() {
      dirtyScene = true;
      if (!scheduled) { scheduled = true; requestAnimationFrame(frame); }
    }
    const eqBars = Array.from(document.querySelectorAll('#orb-eq span'));
    const lvBars = Array.from(document.querySelectorAll('#cmd-level-wrap span'));
    let t = 0;
    let w = 720, h = 480;

    function resize() {
      const box = canvas.getBoundingClientRect();
      if (!box.width || !box.height) return;
      const dpr = Math.min(devicePixelRatio || 1, 2);
      w = Math.round(box.width); h = Math.round(box.height);
      canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      layoutHeads();
    }
    // Project the five surrounding specialists onto two arcs. Extra agents
    // rotate into this view through the same keyboard-accessible switcher.
    function layoutHeads() {
      const narrow = w < 550;
      stage.classList.toggle('tight', h < 518);
      const usable = Math.max(148, h - (narrow ? 90 : 96));
      const cy = usable / 2 + 4;
      const radius = Math.min(usable * .369, w * (narrow ? .221 : .206), 255);
      const labelSpace = h < 518 ? 32 : 59;
      const small = Math.max(5, Math.min(usable * .092, (usable * .325 - labelSpace) / 2, w * .049, 55));
      const outer = Math.min(w * .367, radius * 2.5 + 72);
      const satellites = HEADS.map((_, i) => i).filter(i => i !== activeHeadIdx);
      // Keep the main assistant and custom specialists reachable together.
      if (satellites.length > 5) {
        const extra = satellites.splice(BASE_HEAD_COUNT - (activeHeadIdx < BASE_HEAD_COUNT ? 1 : 0));
        if (extra.length) satellites.splice(4, 1, extra.at(-1));
      }
      positions = [{i:activeHeadIdx, x:w/2, y:cy, r:radius}];
      const focus = document.activeElement?.dataset.orbId;
      targets.replaceChildren();
      satellites.slice(0,5).forEach((i, slot) => {
        const left = slot < 3, row = left ? slot - 1 : (slot - 3) * 2 - 1;
        const x = w / 2 + (left ? -1 : 1) * (outer - Math.abs(row) * (narrow ? 0 : outer * .144));
        const y = cy + row * usable * .325 - (narrow || h < 518 ? 6 : 12);
        positions.push({i,x,y,r:small});
        const head = HEADS[i];
        const hit = actionButton('', () => selectHead(i), 'orb-target');
        hit.dataset.orbId = head.id; hit.style.setProperty('--orb',head.hex);
        hit.style.left = x + 'px'; hit.style.top = y + 'px';
        hit.style.setProperty('--size', small + 'px');
        hit.title = head.role;
        hit.setAttribute('aria-label', 'Focus ' + head.name + ', ' + head.role);
        hit.append(el('span','orb-label', head.name), el('small','',head.role));
        hit.addEventListener('pointerenter', () => { hovered = i; redraw(); });
        hit.addEventListener('pointerleave', () => { hovered = -1; redraw(); });
        targets.append(hit);
        if (focus === head.id) hit.focus({preventScroll:true});
      });
      const actions = stage.querySelector('.orb-focus-actions');
      actions.style.left = (w/2 + outer) + 'px';
      actions.style.top = (cy - 6) + 'px';
      redraw();
    }
    renderHeads = () => {
      if (previous !== activeHeadIdx) pulse = reduced ? 0 : 1;
      previous = activeHeadIdx; hovered = -1;
      layoutHeads();
    };
    stage.addEventListener('pointermove', ev => {
      if (reduced) return;
      const box = canvas.getBoundingClientRect();
      pointerX = (ev.clientX - box.left) / w - .5;
      pointerY = (ev.clientY - box.top) / h - .5;
    });
    stage.addEventListener('pointerleave', () => { pointerX = pointerY = 0; });
    canvas.addEventListener('click', ev => {
      const p = positions[0];
      if (!reduced && p && Math.hypot(ev.offsetX - p.x, ev.offsetY - p.y) < p.r * 1.18) { pulse = 1; redraw(); }
    });
    function glow(x, y, r, rgb, strength) {
      const g = ctx.createRadialGradient(x,y,0,x,y,r);
      g.addColorStop(0, 'rgba(' + rgb + ',' + strength + ')');
      g.addColorStop(.48, 'rgba(' + rgb + ',' + strength * .32 + ')');
      g.addColorStop(1, 'rgba(' + rgb + ',0)');
      ctx.fillStyle = g; ctx.fillRect(x-r,y-r,2*r,2*r);
    }
    // Authentic ZenO silk-strata + meridian + stardust + precision dial engine (from presence.js)
    const smallCPU = (navigator.hardwareConcurrency || 4) <= 4;
    const segments = smallCPU ? 112 : 148;
    const ringPath = Array.from({ length: segments + 1 }, (_, i) => {
      const a = tau * i / segments;
      return { a, cos: Math.cos(a), sin: Math.sin(a) };
    });
    const satPath = Array.from({ length: 65 }, (_, i) => {
      const a = tau * i / 64;
      return { a, cos: Math.cos(a), sin: Math.sin(a) };
    });
    function cloud(count) {
      const golden = Math.PI * (3 - Math.sqrt(5));
      return Array.from({ length: count }, (_, i) => {
        const y = 1 - 2 * (i + .5) / count, r = Math.sqrt(1 - y * y);
        const seed = ((i * 71) % 193) / 193;
        return { x: r * Math.cos(i * golden), y, z: r * Math.sin(i * golden),
                 seed, r: i % 5 === 0 ? .38 + .62 * seed : .88 + .22 * seed };
      });
    }
    const coreGrains = cloud(smallCPU ? 1400 : 2200);
    const satGrains = cloud(180);
    const grainBuckets = Array.from({ length: 8 }, () => []);
    const bgStars = Array.from({ length: 240 }, (_, i) => ({
      x: ((i * 137) % 311) / 311, y: ((i * 59) % 307) / 307,
      phase: i * 2.3999632, size: .38 + ((i * 97) % 89) / 100
    }));
    const stateThemes = {
      idle:     { edge: [44, 186, 212],  shade: [26, 78, 178],  accent: [126, 98, 198], speed: .28, twist: .09 },
      ready:    { edge: [44, 186, 212],  shade: [26, 78, 178],  accent: [126, 98, 198], speed: .28, twist: .09 },
      listening:{ edge: [56, 198, 170],  shade: [22, 118, 178], accent: [96, 148, 214], speed: .42, twist: .18 },
      thinking: { edge: [138, 128, 216], shade: [62, 82, 186],  accent: [166, 120, 212],speed: .95, twist: .46 },
      speaking: { edge: [76, 206, 224],  shade: [52, 98, 196],  accent: [136, 116, 210],speed: .54, twist: .24 },
    };
    const coreHighlight = [194, 232, 244];
    const curEdge = [44, 186, 212], curShade = [26, 78, 178], curAccent = [126, 98, 198];
    const cClamp = v => Math.max(0, Math.min(1, v));
    const lift = v => Math.min(255, Math.round(v * 1.055));
    const cRgba = (c, a) => 'rgba(' + c.map(lift).join(',') + ',' + cClamp(a) + ')';
    const cArc = (r, start, len, c, a, lw) => {
      ctx.beginPath(); ctx.arc(0, 0, r, start, start + len);
      ctx.strokeStyle = cRgba(c, a); ctx.lineWidth = lw; ctx.stroke();
    };
    function bloom(x, y, r, color, alpha) {
      const fill = ctx.createRadialGradient(x, y, 0, x, y, r);
      fill.addColorStop(0, cRgba(color, alpha));
      fill.addColorStop(.24, cRgba(color, alpha * .42));
      fill.addColorStop(.58, cRgba(color, alpha * .11));
      fill.addColorStop(1, cRgba(color, 0));
      ctx.fillStyle = fill;
      ctx.fillRect(x - r, y - r, 2 * r, 2 * r);
    }
    function silkCorona(r, eCol, sCol, aCol, rot, energy, twistAmt, rows, pathArr) {
      const strength = ctx.globalAlpha;
      const tt = rot * 1.38;
      const tint = ctx.createLinearGradient(-r * .8, -r * .68, r * .72, r * .86);
      tint.addColorStop(0, cRgba(coreHighlight, .82));
      tint.addColorStop(.20, cRgba(eCol, .92));
      tint.addColorStop(.52, cRgba(sCol, .84));
      tint.addColorStop(.78, cRgba(aCol, .84));
      tint.addColorStop(1, cRgba(eCol, .90));
      ctx.strokeStyle = tint;
      const pxN = leanX * 1.4, pyN = leanY * 1.4;
      const field = pathArr.map(({ a, cos, sin }) => {
        const drift = .062 * Math.sin(3 * a + tt) + .042 * Math.sin(5 * a - tt * .68 + pyN * .2);
        const ridge = Math.sin(a * 2 - tt * .66 + pxN * .25);
        const crest = .044 * Math.cos(a * 7 + tt * 1.15) + .016 * Math.cos(a * 13 - tt);
        return { cos, sin, drift, ridge, crest, phase: 4 * a + tt + drift * 6.5 };
      });
      for (let i = 0; i < rows; i++) {
        const u = i / (rows - 1), k = u * 2 - 1;
        const density = Math.pow(Math.abs(k), 3.6);
        ctx.globalAlpha = strength * (.036 + .092 * density) * (1 + energy * .38);
        ctx.lineWidth = r * (.0032 + .0026 * density);
        ctx.beginPath();
        for (let j = 0; j < field.length; j++) {
          const f = field[j];
          const fold = Math.sin(f.phase + k * 3.8 + f.ridge * 2.2 + twistAmt);
          const d = .775 + .168 * k + f.drift * (1 - k * .5) + fold * (.076 + .042 * energy)
            + f.crest * (.48 + energy * .7) + .068 * f.ridge * k + .018 * Math.sin(f.phase * 3 - k * 6);
          if (!j) ctx.moveTo(r * f.cos * d, r * f.sin * d);
          else ctx.lineTo(r * f.cos * d, r * f.sin * d);
        }
        ctx.closePath();
        ctx.stroke();
        if (i % 6 === 0) {
          ctx.globalAlpha = strength * .022;
          ctx.lineWidth = r * .04;
          ctx.stroke();
        }
      }
      ctx.globalAlpha = 1;
      for (let i = 0; i < 3; i++) {
        const a = tt * .38 + i * tau / 3;
        bloom(Math.cos(a) * r * .78, Math.sin(a) * r * .78, r * .46, i === 1 ? sCol : eCol, strength * .22);
      }
    }
    function silkMeridians(r, eCol, sCol, rot, energy, twistAmt, count, pathArr) {
      const turn = rot * 1.32;
      const pitch = .44 * Math.sin(turn * .68) + leanY * .45;
      const cp = Math.cos(pitch), sp = Math.sin(pitch);
      const spec = ctx.createLinearGradient(-r, -r * .25, r, r * .38);
      [eCol, coreHighlight, eCol, sCol, eCol, coreHighlight].forEach((c, i) => spec.addColorStop(i / 5, cRgba(c, .9)));
      ctx.save();
      ctx.rotate(-.44 + .16 * Math.sin(turn * .72) + leanX * .22);
      ctx.strokeStyle = spec;
      const amp = .25 + energy * .11 + twistAmt * .08;
      for (let i = 0; i < count; i++) {
        const v = i / (count - 1), angle = (v - .5) * Math.PI;
        const y = Math.sin(angle), ring = Math.cos(angle);
        const drift = turn + v * 5;
        ctx.beginPath();
        for (let j = 0; j < pathArr.length; j++) {
          const { a, cos, sin } = pathArr[j];
          const f = Math.sin(a * 2 + drift) + .41 * Math.sin(a * 3 - turn * 1.35 + v * 8);
          const phi = angle + amp * ring * f + .058 * Math.sin(a * 5 + turn * 2 + y * 6) * ring;
          const rad = (.91 + .055 * Math.cos(a * 3 - turn + v * 9) + .03 * Math.sin(a * 6 + drift)) * r;
          const horiz = Math.cos(phi) * rad;
          const px = cos * horiz, pz = sin * horiz;
          const py = Math.sin(phi) * rad * cp + pz * sp;
          if (!j) ctx.moveTo(px, py); else ctx.lineTo(px, py);
        }
        const ridge = Math.pow(.5 + .5 * Math.sin(29 * v + turn * 1.15), 6);
        ctx.globalAlpha = (.062 + ridge * .28 + energy * .045) * (.44 + .56 * ring);
        ctx.lineWidth = i % 9 === 0 ? 1.15 : .58;
        ctx.stroke();
      }
      ctx.restore();
    }
    function stardustShell(r, eCol, rot, energy, grains, scaleAlpha) {
      const yawCos = Math.cos(rot), yawSin = Math.sin(rot);
      const pitch = .28 + Math.sin(rot * .7) * .2 + leanY * .32;
      const cp = Math.cos(pitch), sp = Math.sin(pitch);
      for (const b of grainBuckets) b.length = 0;
      for (let i = 0; i < grains.length; i++) {
        const g = grains[i];
        const x = g.x * yawCos - g.z * yawSin;
        const z = g.x * yawSin + g.z * yawCos;
        const y = g.y * cp - z * sp, depth = z * cp + g.y * sp;
        const ripple = Math.sin(4.2 * x + 3.5 * depth - rot * 1.8) * Math.cos(4.2 * y + rot * 2.4);
        const dist = r * (g.r + ripple * (.048 + energy * .085));
        const front = cClamp((depth + 1) * .5);
        const shine = cClamp(front * .46 + g.seed * .28 + .12 * (ripple + 1));
        const size = .28 + shine * .72 + (g.seed > .97 ? .65 : 0);
        const lvl = Math.min(3, Math.floor(shine * 4));
        grainBuckets[lvl + (g.seed > .76 ? 4 : 0)].push(x * dist, y * dist, size);
      }
      for (let j = 0; j < grainBuckets.length; j++) {
        const pts = grainBuckets[j];
        if (!pts.length) continue;
        ctx.beginPath();
        for (let k = 0; k < pts.length; k += 3) ctx.rect(pts[k], pts[k + 1], pts[k + 2], pts[k + 2]);
        ctx.fillStyle = cRgba(j < 4 ? eCol : coreHighlight, (.06 + (j % 4) * .13 + energy * .08) * scaleAlpha);
        ctx.fill();
      }
    }
    function calibrationDial(r, eCol, rot, energy, state) {
      ctx.save();
      const dt = rot * .32;
      for (let k = 0; k < 4; k++) {
        const a = k * tau / 4;
        cArc(r * 1.18, a - .56, 1.12, eCol, .16, .7);
        cArc(r * 1.23, a + dt, .26, eCol, .42, 1.1);
        cArc(r * 1.23, a + dt, .018, coreHighlight, .78, 2.8);
      }
      for (let i = 0; i < 180; i++) {
        const a = i * tau / 180;
        const peak = energy * (.45 + .55 * Math.cos(a * 14 - t * 6)) * 6;
        const long = i % 15 === 0;
        const len = long ? 7 : i % 3 === 0 ? 3.5 : 1.8;
        ctx.fillStyle = cRgba(eCol, (long ? .52 : i % 3 === 0 ? .28 : .13) + peak * .035);
        ctx.fillRect(-.5, r * 1.14, 1, len + peak);
        ctx.rotate(tau / 180);
      }
      if (state === 'listening' || state === 'speaking') {
        const dir = state === 'listening' ? -1 : 1;
        const center = Math.PI * .5;
        for (let i = 0; i < 25; i++) {
          const off = (i - 12) / 12;
          const a = center + off * .52;
          const harm = .58 + .42 * Math.sin(t * 6.5 + i * .58);
          const meter = (1 - off * off) * energy * harm * (.66 + .34 * Math.cos(i * .8 - t * dir * 8));
          ctx.beginPath();
          ctx.moveTo(Math.cos(a) * r * 1.268, Math.sin(a) * r * 1.268);
          const span = r * (1.275 + meter * .085);
          ctx.lineTo(Math.cos(a) * span, Math.sin(a) * span);
          ctx.strokeStyle = cRgba(eCol, .16 + meter * .55);
          ctx.lineWidth = 1.1;
          ctx.stroke();
        }
      }
      if (state === 'thinking') {
        for (let i = 0; i < 14; i++) cArc(r * 1.09, rot * 2.8 - i * .048, .048, coreHighlight, .48 - i * .034, 1.8);
      }
      ctx.restore();
    }
    function drawSatelliteOrb(pos, state) {
      const head = HEADS[pos.i], hover = hovered === pos.i;
      const eCol = head.rgb;
      const sCol = [Math.round(eCol[0] * .45 + 22), Math.round(eCol[1] * .48 + 30), Math.round(eCol[2] * .62 + 54)];
      pos.focus = (pos.focus || 0) + (Number(hover) - (pos.focus || 0)) * colorMix;
      const R = pos.r * (1 + .065 * pos.focus);
      const rot = t * .68 + pos.i * 1.9;
      ctx.save();
      ctx.translate(pos.x, pos.y);
      ctx.globalCompositeOperation = 'lighter';
      ctx.globalAlpha = .52 + .30 * pos.focus;
      bloom(0, 0, R * 1.55, eCol, .16);
      const rim = ctx.createRadialGradient(0, 0, 0, 0, 0, R * 1.08);
      rim.addColorStop(0, cRgba(sCol, .03));
      rim.addColorStop(.78, cRgba(eCol, .09));
      rim.addColorStop(1, cRgba(eCol, 0));
      ctx.fillStyle = rim;
      ctx.fillRect(-R * 1.1, -R * 1.1, R * 2.2, R * 2.2);
      silkCorona(R, eCol, sCol, eCol, rot, .12 * pos.focus, .06, 12, satPath);
      stardustShell(R, eCol, rot, 0, satGrains, .75);
      cArc(R * 1.14, rot * .4, 1.0, eCol, .16 + .26 * pos.focus, .8);
      cArc(R * 1.14, rot * .4 + Math.PI, .75, eCol, .12 + .20 * pos.focus, .7);
      ctx.restore();
    }
    function drawHeroOrb(pos, energy, state) {
      const head = HEADS[pos.i];
      const theme = stateThemes[state] || stateThemes.idle;
      const targetE = pos.i === 0 ? theme.edge : head.rgb;
      const targetS = pos.i === 0 ? theme.shade : [head.rgb[0] * .4 + 18, head.rgb[1] * .42 + 26, head.rgb[2] * .62 + 62];
      const targetA = pos.i === 0 ? theme.accent : head.rgb;
      for (let i = 0; i < 3; i++) {
        curEdge[i] += (targetE[i] - curEdge[i]) * colorMix;
        curShade[i] += (targetS[i] - curShade[i]) * colorMix;
        curAccent[i] += (targetA[i] - curAccent[i]) * colorMix;
      }
      const baseR = pos.r * .98;
      const r = baseR * (1 + breath + .012 * Math.sin(t * 1.5) + pulse * .022);
      const rot = rotation;
      // Stable line density prevents sudden contrast changes on slow frames.
      const rows = smallCPU ? 38 : 60, mCount = smallCPU ? 38 : 58;

      ctx.save();
      ctx.translate(pos.x, pos.y);
      ctx.globalCompositeOperation = 'lighter';
      calibrationDial(baseR, curEdge, rot, energy, state);
      ctx.save();
      ctx.translate(leanX * 14, leanY * 14);
      bloom(0, 0, r * 1.55, curShade, .18);
      const rim = ctx.createRadialGradient(0, 0, 0, 0, 0, r * 1.08);
      rim.addColorStop(0, cRgba(curShade, .025));
      rim.addColorStop(.54, cRgba(curShade, .052));
      rim.addColorStop(.84, cRgba(curEdge, .095));
      rim.addColorStop(.90, cRgba(curEdge, .13));
      rim.addColorStop(1, cRgba(curEdge, 0));
      ctx.fillStyle = rim;
      ctx.fillRect(-r * 1.1, -r * 1.1, r * 2.2, r * 2.2);
      const light = rot * .52 - 2.2;
      const lx = Math.cos(light) * r * .72 + leanX * 24;
      const ly = Math.sin(light) * r * .72 + leanY * 24;
      bloom(lx, ly, r * .62, curEdge, .30);
      bloom(-lx, -ly, r * .78, curShade, .38);
      bloom(0, 0, r * .46, curEdge, .07 + energy * .14);
      ctx.globalAlpha = .92;
      silkCorona(r, curEdge, curShade, curAccent, rot, energy, twist, rows, ringPath);
      silkMeridians(r, curEdge, curShade, rot, energy, twist, mCount, ringPath);
      ctx.save();
      ctx.rotate(1.06 + .28 * Math.cos(rot * .84));
      ctx.scale(-1, .74 + energy * .10);
      ctx.globalAlpha = .46;
      silkCorona(.82 * r, curEdge, curShade, curAccent, rot * .92, energy, twist, Math.floor(rows * .7), ringPath);
      ctx.restore();
      stardustShell(r, curEdge, rot, energy, coreGrains, .92);
      bloom(leanX * 28, leanY * 28, r * .44, curEdge, .09 + energy * .18);
      ctx.restore();
      ctx.restore();
    }
    function constellation(e, state) {
      const main = positions[0];
      if (!main) return;
      const colMain = curEdge.map(Math.round).join(',');
      glow(main.x, main.y, main.r * 2.35, colMain, .05 + e * .03);
      for (let i = 0; i < bgStars.length; i++) {
        const s = bgStars[i];
        const x = s.x * w + Math.sin(t * .18 + s.phase) * 3 + leanX * 7;
        const y = s.y * h + Math.cos(t * .24 + s.phase) * 3 + leanY * 7;
        ctx.fillStyle = cRgba(curEdge, .09 + .07 * Math.sin(s.phase + t * 1.1));
        ctx.fillRect(x, y, s.size, s.size);
      }
      for (const p of positions.slice(1)) {
        const col = HEADS[p.i].rgb.join(','), near = p.i === hovered;
        const dx = p.x - main.x, dy = p.y - main.y;
        const angle = Math.atan2(dy, dx);
        const sx = main.x + Math.cos(angle) * main.r * 1.24, sy = main.y + Math.sin(angle) * main.r * 1.24;
        const ex = p.x - Math.sign(dx) * p.r * 1.16, ey = p.y;
        const mid = (sx + ex) / 2;
        ctx.strokeStyle = 'rgba(' + col + ',' + (near ? .52 : .18) + ')'; ctx.lineWidth = near ? 1.1 : .75;
        ctx.beginPath(); ctx.moveTo(sx, sy); ctx.bezierCurveTo(mid, sy, mid, ey, ex, ey); ctx.stroke();
        const f = (t * .16 + p.i * .347) % 1, u = 1 - f;
        const px = u ** 3 * sx + 3 * u * f * mid + f ** 3 * ex, py = sy + (ey - sy) * f * f * (3 - 2 * f);
        glow(px, py, 5, col, .36); ctx.fillStyle = HEADS[p.i].hex; ctx.fillRect(px - 1, py - 1, 2, 2);
        drawSatelliteOrb(p, state);
      }
      drawHeroOrb(main, e, state);
    }

    const eqWeights = [0.36, 0.64, 0.88, 1.0, 0.88, 0.64, 0.36];
    const lvWeights = [0.46, 0.78, 1.0, 0.78, 0.46];
    function frame(now) {
      scheduled = false;
      if (document.hidden || document.body.dataset.room !== 'command') return;
      if (!reduced) { scheduled = true; requestAnimationFrame(frame); }
      const elapsed = Math.max(0, Math.min(50, now - lastTime));
      if (!dirtyScene && elapsed < 30) return;
      lastTime = now; dirtyScene = false;
      const state = document.body.dataset.state || 'idle';
      const listening = state === 'listening';
      const speaking = state === 'speaking';
      // Sample Web Audio analyser directly inside the 60fps loop during Voice Preview
      if (audioReact.previewActive && audioReact.previewAnalyser && audioReact.previewBins) {
        audioReact.previewAnalyser.getByteTimeDomainData(audioReact.previewBins);
        let sum = 0;
        for (let i = 0; i < audioReact.previewBins.length; i++) {
          const d = (audioReact.previewBins[i] - 128) / 128;
          sum += d * d;
        }
        audioReact.previewLevel = Math.sqrt(sum / audioReact.previewBins.length);
      }
      const rawLv = speaking
        ? (audioReact.previewActive ? audioReact.previewLevel : sampleSpeechEnv())
        : listening ? audioReact.level : 0;
      // Clean noise gate + perceptual curve (settles calm in pauses, no fake idle jitter)
      const gate = speaking ? 0.008 : 0.006;
      const scale = speaking ? 0.145 : 0.11;
      const norm = Number.isFinite(rawLv) ? cClamp((rawLv - gate) / scale) : 0;
      const targetE = (!reduced && (listening || speaking))
        ? Math.pow(norm, 0.68)
        : (state === 'thinking' ? 0.22 : 0);
      const follow = reduced ? 1 : ease(elapsed, targetE > audioReact.energy ? 105 : 235);
      audioReact.energy += (targetE - audioReact.energy) * follow;
      const e = audioReact.energy;
      document.documentElement.style.setProperty('--audio-energy', e.toFixed(3));

      if (listening || speaking) {
        for (let bi = 0; bi < eqBars.length; bi++) {
          const wv = eqWeights[bi] || 0.5;
          const bTarget = e * wv;
          const bRate = bi === 3 ? 0.46 : (0.30 - Math.abs(bi - 3) * 0.05);
          audioReact.eqVals[bi] += (bTarget - audioReact.eqVals[bi]) * (bTarget > audioReact.eqVals[bi] ? bRate : bRate * 0.72);
          eqBars[bi].style.height = `${3 + Math.round(audioReact.eqVals[bi] * 10)}px`;
        }
        const lw = $('cmd-level-wrap');
        if (lw) lw.hidden = false;
        for (let bi = 0; bi < lvBars.length; bi++) {
          const wv = lvWeights[bi] || 0.5;
          const bTarget = e * wv;
          const bRate = bi === 2 ? 0.48 : (0.32 - Math.abs(bi - 2) * 0.06);
          audioReact.lvVals[bi] += (bTarget - audioReact.lvVals[bi]) * (bTarget > audioReact.lvVals[bi] ? bRate : bRate * 0.72);
          lvBars[bi].style.height = `${3 + Math.round(audioReact.lvVals[bi] * 12)}px`;
        }
      } else {
        for (let bi = 0; bi < audioReact.eqVals.length; bi++) audioReact.eqVals[bi] *= 0.75;
        for (let bi = 0; bi < audioReact.lvVals.length; bi++) audioReact.lvVals[bi] *= 0.75;
        const lw = $('cmd-level-wrap');
        if (lw && !lw.hidden) lw.hidden = true;
      }

      const theme = stateThemes[state] || stateThemes.idle;
      colorMix = reduced ? 1 : ease(elapsed, 185);
      if (!reduced) {
        const motion = ease(elapsed, 260);
        velocity += (.1 + .50 * theme.speed + e * .115 - velocity) * motion;
        rotation += velocity * elapsed / 1000;
        twist += (theme.twist - twist) * motion;
        breath += (e * (speaking ? .030 : listening ? -.022 : 0) - breath) * ease(elapsed, 130);
        t += elapsed * .00048;
        leanX += (pointerX - leanX) * ease(elapsed, 175);
        leanY += (pointerY - leanY) * ease(elapsed, 175);
        pulse *= Math.exp(-elapsed / 290);
      }
      ctx.clearRect(0,0,w,h);
      constellation(e, state);
    }
    resize();
    new ResizeObserver(resize).observe(stage);
    document.addEventListener('visibilitychange', redraw);
    new MutationObserver(redraw).observe(document.body, {attributes:true, attributeFilter:['data-state','data-room']});
  })();

  /* ── Navigation ─────────────────────────────────────────────────────── */
  let activeThread = 0, commandRequest = 0;
  const initialThread = api('/api/threads/active').then(r => {
    if (Number.isSafeInteger(r.id)) activeThread = r.id;
  }).catch(() => toast('Could not restore the active conversation.'));
  document.querySelectorAll('.os-nav-btn[data-room]').forEach(b => {
    $('compact-nav').append(new Option(b.querySelector('span').textContent, b.dataset.room));
  });
  $('compact-nav').addEventListener('change', ev => openRoom(ev.target.value));
  function setState(st, label) {
    if (document.body.dataset.state !== st) document.body.dataset.state = st;
    if ($('orb-state')) $('orb-state').textContent = label || st.toUpperCase();
  }
  function openRoom(room) {
    if (document.body.dataset.room !== room) document.querySelector('.os-main').scrollTop = 0;
    if (room !== 'connect') $('os-keys-list').querySelectorAll('input[type=password]').forEach(i => { i.value = ''; });
    document.body.dataset.room = room;
    $('compact-nav').value = room;
    document.querySelectorAll('.os-room').forEach(r => { r.hidden = r.id !== `room-${room}`; });
    document.querySelectorAll('.os-nav-btn[data-room]').forEach(b => {
      b.classList.toggle('is-active', b.dataset.room === room);
      if (b.dataset.room === room) b.setAttribute('aria-current', 'page');
      else b.removeAttribute('aria-current');
    });
    if (room === 'warroom') loadWarRoom();
    if (room === 'inbox') loadInbox();
    if (room === 'apps') loadApps();
    if (room === 'team') loadTeam();
    if (room === 'flows') { renderN8n(); loadFlows(); }
    if (room === 'phone') refreshPhones();
    if (room === 'connect') loadConnect();
    if (room === 'memory') loadMemory($('os-mem-q').value.trim());
    if (room === 'settings') loadSettings();
  }
  document.querySelectorAll('.os-nav-btn[data-room]').forEach(btn => btn.addEventListener('click', () => openRoom(btn.dataset.room)));
  document.querySelectorAll('[data-jump-room]').forEach(btn => btn.addEventListener('click', () => openRoom(btn.dataset.jumpRoom)));
  $('cmd-open-deploy')?.addEventListener('click', () => openBotModal(HEADS[activeHeadIdx]?.agentId || 'operator'));
  $('cmd-open-agent')?.addEventListener('click', openAgentModal);
  function showConversation(show) {
    document.body.classList.toggle('stream-collapsed', !show);
    $('cmd-toggle-stream').setAttribute('aria-pressed', String(show));
    $('cmd-toggle-stream').title = show ? 'Hide conversation' : 'Show conversation';
    $('cmd-feed').inert = !show;
    if (show) {
      $('cmd-messages').scrollTop = $('cmd-messages').scrollHeight;
      if (matchMedia('(max-width:820px)').matches) $('cmd-feed').scrollIntoView({block:'nearest'});
    } else $('cmd-toggle-stream').focus({preventScroll:true});
  }
  $('cmd-toggle-stream').addEventListener('click', () => showConversation(document.body.classList.contains('stream-collapsed')));
  $('reply-peek').addEventListener('click', () => showConversation(true));
  $('cmd-close-stream').addEventListener('click', () => showConversation(false));
  document.querySelectorAll('[data-team-tab]').forEach(btn => {
    btn.addEventListener('click', () => {
      const k = btn.dataset.teamTab;
      document.querySelectorAll('[data-team-tab]').forEach(b => b.classList.toggle('is-active', b.dataset.teamTab === k));
      document.querySelectorAll('[data-team-pane]').forEach(p => { p.hidden = p.dataset.teamPane !== k; });
    });
  });
  document.querySelectorAll('[data-conn-tab]').forEach(btn => {
    btn.addEventListener('click', () => {
      const k = btn.dataset.connTab;
      document.querySelectorAll('[data-conn-tab]').forEach(b => b.classList.toggle('is-active', b.dataset.connTab === k));
      document.querySelectorAll('[data-conn-pane]').forEach(p => { p.hidden = p.dataset.connPane !== k; });
      if (k === 'keys') loadKeys();
      if (k === 'devices') { loadDevices(); refreshPhones(); }
      if (k === 'voice') loadVoice();
    });
  });

  /* ── Command Room ───────────────────────────────────────────────────── */
  function appendMsg(role, text) {
    const box = $('cmd-messages');
    if (!box) return;
    const empty = box.querySelector('.os-empty');
    if (empty) empty.remove();
    const wrap = el('div', role === 'user' ? 'msg is-user' : 'msg is-zeno');
    wrap.append(el('span', 'msg-role', role === 'user' ? 'You' : 'Zeno'), el('div', '', text));
    box.append(wrap);
    if (role === 'zeno') {
      $('reply-peek').textContent = text;
      $('reply-peek').hidden = false;
    }
    box.scrollTop = box.scrollHeight;
  }
  async function loadCommandMeta() {
    const request = ++commandRequest;
    await initialThread;
    try {
      const [status, welcome, appr, conv, svcs, bts, own, cag] = await Promise.allSettled([
        api('/api/companion'),
        api('/api/welcome'),
        api('/api/approvals'),
        api(`/api/conversation?thread=${activeThread}`),
        api('/api/services/status'),
        api('/api/bots'),
        api('/api/owner'),
        api('/api/custom-agents'),
      ]);
      if (request !== commandRequest) return;
      if (cag.status === 'fulfilled' && cag.value) { customCache = cag.value; syncCustomHeads(); }
      if (bts.status === 'fulfilled' && bts.value) { botCache = bts.value; updateBotBadges(); }
      if (own.status === 'fulfilled' && own.value?.owner?.name) {
        if ($('os-boss-label')) $('os-boss-label').textContent = `${own.value.owner.name} · Boss`;
      }
      if (status.status === 'fulfilled') {
        $('os-live-dot')?.classList.remove('is-off');
        const vOn = status.value.settings?.voice_replies !== false;
        const vb = $('cmd-toggle-voice');
        if (vb) { vb.disabled = false; vb.classList.toggle('is-on', vOn); vb.setAttribute('aria-pressed', String(vOn)); vb.textContent = vOn ? 'Voice ON' : 'Voice OFF'; }
      }
      if (welcome.status === 'fulfilled' && welcome.value) {
        $('cmd-hello').textContent = welcome.value.welcome?.title || 'Ready';
        $('cmd-sub').textContent = welcome.value.welcome?.detail || 'Local workspace online';
      }
      if (appr.status === 'fulfilled') {
        const n = (appr.value.approvals || []).length;
        $('nav-inbox-badge').hidden = n === 0;
        $('nav-inbox-badge').textContent = String(n);
        $('cmd-alerts').hidden = n === 0;
        $('cmd-alerts').textContent = `${n} approval${n === 1 ? '' : 's'} waiting in Inbox.`;
      }
      if (conv.status === 'fulfilled') {
        const turns = conv.value.turns || [];
        const box = $('cmd-messages');
        if (box && turns.length) {
          box.replaceChildren();
          for (const t of turns.slice(-12)) {
            if (t.text) appendMsg('user', t.text);
            if (t.reply) appendMsg('zeno', t.reply);
          }
        }
      }
      if (svcs.status === 'fulfilled') renderAppStrip(svcs.value);
    } catch { $('os-live-dot')?.classList.add('is-off'); }
  }
  function renderAppStrip(data) {
    const entries = Object.entries(data);
    const live = entries.filter(([, info]) => isAppLive(info));
    $('nav-apps-badge').hidden = live.length === 0;
    $('nav-apps-badge').textContent = String(live.length);
    const strip = $('cmd-apps-strip');
    if (strip) {
      strip.replaceChildren();
      if (live.length === 0) {
        const btn = el('button', 'cmd-apps-pill', '+ Connect Gmail, Discord, Store…');
        btn.type = 'button';
        btn.addEventListener('click', () => openRoom('apps'));
        strip.append(btn);
      } else {
        strip.append(el('span', 'muted', `${live.length} app${live.length === 1 ? '' : 's'} connected:`));
        for (const [k] of live.slice(0, 4)) {
          const p = el('button', 'os-pill-btn', APP_CATALOG[k]?.[0] || k);
          p.type = 'button';
          p.addEventListener('click', () => openRoom('apps'));
          strip.append(p);
        }
      }
    }
  }
  async function sendChat(text) {
    const clean = (text || '').trim();
    if (!clean) return;
    await initialThread;
    stopSpeechSilent(); // Instant auto barge-in on message send!
    $('cmd-error').hidden = true;
    const thread = activeThread;
    audioReact.manualBusy = true;
    setState('thinking', 'THINKING…');
    try {
      const res = await api('/api/chat', { text: clean, thread_id: activeThread }, 210000);
      if (thread === activeThread) {
        if (res.text) appendMsg('user', res.text);
        if (res.open_connect) showConnect(res.reply);
        appendMsg('zeno', res.reply || 'No reply returned.');
      }
      loadCommandMeta();
    } catch (err) {
      $('cmd-error').textContent = err.message || 'Could not reach Zeno.';
      $('cmd-error').hidden = false;
    } finally {
      audioReact.manualBusy = false;
      if (audioReact.phase === 'idle') setState('idle', 'READY');
    }
  }
  $('cmd-form')?.addEventListener('submit', ev => {
    ev.preventDefault();
    const inp = $('cmd-input');
    const v = inp.value;
    inp.value = '';
    sendChat(v);
  });
  document.querySelectorAll('[data-quick]').forEach(btn => btn.addEventListener('click', () => sendChat(btn.dataset.quick)));
  $('cmd-stop-speech')?.addEventListener('click', () => { stopSpeechSilent(); toast('Speech stopped.'); });
  $('cmd-toggle-voice')?.addEventListener('click', async () => {
    const cur = $('cmd-toggle-voice').getAttribute('aria-pressed') === 'true';
    const button = $('cmd-toggle-voice');
    button.disabled = true;
    try {
      const r = await api('/api/companion/set', {voice_replies:!cur});
      const enabled = Boolean(r.settings.voice_replies);
      button.classList.toggle('is-on', enabled);
      button.setAttribute('aria-pressed', String(enabled));
      button.textContent = enabled ? 'Voice ON' : 'Voice OFF';
      if (!enabled) stopSpeechSilent();
    } catch (err) { toast(err.message); }
    finally { button.disabled = false; }
  });
  $('cmd-clear')?.addEventListener('click', async () => {
    try {
      await initialThread;
      const r = await api('/api/threads/new', {});
      await api('/api/threads/active', {id:r.thread.id});
      ++commandRequest;
      activeThread = r.thread.id;
      $('reply-peek').hidden = true;
      $('cmd-messages').replaceChildren(el('div', 'os-empty', 'Fresh thread ready.'));
      toast('Started new conversation.');
    } catch (err) { toast(err.message); }
  });
  $('cmd-mic')?.addEventListener('click', async () => {
    stopSpeechSilent(); // Instant auto barge-in on mic tap!
    const mic = $('cmd-mic');
    mic.disabled = true;
    mic.classList.add('is-listening');
    audioReact.manualBusy = true;
    setState('listening', 'LISTENING…');
    try {
      await initialThread;
      const thread = activeThread;
      // The listen endpoint runs this turn and returns its redacted transcript.
      const r = await api('/api/listen', {execute:true, thread_id:thread}, 90000);
      if (thread !== activeThread) return;
      if (r.text) appendMsg('user', r.text);
      if (r.open_connect) showConnect(r.reply);
      if (r.reply) appendMsg('zeno', r.reply);
      else toast(r.detail || 'No reply returned.');
      loadCommandMeta();
    } catch (err) { toast(err.message || 'Mic unavailable.'); }
    finally { audioReact.manualBusy = false; mic.disabled = false; mic.classList.remove('is-listening'); if (audioReact.phase === 'idle') setState('idle', 'READY'); }
  });

  /* ── Connected Apps Hub & Slide-in Connect Drawer ───────────────────── */
  let appsStatuses = {}, appsFilter = 'all', appRequest = 0, drawer = null;
  const isAppLive = info => info?.state === 'Connected';
  const appGroup = info => isAppLive(info) ? 'connected' : info?.state === 'Needs setup' ? 'available' : 'attention';
  function appStatus(info) {
    const state = info?.state || 'Unknown';
    const tone = isAppLive(info) ? '' : state === 'Unverified' ? ' is-sky' : state === 'Needs setup' ? ' is-muted' : ' is-warn';
    return el('span', 'os-chip' + tone, state);
  }
  function makeAppCard(id, info) {
    const [name, category, color, path] = APP_CATALOG[id];
    const card = el('article', 'app-card' + (isAppLive(info) ? ' is-live' : ''));
    card.dataset.app = id;
    const top = el('div', 'app-card-top'), icon = el('div', 'app-icon');
    icon.style.color = color;
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('viewBox', '0 0 24 24'); svg.setAttribute('aria-hidden', 'true');
    const line = document.createElementNS(svg.namespaceURI, 'path');
    line.setAttribute('d', path); svg.append(line); icon.append(svg);
    const title = el('div', 'app-card-title');
    title.append(el('strong', '', name), el('small', '', category));
    top.append(icon, title);
    const foot = el('div', 'app-card-foot');
    const label = isAppLive(info) ? 'Manage' : info?.state === 'Unverified' ? 'Verify' :
      info?.state === 'Needs setup' ? 'Set up' : 'Fix setup';
    const btn = actionButton(label + ' →', () => openAppDrawer(id), 'os-btn os-btn-sm');
    btn.setAttribute('aria-label', label + ' ' + name);
    foot.append(appStatus(info), btn);
    const desc = id === 'android' ? 'Check an Android phone over USB with Android platform-tools.' : SERVICE_GUIDES[id].about;
    card.append(top, el('p', '', appGroup(info) === 'attention' && info?.detail ? info.detail : desc), foot);
    return card;
  }
  function setFilter(key) {
    appsFilter = key;
    document.querySelectorAll('[data-apps-filter]').forEach(b => {
      const active = b.dataset.appsFilter === key;
      b.classList.toggle('is-active', active);
      b.setAttribute('aria-pressed', String(active));
    });
    renderApps();
  }
  function renderApps() {
    const q = $('apps-search').value.trim().toLowerCase();
    const keys = Object.keys(APP_CATALOG);
    const groups = {connected: [], attention: [], available: []};
    for (const key of keys) groups[appGroup(appsStatuses[key])].push(key);
    $('apps-total').textContent = keys.length;
    $('apps-stat-live').textContent = groups.connected.length;
    $('apps-stat-health').textContent = groups.attention.length;
    $('apps-stat-avail').textContent = groups.available.length;
    $('nav-apps-badge').hidden = !groups.connected.length;
    $('nav-apps-badge').textContent = groups.connected.length;
    const matches = key => (appsFilter === 'all' || appGroup(appsStatuses[key]) === appsFilter)
      && [key, ...APP_CATALOG[key].slice(0, 2), SERVICE_GUIDES[key].about].join(' ').toLowerCase().includes(q);
    const live = groups.connected.filter(matches);
    const rest = [...groups.attention, ...groups.available].filter(matches);
    $('apps-connected-sec').hidden = !live.length;
    $('apps-catalog-sec').hidden = !rest.length;
    $('apps-connected-grid').replaceChildren(...live.map(k => makeAppCard(k, appsStatuses[k])));
    $('apps-catalog-grid').replaceChildren(...rest.map(k => makeAppCard(k, appsStatuses[k])));
    $('apps-catalog-title').textContent = appsFilter === 'attention' ? 'To check' : 'App catalog';
    const feedback = $('apps-feedback');
    feedback.hidden = Boolean(live.length || rest.length);
    if (!feedback.hidden) feedback.replaceChildren(el('span', '', 'No apps match these filters.'),
      actionButton('Show all apps', () => { $('apps-search').value = ''; setFilter('all'); }, 'os-link-btn'));
  }
  async function loadApps() {
    const request = ++appRequest;
    $('apps-refresh').disabled = true;
    try {
      const data = await api('/api/services/status');
      if (request !== appRequest) return;
      appsStatuses = data; renderApps(); renderAppStrip(data);
      if (drawer) refreshDrawer();
      if (document.body.dataset.room === 'connect') renderDevices(data);
    } catch {
      if (request !== appRequest) return;
      $('apps-feedback').hidden = false;
      $('apps-feedback').textContent = 'Could not refresh connections. Previous results may be out of date.';
      if (document.body.dataset.room === 'connect') $('os-dev-grid').textContent = 'Device status unavailable. Try Refresh.';
    } finally { if (request === appRequest) $('apps-refresh').disabled = false; }
  }
  function refreshDrawer() {
    const info = appsStatuses[drawer.id] || {};
    const status = $('app-drawer-status'), chip = appStatus(info);
    status.textContent = chip.textContent; status.className = chip.className;
    $('app-drawer-desc').textContent = [info.detail || SERVICE_GUIDES[drawer.id].about,
      info.runtime && 'Bot · ' + info.runtime].filter(Boolean).join(' ');
    $('app-drawer-clear').hidden = !(drawer.form && (drawer.saved || info.configured));
    $('app-bot-start').hidden = drawer.id !== 'discord' || !isAppLive(info) || /running|starting|online/i.test(info.runtime);
  }
  function drawerControls(session) {
    const busy = session.busy;
    $('app-drawer-save').disabled = busy || !session.dirty;
    $('app-drawer-test').disabled = busy || session.dirty;
    $('app-bot-start').disabled = busy || session.dirty;
    $('app-drawer-clear').disabled = busy;
    $('app-drawer-fields').querySelectorAll('input').forEach(i => i.disabled = busy);
  }
  function closeDrawer() {
    if (!drawer) return;
    const prior = drawer.prior; drawer = null;
    $('app-drawer-backdrop').hidden = true;
    $('app-drawer-fields').replaceChildren();
    document.querySelector('.os-shell').inert = false;
    (prior?.isConnected ? prior : document.querySelector('.os-nav-btn.is-active')).focus({preventScroll:true});
  }
  async function openAppDrawer(id, message = '') {
    const guide = SERVICE_GUIDES[id], form = Boolean(guide.fields);
    const session = {id, form, prior: drawer?.prior || document.activeElement, busy: form, dirty: false};
    drawer = session;
    $('app-drawer-title').textContent = APP_CATALOG[id][0];
    $('app-drawer-save').hidden = !form;
    const out = $('app-drawer-out'), box = $('app-drawer-fields');
    out.hidden = !message; out.textContent = message;
    const guideBox = $('app-guide'), steps = el('ol');
    guideBox.replaceChildren(el('strong', '', 'Setup guide'), steps);
    guide.steps.forEach(step => steps.append(el('li', '', step)));
    if (guide.link) guideBox.append(guideLink(...guide.link));
    if (guide.note) guideBox.append(el('p', 'muted', guide.note));
    box.replaceChildren();
    $('app-drawer-backdrop').hidden = false;
    document.querySelector('.os-shell').inert = true;
    $('app-drawer-close').focus();
    document.querySelector('#app-drawer-backdrop .os-drawer').scrollTop = 0;
    refreshDrawer(); drawerControls(session);
    if (!form) return;
    box.textContent = 'Loading settings…';
    try {
      const res = await api('/api/services/setup?service=' + encodeURIComponent(id));
      if (drawer !== session) return;
      box.replaceChildren();
      for (const [key, label, type, hint] of guide.fields) {
        const field = res.fields[key], wrap = el('label', '', label);
        const inp = el('input');
        inp.name = key; inp.type = type; inp.autocomplete = 'off'; inp.spellcheck = false;
        inp.value = field.value || '';
        inp.placeholder = field.saved ? 'Saved · leave blank to keep' :
          ({owner_ids:'123456789012345678',ig_user_id:'Instagram numeric ID',site_url:'https://shop.example.com',base_url:'http://homeassistant.local:8123'})[key] || label;
        if (field.saved || inp.value) session.saved = true;
        inp.addEventListener('input', () => {
          session.dirty = Array.from(box.querySelectorAll('input')).some(i => i.value.trim() !== (res.fields[i.name].value || ''));
          out.textContent = 'Save your changes before testing.'; out.hidden = !session.dirty;
          drawerControls(session);
        });
        wrap.append(inp);
        if (hint) wrap.append(el('small', 'muted', hint));
        box.append(wrap);
      }
    } catch (err) {
      if (drawer !== session) return;
      box.replaceChildren(el('p', 'muted', err.message), actionButton('Reload fields', () => openAppDrawer(id)));
      $('app-drawer-save').hidden = true;
    }
    session.busy = false; refreshDrawer(); drawerControls(session);
  }
  async function drawerAction(action) {
    const session = drawer;
    if (!session || session.busy) return;
    const service = session.id, out = $('app-drawer-out');
    if (action === 'clear' && !await confirmChange('Remove locally saved settings for ' + APP_CATALOG[service][0] + '? Environment settings will stay in place.', 'Clear settings')) return;
    const fields = {};
    $('app-drawer-fields').querySelectorAll('input').forEach(i => { if (i.value.trim()) fields[i.name] = i.value.trim(); });
    session.busy = true; drawerControls(session);
    out.hidden = false; out.textContent = {save:'Saving…', test:'Checking access…', clear:'Clearing settings…', start:'Starting bot…'}[action];
    try {
      const result = action === 'test' ? await api('/api/services/test', {service}, 40000)
        : action === 'start' ? await api('/api/services/discord/start', {})
        : await api('/api/services/setup', action === 'clear' ? {service, clear:true} : {service, fields});
      if (action !== 'start') appsStatuses[service] = result;
      await loadApps();
      if (drawer !== session) return;
      if (action === 'save' || action === 'clear') {
        await openAppDrawer(service, action === 'save' ? 'Saved locally. Test the connection to check access.' : 'Local settings cleared.');
      } else out.textContent = [result.state, result.detail].filter(Boolean).join(' · ') || 'Start requested.';
    } catch (err) { if (drawer === session) out.textContent = err.message; }
    finally {
      if (drawer === session) { session.busy = false; drawerControls(session); }
      if (drawer?.id === service) out.scrollIntoView({block:'nearest'});
    }
  }
  $('app-drawer-close').addEventListener('click', closeDrawer);
  $('app-drawer-backdrop').addEventListener('click', ev => { if (ev.target === ev.currentTarget) closeDrawer(); });
  $('app-drawer-form').addEventListener('submit', ev => { ev.preventDefault(); drawerAction('save'); });
  $('app-drawer-test').addEventListener('click', () => drawerAction('test'));
  $('app-bot-start').addEventListener('click', () => drawerAction('start'));
  $('app-drawer-clear').addEventListener('click', () => drawerAction('clear'));
  $('apps-refresh').addEventListener('click', loadApps);
  $('apps-search').addEventListener('input', renderApps);
  document.querySelectorAll('[data-apps-filter]').forEach(b => b.addEventListener('click', () => setFilter(b.dataset.appsFilter)));
  $('apps-add-webhook').addEventListener('click', async () => {
    if (!await canReplaceFlow()) return;
    openRoom('flows');
    startNewFlow([{type:'command', command:'followup'}, defaultStepFor('http_request')], 'Custom Webhook');
    selectNode(1);
  });

  /* ── n8n-Style Visual Workflow Canvas + Schedule Modal ──────────────── */
  let savedFlows = [], flowRuns = [], flowBusy = false, flowReady = false, flowLoad = 0;
  let curFlow = {id:'', name:'New Workflow', trigger:'manual', steps:[{type:'command', command:'briefing'}, {type:'note', text:'{{last_output}}'}]};
  let selectedIdx = -1, stepStatuses = {}, dirty = false;
  function setFlow(flow, draft = false) {
    curFlow = structuredClone(flow);
    selectedIdx = -1; stepStatuses = {}; dirty = draft;
    $('n8n-console').hidden = true;
    $('n8n-run-input').value = '';
    renderN8n();
    $('n8n-canvas-wrap').scrollLeft = 0;
  }
  function startNewFlow(steps, name = 'New Workflow') {
    setFlow({id:'', name, trigger:'manual', steps:steps || [defaultStepFor('command')]}, true);
  }
  async function canReplaceFlow() {
    if (flowBusy) { toast('Wait for this workflow to finish.'); return false; }
    return !dirty || await confirmChange('Discard the unsaved edits to this workflow?', 'Discard edits');
  }
  function updateSaveState() {
    const pending = dirty || !curFlow.id;
    $('n8n-save-state').textContent = dirty ? 'Unsaved' : curFlow.id ? 'Saved' : 'Draft';
    $('n8n-save-state').classList.toggle('changed', pending);
    $('n8n-run-btn').textContent = pending ? 'Save & run' : 'Run';
    $('n8n-save-btn').disabled = !pending || !flowReady;
    $('n8n-run-btn').disabled = !flowReady;
    $('n8n-del-btn').disabled = !curFlow.id;
  }
  function changed() {
    dirty = true; stepStatuses = {};
    $('n8n-console').hidden = true;
    updateSaveState();
  }
  function selectNode(idx, edit = false) {
    selectedIdx = Math.max(-1, Math.min(idx, curFlow.steps.length - 1));
    renderN8n();
    const selected = $('n8n-nodes').querySelector('.is-selected');
    const wrap = $('n8n-canvas-wrap');
    wrap.scrollLeft = selected.offsetLeft + selected.parentElement.offsetLeft + (selected.offsetWidth - wrap.clientWidth) / 2;
    $('n8n-inspector').scrollTop = 0;
    if (edit) ($('n8n-insp-body').querySelector('input,textarea') || $('n8n-insp-body').querySelector('button'))?.focus();
  }
  function addStep(idx, type = 'command') {
    if (curFlow.steps.length >= 12) return;
    curFlow.steps.splice(idx, 0, defaultStepFor(type)); changed(); selectNode(idx, true);
  }
  const defaultStepFor = type => type === 'if_contains' ? { type, needle: 'overdue', case_sensitive: false }
    : type === 'http_request' ? { type, method: 'POST', url: '', body: { output: '{{last_output}}' } }
    : type === 'email' ? { type, to: '', subject: 'ZenO Flow Update', body: '{{last_output}}' }
    : type === 'note' ? { type, text: '{{last_output}}' }
    : { type: 'command', command: '' };
  const nodeSubtitle = s => s.type === 'command' ? (s.command || 'Enter command…')
    : s.type === 'if_contains' ? `If contains "${s.needle || '…'}"`
    : s.type === 'http_request' ? `${s.method || 'POST'} ${String(s.url || 'webhook URL').replace(/^https?:\/\//, '')}`
    : s.type === 'email' ? (s.to || 'Recipient email…')
    : (s.text || 'Log summary note');
  function drawWires() {
    const svg = $('n8n-wires'), wrap = $('n8n-canvas-inner');
    if (!svg || !wrap) return;
    svg.replaceChildren();
    const cards = Array.from($('n8n-nodes').querySelectorAll('.n8n-node'));
    const wr = wrap.getBoundingClientRect();
    svg.setAttribute('width', String(wrap.scrollWidth));
    svg.setAttribute('height', String(wrap.scrollHeight));
    for (let i = 0; i < cards.length - 1; i++) {
      const a = cards[i].getBoundingClientRect(), b = cards[i + 1].getBoundingClientRect();
      const x1 = a.right - wr.left, y1 = a.top + a.height / 2 - wr.top;
      const x2 = b.left - wr.left, y2 = b.top + b.height / 2 - wr.top;
      const dx = Math.max(28, (x2 - x1) * 0.5);
      const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
      path.setAttribute('d', `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`);
      path.setAttribute('class', 'n8n-wire' + (stepStatuses[i] === 'pass' ? ' is-live' : ''));
      svg.append(path);
    }
  }
  function renderInspector() {
    const body = $('n8n-insp-body'); body.replaceChildren();
    if (selectedIdx === -1) {
      $('n8n-insp-title').textContent = 'Start workflow'; $('n8n-insp-badge').textContent = 'Trigger';
      body.append(el('p', 'muted', 'Run these steps in order. A failed step or an approval request stops the run.'),
        el('strong', '', 'Using values'),
        el('p', 'muted', 'Insert these placeholders in a step to reuse information.'));
      for (const [token, desc] of [['input','Your input at run time'], ['last_output','Previous output'], ['step_1','Output of step 1']]) {
        const row = el('div', 'variable-help');
        row.append(el('code', '', '{{' + token + '}}'), el('span', '', desc)); body.append(row);
      }
      if (curFlow.id) body.append(el('strong', '', 'Run from chat'), el('code', 'flow-command', 'flow run ' + curFlow.id));
      body.append(actionButton('Edit first step →', () => selectNode(0, true)));
      return;
    }
    const step = curFlow.steps[selectedIdx]; if (!step) return;
    $('n8n-insp-title').textContent = `Step #${selectedIdx + 1}`;
    $('n8n-insp-badge').textContent = (NODE_META[step.type]?.label || step.type).toUpperCase();
    const tLbl = el('label', '', 'Step type'), tSel = document.createElement('select');
    ['command', 'if_contains', 'http_request', 'email', 'note'].forEach(t => { const o = document.createElement('option'); o.value = t; o.textContent = NODE_META[t].label; if (step.type === t) o.selected = true; tSel.append(o); });
    tSel.addEventListener('change', () => { curFlow.steps[selectedIdx] = defaultStepFor(tSel.value); changed(); renderN8n(); });
    tLbl.append(tSel); body.append(tLbl);
    const mkField = (lt, key, ph, area = false) => {
      const l = el('label', '', lt), inp = document.createElement(area ? 'textarea' : 'input');
      if (area) inp.rows = 3; inp.placeholder = ph; inp.value = step[key] || '';
      inp.addEventListener('input', () => { step[key] = inp.value; changed(); renderNodesOnly(); });
      l.append(inp); return l;
    };
    if (step.type === 'command') body.append(mkField('ZenO command', 'command', 'e.g. followup, briefing, inspect site {{input}}'));
    else if (step.type === 'if_contains') {
      const label = el('label', 'os-check', 'Match letter case'), check = el('input');
      check.type = 'checkbox'; check.checked = Boolean(step.case_sensitive); label.prepend(check);
      check.addEventListener('change', () => { step.case_sensitive = check.checked; changed(); renderNodesOnly(); });
      body.append(mkField('Continue only if output contains', 'needle', 'e.g. overdue'), label);
    }
    else if (step.type === 'http_request') {
      const mLbl = el('label', '', 'HTTP method'), mSel = document.createElement('select');
      ['POST', 'GET'].forEach(m => { const o = document.createElement('option'); o.value = m; o.textContent = m; if ((step.method || 'POST') === m) o.selected = true; mSel.append(o); });
      mSel.addEventListener('change', () => { step.method = mSel.value; changed(); renderN8n(); });
      mLbl.append(mSel); body.append(mLbl, mkField('Webhook / API URL', 'url', 'https://example.com/webhook'));
    } else if (step.type === 'email') body.append(mkField('To email', 'to', 'client@example.com'), mkField('Subject', 'subject', 'Update from ZenO'), mkField('Body', 'body', '{{last_output}}', true));
    else body.append(mkField('Note / summary text', 'text', '{{last_output}}', true));
    const values = el('div', 'os-actions');
    let field = body.querySelector('input:not([type=checkbox]), textarea');
    body.addEventListener('focusin', ev => { if (ev.target.matches('input:not([type=checkbox]), textarea')) field = ev.target; });
    for (const token of ['input', ...(selectedIdx > 0 ? ['last_output', 'step_1'] : [])]) {
      values.append(actionButton('{{' + token + '}}', () => {
        field.setRangeText('{{' + token + '}}', field.selectionStart, field.selectionEnd, 'end');
        field.dispatchEvent(new Event('input')); field.focus();
      }, 'os-pill-btn'));
    }
    body.append(el('small', 'muted', 'Insert into the selected field'), values);
    const acts = el('div', 'os-actions step-actions');
    const mvL = el('button', 'os-btn', '← Left'); mvL.type = 'button'; mvL.disabled = selectedIdx <= 0;
    mvL.addEventListener('click', () => { [curFlow.steps[selectedIdx - 1], curFlow.steps[selectedIdx]] = [curFlow.steps[selectedIdx], curFlow.steps[selectedIdx - 1]]; changed(); selectNode(selectedIdx - 1); });
    const mvR = el('button', 'os-btn', 'Right →'); mvR.type = 'button'; mvR.disabled = selectedIdx >= curFlow.steps.length - 1;
    mvR.addEventListener('click', () => { [curFlow.steps[selectedIdx + 1], curFlow.steps[selectedIdx]] = [curFlow.steps[selectedIdx], curFlow.steps[selectedIdx + 1]]; changed(); selectNode(selectedIdx + 1); });
    const del = el('button', 'os-btn os-btn-danger', 'Remove'); del.type = 'button'; del.disabled = curFlow.steps.length <= 1;
    del.addEventListener('click', () => { curFlow.steps.splice(selectedIdx, 1); changed(); selectNode(selectedIdx); });
    acts.append(mvL, mvR, del); body.append(acts);
  }
  function renderNodesOnly() {
    const box = $('n8n-nodes'); box.replaceChildren();
    const nodes = [{type:'trigger'}, ...curFlow.steps];
    nodes.forEach((step, pos) => {
      const idx = pos - 1, m = NODE_META[step.type] || NODE_META.command;
      const card = el('div', 'n8n-node' + (selectedIdx === idx ? ' is-selected' : ''));
      card.dataset.type = step.type;
      const select = actionButton('', ev => selectNode(idx, ev.detail === 0), 'node-select');
      select.setAttribute('aria-pressed', String(selectedIdx === idx));
      const head = el('span', 'n8n-node-head');
      head.append(el('span', 'n8n-node-ico', pos ? m.icon : '▷'), el('span', 'n8n-node-kind', pos ? pos + ' · ' + m.label : 'Start'));
      const sub = pos ? nodeSubtitle(step) : 'Manual run';
      select.append(head, el('span', 'n8n-node-sub', sub));
      select.title = sub;
      if (stepStatuses[idx]) {
        card.classList.add('is-' + stepStatuses[idx]);
        select.append(el('span', 'node-result', {pass:'Passed',fail:'Failed',wait:'Waiting',stop:'Stopped'}[stepStatuses[idx]]));
      }
      card.append(select);
      if (pos) card.append(el('span', 'n8n-port in'));
      if (pos < curFlow.steps.length) card.append(el('span', 'n8n-port out'));
      if (curFlow.steps.length < 12) {
        const add = actionButton('+', () => addStep(pos), 'n8n-add-inline');
        add.setAttribute('aria-label', 'Insert step ' + (pos + 1)); card.append(add);
      }
      box.append(card);
    });
    $('flow-prev').disabled = selectedIdx < 0;
    $('flow-next').disabled = selectedIdx === curFlow.steps.length - 1;
    document.querySelectorAll('[data-add-node]').forEach(b => { b.disabled = curFlow.steps.length >= 12; });
    $('n8n-step-count').textContent = curFlow.steps.length + ' / 12 steps';
    const external = curFlow.steps.some(s => s.type === 'http_request' || s.type === 'email');
    $('n8n-trust-chip').textContent = external ? 'Approval required' : 'Manual run';
    $('n8n-trust-chip').className = external ? 'os-chip is-warn' : 'os-chip is-muted';
    requestAnimationFrame(drawWires);
  }
  function renderN8n() {
    $('n8n-flow-name').value = curFlow.name;
    const picker = $('n8n-flow-picker'); picker.replaceChildren();
    if (!curFlow.id) picker.append(new Option('New draft', ''));
    for (const f of savedFlows) picker.append(new Option(f.name, f.id));
    picker.value = curFlow.id;
    updateSaveState(); renderNodesOnly(); renderInspector();
  }
  function togglePanel(id, button, show = $(id).hidden) {
    $(id).hidden = !show;
    $(button).setAttribute('aria-expanded', String(show));
  }
  function runTitle(r) {
    return {waiting_approval:'Waiting for approval #' + r.approval_id, stopped:'Stopped on condition',
      done:'Completed', failed:'Failed'}[r.status] || 'Result unavailable';
  }
  function showRun(r, history = false) {
    const con = $('n8n-console'), out = $('n8n-console-out');
    con.hidden = false; con.dataset.status = r.status;
    $('n8n-console-title').textContent = [history && r.flow_name, runTitle(r), r.duration_ms != null && r.duration_ms + ' ms'].filter(Boolean).join(' · ');
    out.replaceChildren();
    if (!history) stepStatuses = {};
    (r.steps || []).forEach((step, i) => {
      const state = step.status === 'waiting_approval' || step.approval_id ? 'wait' : step.stopped ? 'stop' : step.ok ? 'pass' : 'fail';
      if (!history) stepStatuses[i] = state;
      const row = el('details', 'run-step is-' + state);
      row.open = state !== 'pass' || i === r.steps.length - 1;
      const summary = el('summary', '', (i + 1) + ' · ' + (NODE_META[step.type]?.label || step.type) + ' · ' +
        {pass:'Passed', fail:'Failed', wait:'Waiting', stop:'Stopped'}[state] + ' · ' + step.ms + ' ms');
      row.append(summary, el('p', '', step.output || 'No output')); out.append(row);
    });
    if (!r.steps?.length) out.append(el('p', '', r.output || r.text || 'No steps recorded.'));
    if (r.status === 'waiting_approval') out.append(actionButton('Open Inbox →', () => openRoom('inbox'), 'os-link-btn'));
    if (!history) renderNodesOnly();
    out.scrollTop = 0;
  }
  function renderHistory() {
    const list = $('n8n-history-list');
    list.replaceChildren(el('strong', '', 'Recent runs · all workflows'));
    if (!flowRuns.length) list.append(el('span', 'muted', 'No recorded runs yet.'));
    for (const r of flowRuns) {
      const btn = actionButton('', () => showRun(r, true), 'run-row');
      btn.dataset.status = r.status;
      btn.append(el('span', '', r.flow_name), el('time', '', new Date(r.at).toLocaleString()), el('strong', '', runTitle(r)));
      list.append(btn);
    }
  }
  async function loadFlows() {
    const request = ++flowLoad;
    try {
      const data = await api('/api/flows');
      if (request !== flowLoad || flowBusy) return;
      savedFlows = data.flows; flowRuns = data.runs || [];
      const current = savedFlows.find(f => f.id === curFlow.id);
      if (!dirty && !flowReady && savedFlows.length) setFlow(savedFlows[0]);
      else if (!dirty && current) curFlow = structuredClone(current);
      else if (curFlow.id && !current) { curFlow.id = ''; changed(); }
      flowReady = true;
      const tb = $('n8n-tpl-bar'); tb.replaceChildren(el('span', 'muted', 'Start a draft'));
      for (const t of data.templates || []) {
        tb.append(actionButton(t.name + ' · ' + t.steps.length + ' steps', async () => {
          if (!await canReplaceFlow()) return;
          startNewFlow(structuredClone(t.steps), t.name);
          togglePanel('n8n-tpl-bar', 'n8n-tpl-toggle', false);
        }, 'os-pill-btn'));
      }
      renderHistory(); renderN8n();
    } catch (err) { toast('Could not load workflows. ' + err.message); }
  }
  $('n8n-flow-picker').addEventListener('change', async ev => {
    const f = savedFlows.find(x => x.id === ev.target.value);
    if (f && await canReplaceFlow()) setFlow(f);
    else ev.target.value = curFlow.id;
  });
  $('n8n-flow-name').addEventListener('input', ev => { curFlow.name = ev.target.value; changed(); renderNodesOnly(); });
  $('n8n-new-btn').addEventListener('click', async () => {
    if (await canReplaceFlow()) { startNewFlow(); selectNode(0); $('n8n-flow-name').select(); }
  });
  $('flow-prev').addEventListener('click', () => selectNode(selectedIdx - 1));
  $('flow-next').addEventListener('click', () => selectNode(selectedIdx + 1));
  $('n8n-tpl-toggle').addEventListener('click', () => {
    togglePanel('n8n-history-list', 'n8n-history', false); togglePanel('n8n-tpl-bar', 'n8n-tpl-toggle');
  });
  $('n8n-history').addEventListener('click', () => {
    togglePanel('n8n-tpl-bar', 'n8n-tpl-toggle', false); togglePanel('n8n-history-list', 'n8n-history');
    if (!$('n8n-history-list').hidden) loadFlows();
  });
  document.querySelectorAll('[data-add-node]').forEach(b => b.addEventListener('click', () => addStep(curFlow.steps.length, b.dataset.addNode)));
  function newId(name) {
    const base = name.toLowerCase().replace(/[^a-z0-9_-]+/g, '-').replace(/^[-_]+|[-_]+$/g, '').slice(0, 36) || 'flow';
    let id = base, n = 2;
    while (savedFlows.some(f => f.id === id)) id = base + '-' + n++;
    return id;
  }
  function validateFlow() {
    if (!curFlow.name.trim()) { $('n8n-flow-name').focus(); return 'Enter a workflow name.'; }
    for (const [i, s] of curFlow.steps.entries()) {
      const field = {command:'command',if_contains:'needle',email:'to',http_request:'url',note:'text'}[s.type];
      if (!String(s[field] || '').trim()) {
        selectNode(i, true);
        $('n8n-insp-body').querySelector('input,textarea')?.focus();
        return 'Step ' + (i + 1) + ' needs ' + ({command:'a command',needle:'a condition',to:'a recipient',url:'a webhook URL',text:'note text'})[field] + '.';
      }
    }
    return '';
  }
  async function saveDraft() {
    const name = curFlow.name.trim();
    const data = await api('/api/flows', {action:'save', flow:{...curFlow, name, id:curFlow.id || newId(name)}});
    if (!data.ok || !data.flow) throw new Error(data.detail || 'Workflow could not be saved.');
    curFlow = data.flow; dirty = false;
    savedFlows = savedFlows.filter(f => f.id !== curFlow.id).concat(curFlow);
    renderN8n();
  }
  async function flowAction(action) {
    if (flowBusy || !flowReady) return;
    if (action === 'delete') {
      if (!await confirmChange('Delete “' + curFlow.name + '” and discard its edits?', 'Delete workflow')) return;
    } else {
      const error = validateFlow();
      if (error) return toast(error);
    }
    flowBusy = true; ++flowLoad;
    const controls = $('room-flows').querySelectorAll('.flow-head, .n8n-topbar, .n8n-workspace, .n8n-tpl-bar, .run-list');
    controls.forEach(c => c.inert = true);
    const con = $('n8n-console');
    let running = false;
    try {
      if (action === 'delete') {
        const res = await api('/api/flows', {action:'delete', id:curFlow.id});
        if (!res.ok) throw new Error(res.detail || 'Delete failed.');
        savedFlows = savedFlows.filter(f => f.id !== curFlow.id);
        setFlow(savedFlows[0] || {id:'',name:'New Workflow', trigger:'manual',steps:[defaultStepFor('command')]});
        toast('Workflow deleted.'); return;
      }
      if (!curFlow.id || dirty) { $('n8n-save-state').textContent = 'Saving…'; await saveDraft(); }
      if (action === 'save') return toast('Workflow saved.');
      running = true; con.hidden = false; con.dataset.status = 'running';
      stepStatuses = {}; renderNodesOnly();
      $('n8n-console-title').textContent = 'Running ' + curFlow.name + '…';
      $('n8n-console-out').textContent = 'Waiting for step results…';
      const r = await api('/api/flows', {action:'run', id:curFlow.id, input:$('n8n-run-input').value.trim()});
      showRun(r);
      if (r.at) { flowRuns = [r, ...flowRuns].slice(0, 10); renderHistory(); }
    } catch (err) {
      if (running) showRun({status:'unknown',output:'Check run history before trying again. ' + err.message});
      else toast(err.message);
    } finally {
      controls.forEach(c => c.inert = false);
      flowBusy = false; updateSaveState();
    }
  }
  $('n8n-save-btn').addEventListener('click', () => flowAction('save'));
  $('n8n-run-btn').addEventListener('click', () => flowAction('run'));
  $('n8n-del-btn').addEventListener('click', () => flowAction('delete'));
  $('n8n-console-close').addEventListener('click', () => { $('n8n-console').hidden = true; });
  document.addEventListener('keydown', ev => {
    if (document.body.dataset.room === 'flows' && (ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 's') {
      ev.preventDefault();
      if ($('sched-modal-backdrop').hidden && !document.querySelector('dialog[open]')) flowAction('save');
    }
  });
  new ResizeObserver(() => { if (document.body.dataset.room === 'flows') drawWires(); }).observe($('n8n-canvas-inner'));

  /* Schedule Automation Modal */
  function scheduleMode() {
    const manual = $('sched-trigger').value === 'manual';
    $('sched-name').required = manual;
    $('sched-name').parentElement.hidden = !manual;
    $('sched-repeat').parentElement.hidden = manual;
    $('sched-modal-title').textContent = manual ? 'Save a manual workflow' : 'Schedule a task';
    $('sched-help').textContent = manual ? 'Save a single command as a new workflow.' :
      'Schedule a command in local time. Only the task entered here will run.';
  }
  $('sched-trigger').addEventListener('change', scheduleMode);
  $('n8n-schedule-btn').addEventListener('click', () => {
    scheduleMode();
    $('sched-modal-backdrop').hidden = false;
    $('sched-task').focus();
  });
  $('sched-modal-close')?.addEventListener('click', () => { $('sched-modal-backdrop').hidden = true; });
  $('sched-cancel')?.addEventListener('click', () => { $('sched-modal-backdrop').hidden = true; });
  $('sched-modal-form')?.addEventListener('submit', async ev => {
    ev.preventDefault();
    const name = $('sched-name').value.trim(), task = $('sched-task').value.trim();
    const repeat = $('sched-repeat').value, trig = $('sched-trigger').value;
    const submit = ev.currentTarget.querySelector('button[type="submit"]');
    if (!task || (trig === 'manual' && !name)) return toast('Complete the required fields.');
    submit.disabled = true;
    try {
      if (trig === 'schedule') {
        const result = await api('/api/chat', { text: `schedule ${repeat} ${task}`, thread_id: activeThread });
        if (result.status !== 'done' && result.status !== 'waiting_approval') {
          throw new Error(result.reply || 'Zeno could not save the schedule.');
        }
        toast(result.reply || (result.status === 'waiting_approval' ? 'Waiting for approval.' : 'Schedule saved.'));
      } else {
        const slug = newId(name);
        await api('/api/flows', { action: 'save', flow: { id: slug, name, trigger: 'manual', steps: [{ type: 'command', command: task }] } });
        toast(`Saved manual automation "${name}".`);
        loadFlows();
      }
      $('sched-modal-backdrop').hidden = true;
      $('sched-modal-form').reset();
    } catch (err) { toast(err.message); }
    finally { submit.disabled = false; }
  });

  /* ── Inbox Room ─────────────────────────────────────────────────────── */
  let phoneActivityRequest = null;
  let phoneActivityRenderKey = null;
  const phoneActionLabels = {
    approved: 'Awaiting execution',
    executing: 'Action running',
    done: 'Action completed',
    failed: 'Action failed',
    partial: 'Action partially completed',
    blocked: 'Action blocked',
    waiting_approval: 'Waiting for another approval',
    interrupted: 'Action interrupted',
  };
  const phoneCallLabels = {
    held: 'Left pending',
    no_response: 'No approval received',
    expired: 'Call window expired',
    request_changed: 'Request changed or already decided',
  };

  function refreshPhoneApprovalActivity() {
    if (phoneActivityRequest) return phoneActivityRequest;
    const box = $('inbox-phone-approvals');
    phoneActivityRequest = api('/api/phone-pa/approval-activity', undefined, 5000)
      .then(({ calls }) => {
        const key = JSON.stringify(calls);
        if (key !== phoneActivityRenderKey) {
          phoneActivityRenderKey = key;
          const rows = [];
          for (const call of calls) {
            const row = el('div', 'os-item phone-approval-item');
            const body = el('div', 'os-item-main');
            body.append(el('strong', '', `Approval #${call.approval_id}`));
            if (call.detail) body.append(el('p', '', call.detail));
            const stages = el('ol', 'phone-approval-stages');
            stages.append(el('li', 'os-chip is-sky', 'Call queued'));
            if (call.received_at) {
              stages.append(el('li', 'os-chip is-sky', 'Approval received'));
              const action = call.action_status;
              if (phoneActionLabels[action]) {
                const tone = action === 'done' ? '' : ['approved', 'executing'].includes(action) ? ' is-sky' : ' is-warn';
                stages.append(el('li', 'os-chip' + tone, phoneActionLabels[action]));
              }
            } else if (phoneCallLabels[call.call_status]) {
              stages.append(el('li', 'os-chip is-muted', phoneCallLabels[call.call_status]));
            }
            body.append(stages);
            if (call.output) body.append(el('p', '', call.output));
            row.append(body);
            rows.push(row);
          }
          box.replaceChildren(...(rows.length ? rows : [el('p', 'muted', 'No phone approval calls yet.')]));
        }
        const approvalList = $('inbox-approvals');
        let removed = false;
        for (const call of calls) {
          if (!call.received_at) continue;
          const row = approvalList.querySelector(`[data-approval-id="${Number(call.approval_id)}"]`);
          if (row) { row.remove(); removed = true; }
        }
        if (removed) {
          const remaining = approvalList.querySelectorAll('[data-approval-id]').length;
          $('inbox-appr-count').textContent = String(remaining);
          if (!remaining) approvalList.append(el('p', 'muted', 'Nothing waiting for your yes.'));
        }
      }).catch(() => {
        if (phoneActivityRenderKey !== 'unavailable') {
          phoneActivityRenderKey = 'unavailable';
          box.replaceChildren(el('p', 'muted', 'Phone approval activity is unavailable. Refresh to retry.'));
        }
      }).finally(() => { phoneActivityRequest = null; });
    return phoneActivityRequest;
  }

  async function loadInbox() {
    try {
      const [appr, rem, pa] = await Promise.allSettled([api('/api/approvals'), api('/api/reminders'), api('/api/phone-pa')]);
      const aBox = $('inbox-approvals'), aList = appr.status === 'fulfilled' ? (appr.value.approvals || []) : [];
      $('inbox-appr-count').textContent = String(aList.length); aBox.replaceChildren();
      if (!aList.length) aBox.append(el('p', 'muted', 'Nothing waiting for your yes.'));
      for (const a of aList) {
        const row = el('div', 'os-item'), main = el('div', 'os-item-main');
        row.dataset.approvalId = a.id;
        main.append(el('strong', '', `#${a.id} · ${a.action || a.kind || 'Approval'}`), el('p', '', a.summary || a.detail || ''));
        const acts = el('div', 'os-actions');
        const ok = el('button', 'os-btn-primary', 'Approve'); ok.type = 'button'; ok.addEventListener('click', async () => { await sendChat(`approve ${a.id}`); loadInbox(); });
        const no = el('button', 'os-btn', 'Deny'); no.type = 'button'; no.addEventListener('click', async () => { await sendChat(`deny ${a.id}`); loadInbox(); });
        const call = el('button', 'os-btn', 'Call me'); call.type = 'button';
        call.addEventListener('click', async () => {
          call.disabled = true;
          try {
            const result = await api('/api/phone-pa', { action: 'call_approval', approval_id: a.id });
            toast(result.detail);
            await refreshPhoneApprovalActivity();
          } catch (err) { toast(err.message); }
          finally { call.disabled = false; }
        });
        acts.append(ok, no, call); row.append(main, acts); aBox.append(row);
      }
      const rBox = $('inbox-reminders'), rList = rem.status === 'fulfilled' ? (rem.value.reminders || []) : [];
      $('inbox-rem-count').textContent = String(rList.length); rBox.replaceChildren();
      if (!rList.length) rBox.append(el('p', 'muted', 'No due reminders.'));
      for (const r of rList) {
        const row = el('div', 'os-item'), main = el('div', 'os-item-main'); main.append(el('strong', '', r.text || 'Reminder'));
        const btn = el('button', 'os-btn', 'Dismiss'); btn.type = 'button'; btn.addEventListener('click', async () => { await api('/api/reminders/ack', { id: r.id }); loadInbox(); });
        row.append(main, btn); rBox.append(row);
      }
      const cBox = $('inbox-calls'), calls = pa.status === 'fulfilled' ? (pa.value.calls || []) : [];
      $('inbox-call-count').textContent = String(calls.length); cBox.replaceChildren();
      if (!calls.length) cBox.append(el('p', 'muted', 'No Phone PA calls logged yet.'));
      for (const c of calls) {
        const row = el('div', 'os-item'), main = el('div', 'os-item-main');
        main.append(el('strong', '', `${c.caller || 'Caller'} · ${String(c.urgency || 'normal').toUpperCase()}`), el('p', '', c.summary || ''));
        row.append(main); cBox.append(row);
      }
      await refreshPhoneApprovalActivity();
    } catch (err) { toast(err.message); }
  }
  $('inbox-refresh')?.addEventListener('click', loadInbox);
  window.setInterval(() => {
    if (document.body.dataset.room === 'inbox' && !document.hidden) refreshPhoneApprovalActivity();
  }, 2500);

  /* ── Live War Room (Boss + Multi-Agent Team Debate) ─────────────────── */
  let wrState = { active_id: '', active: null, threads: [], available_agents: [] };
  let wrPickedAgents = new Set();

  function buildToolsUsedRow(toolsRaw, extraClass = '') {
    const items = Array.isArray(toolsRaw) ? toolsRaw : [];
    if (!items.length) return null;
    const row = el('div', 'tools-used-row' + (extraClass ? ' ' + extraClass : ''));
    row.append(el('span', 'tools-used-label', 'Tools run'));
    for (const item of items.slice(0, 10)) {
      const name = typeof item === 'string' ? item : (item?.name || item?.tool || '');
      if (!name) continue;
      const failed = typeof item === 'object' && item && (item.ok === false || item.status === 'error' || item.status === 'failed');
      const chip = el('span', 'tools-used-chip' + (failed ? ' is-err' : ''), name);
      if (typeof item === 'object' && item?.summary) chip.title = String(item.summary).slice(0, 200);
      row.append(chip);
    }
    if (items.length > 10) row.append(el('span', 'tools-used-label', `+${items.length - 10} more`));
    return row.children.length > 1 ? row : null;
  }

  function renderWarRoom() {
    const tList = $('wr-thread-list');
    if (tList) {
      tList.replaceChildren();
      if (!(wrState.threads || []).length) {
        tList.append(el('p', 'muted', 'No huddles yet — brief your team on the right.'));
      }
      for (const th of wrState.threads || []) {
        const b = el('button', 'wr-thread-item' + (th.id === wrState.active_id ? ' is-active' : ''));
        b.type = 'button';
        b.append(el('strong', '', th.title || 'Huddle'), el('small', '', `${(th.team || []).length} specialists · ${th.msg_count || 0} msgs`));
        b.addEventListener('click', async () => {
          try { wrState = await api('/api/team-room', { action: 'select', thread_id: th.id }); renderWarRoom(); }
          catch (err) { toast(err.message); }
        });
        tList.append(b);
      }
    }
    const roster = $('wr-roster');
    if (roster) {
      roster.replaceChildren(el('span', 'wr-roster-label', wrPickedAgents.size ? 'Pinned team:' : 'Auto-pick team:'));
      for (const a of wrState.available_agents || []) {
        if (!a.enabled) continue;
        const p = el('button', 'wr-member-pill' + (wrPickedAgents.has(a.id) ? ' is-active' : ''));
        p.type = 'button';
        p.style.setProperty('--m-col', DEPT_COLOR[a.department] || '#3dff9a');
        p.append(el('span', 'dot'), el('span', '', a.name));
        p.addEventListener('click', () => {
          if (wrPickedAgents.has(a.id)) wrPickedAgents.delete(a.id);
          else if (wrPickedAgents.size < 5) wrPickedAgents.add(a.id);
          else toast('Max 5 specialists per huddle.');
          renderWarRoom();
        });
        roster.append(p);
      }
    }
    const act = wrState.active;
    if ($('wr-title')) $('wr-title').textContent = act ? act.title : 'Leadership Huddle';
    const stream = $('wr-stream');
    if (stream) {
      if (!act || !(act.messages || []).length) {
        stream.replaceChildren();
        const emp = el('div', 'wr-empty');
        emp.append(el('div', 'wr-empty-orb', '◆'), el('h2', '', 'Call your team together, Boss'));
        emp.append(el('p', 'muted', 'Pitch a launch, pricing call, marketing move, or risk check. Your specialists debate each other live and propose worker bots for your approval.'));
        const stRow = el('div', 'wr-starters');
        for (const [lbl, txt] of [
          ['Ads vs organic test', 'Should we run paid Instagram ads on a ₹1,499 product this week or test organic reels first?'],
          ['Client discount pushback', 'A client wants a 20% discount and guaranteed Friday delivery. How should we play this?'],
          ['7-day revenue sprint', 'Pick our top 3 revenue priorities for the next 7 days and assign bots for each.'],
        ]) {
          const sb = el('button', 'os-pill-btn', lbl); sb.type = 'button';
          sb.addEventListener('click', () => { if ($('wr-input')) { $('wr-input').value = txt; $('wr-input').focus(); } });
          stRow.append(sb);
        }
        emp.append(stRow); stream.append(emp);
      } else {
        stream.replaceChildren();
        for (const m of act.messages || []) {
          const cls = m.speaker_kind === 'boss' ? 'wr-msg is-boss' : m.speaker_kind === 'zeno' ? 'wr-msg is-zeno' : 'wr-msg';
          const card = el('div', cls);
          card.style.setProperty('--sp-col', m.speaker_kind === 'boss' ? '#3dff9a' : (DEPT_COLOR[m.department] || '#3dff9a'));
          const meta = el('div', 'wr-msg-meta');
          meta.append(el('strong', '', m.speaker_kind === 'boss' ? '◆ BOSS (YOU)' : m.speaker_name));
          if (m.round === 1) meta.append(el('span', 'wr-round-tag', 'Round 1 · Take'));
          else if (m.round === 2) meta.append(el('span', 'wr-round-tag', m.reply_to ? `Round 2 · replying to ${m.reply_to}` : 'Round 2 · Debate'));
          else if (m.speaker_kind === 'zeno') meta.append(el('span', 'wr-round-tag', 'Team Summary'));
          const pbId = m.playbook_id || m.playbook || '';
          if (pbId) meta.append(el('span', 'wr-round-tag wr-playbook-tag', `Playbook · ${pbId}`));
          if (Array.isArray(m.evidence) && m.evidence.length) meta.append(el('span', 'wr-round-tag', `${m.evidence.length} source${m.evidence.length === 1 ? '' : 's'}`));
          card.append(meta, el('div', 'wr-msg-body', m.text || ''));
          const usedRow = buildToolsUsedRow(m.tools_used);
          if (usedRow) card.append(usedRow);
          stream.append(card);
        }
        stream.scrollTop = stream.scrollHeight;
      }
    }
    const sugBox = $('wr-suggested'), sugGrid = $('wr-sug-grid');
    const sugs = act?.suggested_bots || [];
    if (sugBox && sugGrid) {
      sugBox.hidden = !sugs.length;
      sugGrid.replaceChildren();
      sugs.forEach((s, idx) => {
        const sc = el('div', 'wr-sug-card');
        sc.append(el('small', '', s.agent_name || s.agent_id), el('strong', '', s.name), el('p', '', s.task_prompt));
        const btn = el('button', s.deployed ? 'os-btn os-btn-sm' : 'os-btn-primary os-btn-sm', s.deployed ? 'Saved' : 'Save Bot');
        btn.type = 'button'; btn.disabled = Boolean(s.deployed);
        btn.addEventListener('click', async () => {
          try {
            const r = await api('/api/team-room', { action: 'deploy_suggested', thread_id: act.id, index: idx });
            if (r.overview) wrState = r.overview;
            if (r.bots) { botCache = r.bots; updateBotBadges(); }
            renderWarRoom();
            toast(`Saved "${s.name}" under ${s.agent_name || s.agent_id}.`);
          } catch (err) { toast(err.message); }
        });
        sc.append(btn); sugGrid.append(sc);
      });
    }
    const allBtn = $('wr-deploy-all');
    if (allBtn) {
      const pending = sugs.filter(s => !s.deployed).length;
      allBtn.hidden = pending === 0;
      allBtn.textContent = `Save All Suggested Bots (${pending})`;
    }
  }
  async function loadWarRoom() {
    try {
      const [ov, bts] = await Promise.allSettled([api('/api/team-room'), api('/api/bots')]);
      if (ov.status === 'fulfilled') wrState = ov.value;
      if (bts.status === 'fulfilled') { botCache = bts.value; updateBotBadges(); }
      renderWarRoom();
    } catch (err) { toast(err.message); }
  }
  $('wr-new-btn')?.addEventListener('click', () => { wrState.active_id = ''; wrState.active = null; renderWarRoom(); $('wr-input')?.focus(); });
  $('wr-refresh-btn')?.addEventListener('click', loadWarRoom);
  $('wr-clear-btn')?.addEventListener('click', async () => {
    try { wrState = await api('/api/team-room', { action: 'clear', thread_id: '' }); renderWarRoom(); toast('War Room cleared.'); }
    catch (err) { toast(err.message); }
  });
  $('wr-deploy-all')?.addEventListener('click', async () => {
    const act = wrState.active; if (!act) return;
    try {
      const r = await api('/api/team-room', { action: 'deploy_suggested', thread_id: act.id });
      if (r.overview) wrState = r.overview;
      if (r.bots) { botCache = r.bots; updateBotBadges(); }
      renderWarRoom();
      toast(`Saved ${(r.deployed || []).length} worker bot(s).`);
    } catch (err) { toast(err.message); }
  });
  $('wr-form')?.addEventListener('submit', async ev => {
    ev.preventDefault();
    const inp = $('wr-input'), send = $('wr-send-btn');
    const txt = (inp?.value || '').trim();
    if (!txt) return;
    send.disabled = true; send.textContent = 'Debating…';
    try {
      const r = await api('/api/team-room', {
        action: wrState.active_id ? 'reply' : 'discuss',
        thread_id: wrState.active_id || '',
        text: txt,
        agent_ids: wrPickedAgents.size ? Array.from(wrPickedAgents) : null,
      }, 90000);
      inp.value = '';
      if (r.overview) wrState = r.overview;
      renderWarRoom();
      toast('Team huddled & reported back.');
    } catch (err) { toast(err.message); }
    finally { send.disabled = false; send.textContent = 'Brief Team'; }
  });

  /* ── Add Custom Specialist Agent Modal ──────────────────────────────── */
  let pickedAgentColor = '#5cc8ff';
  function openAgentModal() {
    const back = $('agent-modal-backdrop');
    if (!back) return;
    const tplBox = $('agent-tpl-grid');
    if (tplBox) {
      tplBox.replaceChildren();
      for (const tpl of customCache.templates || []) {
        const b = el('button', 'os-pill-btn', `+ ${tpl.name}`);
        b.type = 'button';
        b.addEventListener('click', () => {
          $('ag-name-input').value = tpl.name || '';
          $('ag-role-input').value = tpl.role || '';
          $('ag-dept-select').value = tpl.department || 'research';
          $('ag-mission-input').value = tpl.mission || '';
          $('ag-cues-input').value = (tpl.cues || []).join(', ');
          pickedAgentColor = tpl.color || '#5cc8ff';
          document.querySelectorAll('.ag-swatch').forEach(s => s.classList.toggle('is-selected', s.dataset.col === pickedAgentColor));
        });
        tplBox.append(b);
      }
    }
    const swBox = $('ag-swatches');
    if (swBox) {
      swBox.replaceChildren();
      for (const hex of customCache.colors || ['#3dff9a', '#5cc8ff', '#b08dff', '#ffbe6b', '#ff7ea8', '#55ead4']) {
        const s = el('button', 'ag-swatch' + (hex === pickedAgentColor ? ' is-selected' : ''));
        s.type = 'button'; s.dataset.col = hex; s.style.background = hex; s.setAttribute('aria-label', `Color ${hex}`);
        s.addEventListener('click', () => {
          pickedAgentColor = hex;
          document.querySelectorAll('.ag-swatch').forEach(x => x.classList.toggle('is-selected', x.dataset.col === hex));
        });
        swBox.append(s);
      }
    }
    $('ag-name-input').value = ''; $('ag-role-input').value = '';
    $('ag-mission-input').value = ''; $('ag-cues-input').value = '';
    $('ag-show-orb').checked = true;
    back.hidden = false; $('ag-name-input').focus();
  }
  $('team-add-agent-btn')?.addEventListener('click', openAgentModal);
  $('agent-modal-close')?.addEventListener('click', () => { $('agent-modal-backdrop').hidden = true; });
  $('agent-cancel-btn')?.addEventListener('click', () => { $('agent-modal-backdrop').hidden = true; });
  $('agent-modal-form')?.addEventListener('submit', async ev => {
    ev.preventDefault();
    const cues = $('ag-cues-input').value.split(',').map(x => x.trim()).filter(Boolean);
    try {
      const r = await api('/api/custom-agents', {
        action: 'add',
        name: $('ag-name-input').value.trim(),
        role: $('ag-role-input').value.trim(),
        department: $('ag-dept-select').value,
        lane: $('ag-lane-select').value,
        mission: $('ag-mission-input').value.trim(),
        cues,
        color: pickedAgentColor,
        show_orb: $('ag-show-orb').checked,
      });
      customCache = { custom_agents: r.custom_agents || [], templates: r.templates || customCache.templates, colors: r.colors || customCache.colors };
      syncCustomHeads();
      const added = HEADS.findIndex(h => h.id === r.agent?.id);
      if (added >= 0) selectHead(added);
      $('agent-modal-backdrop').hidden = true;
      toast(`Added "${r.agent?.name || 'Agent'}" to your team & constellation.`);
      loadTeam();
    } catch (err) { toast(err.message); }
  });

  /* ── Team, 4-Tier Org Chart, Worker Bots & Phone PA ─────────────────── */
  let simSid = 'sim-' + Date.now();
  async function openBotModal(defaultAgentId = 'operator') {
    try { agentListCache = (await api('/api/agents/state')).agents || []; }
    catch (err) { return toast(err.message); }
    if (!agentListCache.some(a => a.id === defaultAgentId)) return toast('Specialist unavailable. Check Team & Bots.');
    const back = $('bot-modal-backdrop'), sel = $('bot-parent-select');
    if (!back || !sel) return;
    const list = agentListCache;
    sel.replaceChildren();
    for (const a of list) {
      const opt = el('option', '', `${a.name || a.id} (${a.department || 'team'})`);
      opt.value = a.id; sel.append(opt);
    }
    if (defaultAgentId && list.some(a => a.id === defaultAgentId)) sel.value = defaultAgentId;
    const renderPresets = () => {
      const box = $('bot-preset-chips'); if (!box) return;
      box.replaceChildren();
      const presets = (botCache.presets?.[sel.value] || []).filter(p =>
        !workers().some(b => b.agent_id === sel.value && b.task_prompt === p.task_prompt));
      for (const p of presets) {
        const b = el('button', 'os-pill-btn', `⚡ ${p.name}`); b.type = 'button';
        b.addEventListener('click', () => { $('bot-name-input').value = p.name; $('bot-task-input').value = p.task_prompt; });
        box.append(b);
      }
    };
    sel.onchange = renderPresets;
    renderPresets();
    $('bot-name-input').value = ''; $('bot-task-input').value = '';
    back.hidden = false; $('bot-name-input').focus();
  }
  $('team-deploy-btn')?.addEventListener('click', () => openBotModal('marketer'));
  $('bot-modal-close')?.addEventListener('click', () => { $('bot-modal-backdrop').hidden = true; });
  $('bot-cancel-btn')?.addEventListener('click', () => { $('bot-modal-backdrop').hidden = true; });
  $('bot-modal-form')?.addEventListener('submit', async ev => {
    ev.preventDefault();
    try {
      const r = await api('/api/bots', { action: 'deploy', agent_id: $('bot-parent-select').value, name: $('bot-name-input').value.trim(), task_prompt: $('bot-task-input').value.trim() });
      if (r.summary) { botCache = r.summary; updateBotBadges(); }
      $('bot-modal-backdrop').hidden = true;
      toast(`Saved "${r.bot?.name || 'Bot'}" under ${r.bot?.agent_name || 'agent'}.`);
      loadTeam();
    } catch (err) { toast(err.message); }
  });

  function renderOrgChart(agents) {
    const root = $('org-chart-root'); if (!root) return;
    root.replaceChildren();
    const t0 = el('div'); t0.append(el('div', 'org-tier-label', 'Supreme Command'));
    const r0 = el('div', 'org-row');
    const boss = el('div', 'org-card is-boss');
    boss.append(el('strong', '', $('os-boss-label')?.textContent || 'YOU · BOSS'), el('small', '', 'Final approval · chairs War Room'));
    boss.style.cursor = 'pointer'; boss.addEventListener('click', () => openRoom('warroom'));
    r0.append(boss); t0.append(r0);

    const t1 = el('div'); t1.append(el('div', 'org-tier-label', 'Executive Core'));
    const r1 = el('div', 'org-row');
    const core = el('div', 'org-card is-core'); core.append(el('strong', '', 'ZENO CORE'), el('small', '', 'Routes, supervises & synthesizes team'));
    r1.append(core); t1.append(r1);

    const t2 = el('div'); t2.append(el('div', 'org-tier-label', 'Department Heads'));
    const r2 = el('div', 'org-row');
    HEADS.slice(1).forEach(h => {
      const c = el('div', 'org-card'); c.style.setProperty('--org-col', h.hex);
      const bc = headBotCount(h);
      c.append(el('strong', '', h.name), el('small', '', h.role));
      if (bc > 0) c.append(el('span', 'org-bot-pill', `${bc} bot${bc === 1 ? '' : 's'}`));
      c.addEventListener('click', () => { openRoom('command'); selectHead(HEADS.indexOf(h)); });
      c.style.cursor = 'pointer'; r2.append(c);
    });
    t2.append(r2);

    const t3 = el('div'); t3.append(el('div', 'org-tier-label', `Active Specialists & Worker Bots (${agents.filter(a => a.enabled).length}/${agents.length} ON · ${workers().length} Bots)`));
    const r3 = el('div', 'org-row');
    agents.forEach(a => {
      const c = el('div', 'org-card' + (a.enabled ? '' : ' is-off'));
      c.style.setProperty('--org-col', DEPT_COLOR[a.department_id || a.department] || '#3dff9a');
      const bc = workerCount(a.id);
      c.append(el('strong', '', a.name || a.id), el('small', '', `${a.lane || 'auto'} · ${a.enabled ? 'ON' : 'PAUSED'}`));
      if (bc > 0) c.append(el('span', 'org-bot-pill', `${bc} bot${bc === 1 ? '' : 's'}`));
      c.tabIndex = 0; c.setAttribute('role', 'button');
      const showWorker = () => {
        document.querySelector('[data-team-tab="agents"]').click();
        const target = Array.from($('team-agents-grid').children).find(node => node.dataset.agent === a.id);
        if (target) { target.focus({preventScroll:true}); target.scrollIntoView({block:'center'}); }
      };
      c.addEventListener('click', showWorker);
      c.addEventListener('keydown', ev => { if (['Enter',' '].includes(ev.key)) { ev.preventDefault(); showWorker(); } });
      r3.append(c);
    });
    t3.append(r3);
    root.append(t0, el('div', 'org-connector'), t1, el('div', 'org-connector'), t2, el('div', 'org-connector'), t3);
  }

  async function loadTeam() {
    try {
      const [ag, pa, bp, bts] = await Promise.allSettled([api('/api/agents/state'), api('/api/phone-pa'), api('/api/brand-profile'), api('/api/bots')]);
      if (bts.status === 'fulfilled' && bts.value) { botCache = bts.value; updateBotBadges(); }
      if (ag.status === 'rejected' || !ag.value?.agents?.length) {
        $('org-chart-root').replaceChildren(el('p','muted','Specialists could not load.'), actionButton('Retry',loadTeam));
      } else {
        const list = ag.value.agents || [];
        agentListCache = list;
        if ($('team-stat-on')) $('team-stat-on').textContent = `${list.filter(a => a.enabled).length}/${list.length}`;
        renderOrgChart(list);
        const grid = $('team-agents-grid'); grid.replaceChildren();
        const botsAll = workers();
        for (const a of list) {
          const card = el('div', 'spec-card'); card.dataset.agent = a.id; card.tabIndex = -1;
          card.style.setProperty('--sp-col', a.color || DEPT_COLOR[a.department_id || a.department] || '#3dff9a');
          const head = el('div', 'spec-head'), titleWrap = el('div', 'spec-title');
          const h2 = el('h2', '', a.name || a.id);
          if (a.custom) h2.append(el('span', 'os-chip', 'Custom'));
          const myBots = botsAll.filter(b => b.agent_id === a.id);
          if (myBots.length) h2.append(el('span', 'os-chip is-sky', `${myBots.length} bot${myBots.length === 1 ? '' : 's'}`));
          const meta = el('div', 'spec-meta');
          meta.append(el('span', 'os-chip is-muted', a.department || 'team'), el('span', a.lane === 'escalate' ? 'os-chip is-warn' : 'os-chip', a.lane || 'auto'));
          const pbId = a.playbook_id || a.playbook || '';
          if (pbId) meta.append(el('span', 'os-chip spec-playbook-chip', `Playbook · ${pbId}`));
          if (a.memory_domain) meta.append(el('span', 'os-chip is-muted', `mem: ${a.memory_domain}`));
          titleWrap.append(h2, meta);

          const acts = el('div', 'os-actions');
          const deployBtn = el('button', 'os-btn os-btn-sm', '+ Bot'); deployBtn.type = 'button';
          deployBtn.addEventListener('click', () => openBotModal(a.id));
          if (a.custom) {
            const rmAg = el('button', 'os-btn os-btn-danger os-btn-sm', 'Remove'); rmAg.type = 'button';
            rmAg.addEventListener('click', async () => {
              try {
                const rr = await api('/api/custom-agents', { action: 'delete', id: a.id });
                customCache = { custom_agents: rr.custom_agents || [], templates: rr.templates || customCache.templates, colors: rr.colors || customCache.colors };
                syncCustomHeads(); loadTeam();
                toast(`Removed ${a.name}`, async () => {
                  const res = await api('/api/custom-agents', { action: 'restore', agent: rr.removed });
                  customCache = { custom_agents: res.custom_agents || [], templates: res.templates || customCache.templates, colors: res.colors || customCache.colors };
                  syncCustomHeads(); loadTeam();
                });
              } catch (err) { toast(err.message); }
            });
            acts.append(rmAg);
          }
          const toggle = el('button', a.enabled ? 'os-btn-primary os-btn-sm' : 'os-btn os-btn-sm', a.enabled ? 'ON' : 'OFF');
          toggle.type = 'button'; if (a.protected) toggle.disabled = true;
          toggle.addEventListener('click', async () => {
            try { await api('/api/agents/state', { id: a.id, enabled: !a.enabled }); }
            catch (err) { return toast(err.message); }
            toast(`${a.name} ${!a.enabled ? 'enabled' : 'paused'}.`);
            if (a.custom) {
              const ca = await api('/api/custom-agents');
              customCache = ca; syncCustomHeads();
            }
            loadTeam();
          });
          acts.append(deployBtn, toggle);
          head.append(titleWrap, acts);
          card.append(head, el('p', 'muted', a.mission || a.role || ''));
          const belt = Array.isArray(a.tools) ? a.tools.filter(Boolean) : [];
          if (belt.length) {
            const tRow = el('div', 'spec-tools');
            tRow.append(el('span', 'spec-tools-label', 'Tool belt'));
            for (const toolName of belt.slice(0, 8)) tRow.append(el('span', 'tool-belt-chip', String(toolName)));
            if (belt.length > 8) {
              const more = el('span', 'os-chip is-muted', `+${belt.length - 8}`);
              more.title = belt.slice(8).join(', ');
              tRow.append(more);
            }
            card.append(tRow);
          }

          const presets = (botCache.presets?.[a.id] || []).filter(p => !myBots.some(b => b.task_prompt === p.task_prompt));
          if (presets.length) {
            const prRow = el('div', 'spec-presets');
            for (const p of presets) {
              const pb = el('button', 'os-pill-btn', `+ ${p.name}`); pb.type = 'button';
              pb.addEventListener('click', async () => {
                try {
                  const r = await api('/api/bots', { action: 'deploy', agent_id: a.id, name: p.name, task_prompt: p.task_prompt, source: 'preset' });
                  if (r.summary) { botCache = r.summary; updateBotBadges(); }
                  toast(`Saved ${p.name} under ${a.name}.`);
                  loadTeam();
                } catch (err) { toast(err.message); }
              });
              prRow.append(pb);
            }
            card.append(prRow);
          }

          if (myBots.length) {
            const bList = el('div', 'spec-bots-list');
            for (const b of myBots) {
              const row = el('div', 'bot-row');
              const top = el('div', 'bot-row-top'), nm = el('div', 'bot-row-name');
              nm.append(el('span', `bot-dot is-${b.status || 'idle'}`), el('strong', '', b.name));
              if (b.starter) nm.append(el('span','os-chip is-muted','Default'));
              const bChip = el('span', b.status === 'failed' ? 'os-chip is-warn' : b.status === 'stopped' ? 'os-chip is-muted' : 'os-chip is-sky', `${b.status || 'idle'}${b.runs_count ? ` · ${b.runs_count}x` : ''}`);
              top.append(nm, bChip);
              row.append(top, el('p', 'bot-task-preview', b.task_prompt));
              if (b.last_output) row.append(el('div', 'bot-output', (b.last_error ? 'Previous result: ' : '') + b.last_output));
              const botTools = buildToolsUsedRow(b.tools_used || b.last_tools_used, 'bot-row-tools');
              if (botTools) row.append(botTools);
              if (b.last_error) row.append(el('div', 'bot-output', `Error: ${b.last_error}`));
              const bActs = el('div', 'bot-actions');
              const runBtn = el('button', 'os-btn-primary os-btn-sm', '▶ Run'); runBtn.type = 'button'; runBtn.disabled = !a.enabled || ['stopped','running'].includes(b.status);
              const input = el('textarea','bot-input'); input.rows = 2; input.maxLength = 1200;
              input.placeholder = 'Optional context for this run'; input.setAttribute('aria-label', 'Context for ' + b.name);
              row.append(input);
              runBtn.addEventListener('click', async () => {
                runBtn.disabled = true; runBtn.textContent = 'Running…';
                try {
                  const r = await api('/api/bots', { action: 'run', id: b.id, input:input.value.trim() }, 60000);
                  if (r.summary) { botCache = r.summary; updateBotBadges(); }
                  toast(r.ok ? `${b.name} finished.` : (r.error || 'Bot run failed.'));
                  loadTeam();
                } catch (err) { toast(err.message); runBtn.disabled = false; runBtn.textContent = '▶ Run'; }
              });
              const togBtn = el('button', 'os-btn os-btn-sm', b.status === 'stopped' ? 'Resume' : 'Pause'); togBtn.type = 'button';
              togBtn.addEventListener('click', async () => {
                try { const r = await api('/api/bots', { action: 'toggle', id: b.id }); if (r.summary) { botCache = r.summary; updateBotBadges(); } loadTeam(); }
                catch (err) { toast(err.message); }
              });
              const delBtn = el('button', 'os-btn os-btn-danger os-btn-sm', 'Remove'); delBtn.type = 'button';
              delBtn.addEventListener('click', async () => {
                try {
                  const r = await api('/api/bots', { action: 'delete', id: b.id });
                  if (r.summary) { botCache = r.summary; updateBotBadges(); }
                  loadTeam();
                  toast(`Removed ${b.name}`, async () => {
                    const rr = await api('/api/bots', { action: 'restore', bot: r.removed });
                    if (rr.summary) { botCache = rr.summary; updateBotBadges(); }
                    loadTeam();
                  });
                } catch (err) { toast(err.message); }
              });
              bActs.append(runBtn, togBtn);
              if (!b.starter) bActs.append(delBtn);
              row.append(bActs); bList.append(row);
            }
            card.append(bList);
          }
          grid.append(card);
        }
      }
      if (pa.status === 'fulfilled') {
        const s = pa.value.settings || {}, r = pa.value.readiness || {};
        $('os-pa-mode').value = s.mode || 'off'; $('os-pa-owner').value = s.owner_name || '';
        $('os-pa-hours').value = s.working_hours || '09:00-18:00'; $('os-pa-phone').value = s.owner_phone || '';
        $('pa-chip').textContent = r.live_ready ? 'Live ready' : 'Simulation ready';
        $('pa-chip').classList.toggle('is-warn', !r.live_ready);
        if ($('pa-note')) $('pa-note').textContent = r.mode_note || '';
        $('os-pa-disclosure').textContent = `Opening line: "${pa.value.disclosure_preview || ''}"`;
      }
      if (bp.status === 'fulfilled') {
        const p = bp.value.profile || {};
        $('os-bp-org').value = p.org_name || ''; $('os-bp-curr').value = p.currency || 'USD';
        $('os-bp-tone').value = p.tone || 'warm'; $('os-bp-len').value = p.reply_length || 'balanced';
        $('os-bp-offer').value = p.offer || ''; $('os-bp-sig').value = p.signature || '';
      }
    } catch (err) { toast(err.message); }
  }
  $('os-pa-form')?.addEventListener('submit', async ev => {
    ev.preventDefault();
    try { await api('/api/phone-pa', { action: 'save_settings', mode: $('os-pa-mode').value, owner_name: $('os-pa-owner').value.trim(), working_hours: $('os-pa-hours').value.trim(), owner_phone: $('os-pa-phone').value.trim() }); toast('Phone PA saved.'); loadTeam(); }
    catch (err) { toast(err.message); }
  });
  $('os-pa-test-call')?.addEventListener('click', async () => {
    const out = $('os-pa-out'); out.hidden = false; out.textContent = 'Preparing notification call…';
    try { const r = await api('/api/phone-pa', { action: 'call_owner', approval_id: 'test-1', summary: 'Approve urgent client quote', owner_phone: $('os-pa-phone').value.trim() }); out.textContent = `[${r.mode}] ${r.detail || ''}\n${r.script || ''}`; }
    catch (err) { out.textContent = err.message; }
  });
  $('os-pa-sim')?.addEventListener('submit', async ev => {
    ev.preventDefault();
    const out = $('os-pa-out'); out.hidden = false; out.textContent = 'Thinking…';
    try { const r = await api('/api/phone-pa', { action: 'simulate_turn', call_sid: simSid, caller: $('os-pa-caller').value.trim() || 'Caller', text: $('os-pa-text').value.trim() }); out.textContent = `[${r.rule} | ${r.urgency}] Zeno: ${r.reply}`; $('os-pa-text').value = ''; if (r.end_call) simSid = 'sim-' + Date.now(); }
    catch (err) { out.textContent = err.message; }
  });
  $('os-pa-end')?.addEventListener('click', async () => {
    const r = await api('/api/phone-pa', { action: 'end_call', call_sid: simSid });
    const out = $('os-pa-out'); out.hidden = false; out.textContent = r.call?.summary || r.detail || 'Closed.'; simSid = 'sim-' + Date.now();
  });
  $('os-brand-form')?.addEventListener('submit', async ev => {
    ev.preventDefault();
    try { await api('/api/brand-profile', { org_name: $('os-bp-org').value.trim(), currency: $('os-bp-curr').value, tone: $('os-bp-tone').value, reply_length: $('os-bp-len').value, offer: $('os-bp-offer').value.trim(), signature: $('os-bp-sig').value.trim() }); $('os-bp-status').textContent = 'Saved.'; toast('Brand profile saved.'); }
    catch (err) { $('os-bp-status').textContent = err.message; }
  });

  /* ── Voice, Inference Routing, Keys & Devices ───────────────────────── */
  let kokoroAudio = null;
  let kokoroCtx = null;
  async function loadVoice() {
    try {
      const v = await api('/api/voice');
      const voices = v.kokoro_voices || [], curProf = v.current || 'zeno', kokoroOverride = v.kokoro_override || '';
      const curId = v.kokoro_voice || 'am_michael', curSpeed = Number(v.kokoro_speed || 1.04);
      const ready = Boolean(v.kokoro_ready), usingStudio = !kokoroOverride;
      $('os-voice-engine-chip').textContent = usingStudio ? 'Studio HD (Edge)' : (ready ? 'Kokoro offline' : 'Checking…');
      $('os-voice-engine-chip').classList.toggle('is-warn', !usingStudio && !ready);
      $('os-speed-range').value = String(curSpeed); $('os-speed-val').textContent = `${curSpeed.toFixed(2)}×`;
      const studioDefs = [
        { id: 'zeno', label: 'Brian · Studio HD', style: 'US Male · Warm, natural, conversational' },
        { id: 'zeno_oliver', label: 'Oliver · Studio HD', style: 'UK Male · Crisp, calm, composed' },
        { id: 'zeno_emily', label: 'Emily · Studio HD', style: 'IE Female · Clear, direct, natural' },
      ];
      const sGrid = $('os-studio-grid');
      if (sGrid) {
        sGrid.replaceChildren();
        for (const p of studioDefs) {
          const btn = el('button', 'voice-card' + (usingStudio && curProf === p.id ? ' is-selected' : '')); btn.type = 'button';
          btn.append(el('strong', '', p.label), el('span', '', p.style));
          btn.addEventListener('click', async () => { try { await api('/api/voice/set', { profile: p.id }); toast(`Switched to ${p.label}`); loadVoice(); } catch (err) { toast(err.message); } });
          sGrid.append(btn);
        }
      }
      const activeLabel = usingStudio ? (studioDefs.find(x => x.id === curProf)?.label.split(' ')[0] || 'Brian') : (voices.find(x => x.id === curId)?.label.split(' ')[0] || curId);
      $('os-voice-chip').textContent = `Voice · ${activeLabel}`;
      const grid = $('os-kokoro-grid'); grid.replaceChildren();
      for (const k of voices) {
        const btn = el('button', 'voice-card' + (!usingStudio && k.id === curId ? ' is-selected' : '')); btn.type = 'button';
        btn.append(el('strong', '', k.label || k.id), el('span', '', k.style || k.lang || ''));
        btn.addEventListener('click', async () => { try { await api('/api/voice/settings', { voice: k.id }); toast(`Switched to offline ${k.label}.`); loadVoice(); } catch (err) { toast(err.message); } });
        grid.append(btn);
      }
    } catch (err) { $('os-voice-status').textContent = err.message; }
  }
  $('os-speed-range')?.addEventListener('input', () => { $('os-speed-val').textContent = `${Number($('os-speed-range').value).toFixed(2)}×`; });
  $('os-speed-range')?.addEventListener('change', async () => {
    try { await api('/api/voice/settings', { speed: Number($('os-speed-range').value) }); toast(`Speed set to ${Number($('os-speed-range').value).toFixed(2)}×`); } catch (err) { toast(err.message); }
  });
  $('os-voice-preview')?.addEventListener('click', async () => {
    $('os-voice-status').textContent = 'Synthesizing sample…';
    try {
      const r = await api('/api/voice/preview', {}, 45000);
      if (r.wav_b64) {
        if (kokoroAudio) kokoroAudio.pause();
        if (kokoroCtx) { try { kokoroCtx.close(); } catch {} kokoroCtx = null; }
        audioReact.previewAnalyser = null; audioReact.previewBins = null; audioReact.previewActive = false; audioReact.previewLevel = 0;
        kokoroAudio = new Audio('data:audio/wav;base64,' + r.wav_b64);
        try {
          const AC = window.AudioContext || window.webkitAudioContext;
          if (AC) {
            kokoroCtx = new AC();
            const src = kokoroCtx.createMediaElementSource(kokoroAudio);
            const an = kokoroCtx.createAnalyser(); an.fftSize = 256;
            src.connect(an); an.connect(kokoroCtx.destination);
            audioReact.previewAnalyser = an;
            audioReact.previewBins = new Uint8Array(an.frequencyBinCount);
            audioReact.previewActive = true;
          }
        } catch {}
        const endPreview = () => {
          audioReact.previewActive = false; audioReact.previewAnalyser = null; audioReact.previewBins = null; audioReact.previewLevel = 0;
          if (kokoroCtx) { try { kokoroCtx.close(); } catch {} kokoroCtx = null; }
          setState('idle', 'READY');
        };
        setState('speaking', 'SPEAKING');
        kokoroAudio.onended = endPreview;
        kokoroAudio.onerror = endPreview;
        await kokoroAudio.play();
        $('os-voice-status').textContent = `Played via ${r.engine || 'voice engine'}.`;
      }
      else $('os-voice-status').textContent = 'No audio returned.';
    } catch (err) {
      $('os-voice-status').textContent = err.message;
      audioReact.previewActive = false; audioReact.previewAnalyser = null; audioReact.previewBins = null; audioReact.previewLevel = 0;
      setState('idle', 'READY');
    }
  });
  function providerRow(id, masked, custom) {
    const row = el('details', 'key-row');
    const saved = Boolean(masked) && !String(masked).includes('missing');
    const summary = el('summary'), name = providerNames[id] || id;
    summary.append(el('strong', '', name), el('span', saved ? 'os-chip is-sky' : 'os-chip is-muted', saved ? 'Key saved' : 'No key'));
    row.append(summary);
    const form = el('form', 'os-form');
    const guide = providerGuides[id];
    if (guide) form.append(el('p', 'muted', guide[1]), guideLink('Open provider console', guide[0]));
    const field = (label, type, value = '') => {
      const wrap = el('label', '', label), input = el('input');
      input.type = type; input.autocomplete = 'off'; input.spellcheck = false; input.value = value;
      input.required = true; wrap.append(input); form.append(wrap);
      return input;
    };
    const url = id === 'custom' && field('Base URL', 'url', custom?.base_url || '');
    const model = id === 'custom' && field('Model ID', 'text', custom?.model || '');
    const key = field('API key', 'password');
    if (saved && url) key.required = false;
    key.placeholder = key.required ? 'Paste a new key' : 'Leave blank to keep saved key';
    const submit = el('button', 'os-btn-primary', url ? 'Save endpoint' : 'Save key');
    const result = el('p', 'muted'); result.setAttribute('role', 'status');
    form.append(submit, result); row.append(form);
    row.addEventListener('toggle', () => { if (!row.open) key.value = ''; });
    form.addEventListener('submit', async ev => {
      ev.preventDefault();
      const payload = {provider:id, key:key.value.trim()};
      if (url) Object.assign(payload, {base_url:url.value.trim(), model:model.value.trim()});
      if (key.required && !payload.key) return;
      submit.disabled = true; key.value = '';
      try {
        const data = await api('/api/keys', payload);
        row.replaceWith(providerRow(id, data.status[id], data.custom));
        $('os-keys-out').hidden = true;
        toast(name + ' saved locally. Access has not been tested.');
      } catch (err) { result.textContent = err.message; }
      finally { submit.disabled = false; }
    });
    return row;
  }
  async function loadLocalModels() {
    const menu = $('lm-model'), note = $('lm-note');
    $('lm-save').disabled = $('lm-refresh').disabled = true;
    menu.replaceChildren();
    note.textContent = 'Checking Ollama on this computer…';
    try {
      const {models = [], selected} = await api('/api/local-models');
      menu.replaceChildren(...models.map(name => new Option(name,name)));
      if (models.includes(selected)) menu.value = selected;
      $('lm-save').disabled = !models.length;
      note.textContent = !models.length ? 'No compatible chat models found. Install one in Ollama, then refresh.'
        : models.includes(selected) ? 'Selected · ' + selected : 'Choose a replacement for ' + selected;
    } catch (err) { note.textContent = err.message; }
    finally { $('lm-refresh').disabled = false; }
  }
  $('lm-refresh').onclick = loadLocalModels;
  $('lm-install').onclick = async () => {
    const button = $('lm-install'), progress = $('lm-progress');
    button.disabled = true;
    progress.textContent = 'Downloading with Ollama. This can take several minutes.';
    try {
      const result = await api('/api/local-models/install', {}, 930000);
      progress.textContent = 'Installed and selected ' + result.selected;
      await loadLocalModels();
    } catch (error) { progress.textContent = error.message; }
    finally { button.disabled = false; }
  };
  $('lm-save').onclick = async () => {
    $('lm-save').disabled = true;
    try {
      const data = await api('/api/local-models',{model:$('lm-model').value});
      $('lm-note').textContent = 'Saved for local chat · ' + data.selected;
    } catch (err) { $('lm-note').textContent = err.message; }
    finally { $('lm-save').disabled = false; }
  };

  $('gpu-export').onclick = () => {
    const task = $('gpu-task').value.trim();
    if (!task) { $('gpu-note').textContent = 'Enter a task first.'; return; }
    // Treat the prompt strictly as data, including notebook magic and multiline input.
    const bytes = new TextEncoder().encode(task);
    const encoded = btoa(String.fromCharCode(...bytes));
    const cell = source => ({cell_type:'code',metadata:{},execution_count:null,outputs:[],source});
    const notebook = {
      nbformat:4, nbformat_minor:4,
      metadata:{accelerator:'GPU',kernelspec:{name:'python3',display_name:'Python 3'}},
      cells:[
        {cell_type:'markdown',metadata:{},source:'## Zeno · Interactive GPU task\nChoose a GPU runtime (T4 if available). The task text is embedded in this file. The model downloads from Hugging Face. No account keys are required. Review the answer before saving.'},
        cell("import torch, base64\nif not torch.cuda.is_available():\n    raise RuntimeError('Choose a GPU runtime in Colab or try again later.')\nprint(torch.cuda.get_device_name(0))\ntask = base64.b64decode('" + encoded + "').decode('utf-8')\nprint(task)"),
        cell("from transformers import AutoTokenizer, AutoModelForCausalLM\nmodel_id = 'Qwen/Qwen2.5-1.5B-Instruct'\ntok = AutoTokenizer.from_pretrained(model_id)\nmodel = AutoModelForCausalLM.from_pretrained(model_id, torch_dtype=torch.float16, use_safetensors=True).to('cuda').eval()"),
        cell("prompt = tok.apply_chat_template([dict(role='user', content=task)], tokenize=False, add_generation_prompt=True)\ninputs = tok(prompt, return_tensors='pt').to('cuda')\nwith torch.inference_mode():\n    output = model.generate(**inputs, max_new_tokens=768, do_sample=False)\nanswer = tok.decode(output[0, inputs.input_ids.shape[1]:], skip_special_tokens=True)\nprint(answer)"),
        cell("from pathlib import Path\nfrom google.colab import files\nPath('zeno-result.txt').write_text(answer, encoding='utf-8')\nfiles.download('zeno-result.txt')")
      ]
    };
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([JSON.stringify(notebook)],{type:'application/x-ipynb+json'}));
    link.download = 'Zeno-GPU.ipynb';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href),30000);
    $('gpu-note').textContent = 'Notebook prepared locally. Upload it only if you want to share this task with Colab.';
  };
  $('gpu-import').onchange = async event => {
    const file = event.target.files[0], output = $('gpu-output');
    output.hidden = true;
    output.textContent = '';
    if (!file) return;
    try {
      if (file.size > 256000 || !/\.txt$/i.test(file.name)) throw new Error('Choose a .txt result under 256 KB.');
      output.textContent = await file.text();
      output.hidden = false;
      $('gpu-note').textContent = 'Local preview only. No commands were run.';
    } catch (err) { $('gpu-note').textContent = err.message; }
  };

  /* ── Dual-GPU Cloud Cluster Bridge (gpu_primary + gpu_worker) ──────── */
  const GPU_SLOTS = {
    gpu_primary: {
      prefix: 'gpu-primary',
      provider: 'custom',
      defaultModel: 'qwen4-35b-a3b-q4_k_m',
      metaFallback: 'Qwen4-35B-A3B Q4_K_M + Vision or dense 32B',
      label: 'GPU 1 · Flagship Brain',
    },
    gpu_worker: {
      prefix: 'gpu-worker',
      provider: 'gpu_worker',
      defaultModel: 'qwen2.5vl:7b',
      metaFallback: 'LLM specialist or async /media/jobs worker',
      label: 'GPU 2 · Parallel Worker / Media',
    },
  };
  const gpuHealthState = { gpu_primary: null, gpu_worker: null };
  let activeZenoMode = '';

  function renderZenoMode(mode) {
    activeZenoMode = mode || '';
    document.querySelectorAll('[data-zeno-mode]').forEach(btn => {
      const on = btn.dataset.zenoMode === activeZenoMode;
      btn.classList.toggle('is-active', on);
      btn.setAttribute('aria-pressed', String(on));
    });
    const isPower = activeZenoMode === 'power';
    $('local-web-toggle').disabled = mode === 'local';
    if (!isPower) $('gpu-pair-code').value = '';
    const inp = $('gpu-pair-code'), pbtn = $('gpu-pair-btn'), hint = $('zeno-mode-hint');
    for (const id of ['gpu-for-chat','gpu-for-heavy']) $(id).disabled = !isPower;
    if (inp) inp.disabled = !isPower;
    if (pbtn) pbtn.disabled = !isPower;
    if (hint) {
      hint.textContent = isPower
        ? 'Power active · Cloud GPUs enabled and notebook downloads include a single-use ZP1 code.'
        : activeZenoMode === 'local'
          ? 'Local active · All inference stays offline on this laptop.'
          : 'Switch to Power to unlock Cloud GPUs and single-use ZP1 notebook pairing.';
    }
  }

  document.querySelectorAll('[data-zeno-mode]').forEach(btn => {
    btn.addEventListener('click', async () => {
      const chosen = btn.dataset.zenoMode;
      btn.disabled = true;
      try {
        const res = await api('/api/zeno-mode', { mode: chosen });
        renderZenoMode(res.zeno_mode);
        guideMode(chosen);
        toast(`Mode set to ${chosen[0].toUpperCase() + chosen.slice(1)}.`);
        loadKeys();
      } catch (err) { toast(err.message); }
      finally { btn.disabled = false; }
    });
  });

  $('gpu-pair-form')?.addEventListener('submit', async ev => {
    ev.preventDefault();
    const inp = $('gpu-pair-code'), btn = $('gpu-pair-btn'), status = $('gpu-pair-status');
    const code = (inp?.value || '').trim();
    if (!code) { if (status) status.textContent = 'Paste the ZP1.k / ZP1.c / ZP1.m code from your notebook.'; return; }
    if (btn) btn.disabled = true;
    if (inp) inp.value = '';
    if (status) status.textContent = 'Redeeming single-use pairing code…';
    try {
      const res = await api('/api/gpu/pair', { code }, 65000);
      const slotLabel = res.slot === 'gpu_worker' ? 'GPU 2' : 'GPU 1';
      if (status) status.textContent = `Paired ${slotLabel} · ${res.mode || 'online'}${res.model ? ` (${res.model})` : ''}.`;
      toast(`${slotLabel} paired via one-time code.`);
      await loadKeys(res);
    } catch (err) {
      if (status) status.textContent = err.message;
    } finally {
      if (btn) btn.disabled = activeZenoMode !== 'power';
    }
  });

  function renderGpuHealth(slotId, health, cfg = {}) {
    const meta = GPU_SLOTS[slotId];
    if (!meta) return;
    gpuHealthState[slotId] = health || null;
    const pill = $(`${meta.prefix}-health-pill`);
    const badge = $(`${meta.prefix}-model-badge`);
    const info = $(`${meta.prefix}-health-meta`);
    const configured = Boolean(cfg?.base_url);
    if (pill) {
      let label = !configured ? 'Not set up' : !health ? 'Saved - unchecked' : 'Offline';
      pill.classList.remove('is-warn', 'is-sky', 'is-muted');
      if (health && health.ok) {
        if (health.mode === 'media') {
          label = 'Media Ready';
          pill.classList.add('is-sky');
        } else if (health.mode === 'llm' && health.vision) {
          label = 'LLM + Vision';
        } else if (health.mode === 'llm') {
          label = 'LLM Ready';
        } else {
          label = 'Connected';
        }
      } else {
        pill.classList.add(configured ? 'is-warn' : 'is-muted');
      }
      pill.textContent = label;
    }
    if (badge) {
      badge.textContent = health?.model || cfg?.model || 'No model';
      const parts = [];
      if (health?.tier) parts.push(health.tier);
      if (health?.vram_gb) parts.push(`${health.vram_gb} GB VRAM`);
      if (health?.ram_gb) parts.push(`${health.ram_gb} GB RAM`);
      badge.title = parts.join(' · ');
    }
    if (info) {
      if (health?.ok && health.mode === 'media') {
        const caps = Array.isArray(health.capabilities) && health.capabilities.length ? health.capabilities.join(', ') : 't2v, i2v, lipsync';
        const q = Number.isFinite(health.queue_depth) ? ` · queue ${health.queue_depth}` : '';
        info.textContent = `Async /media/jobs (${caps})${q}`;
      } else if (health?.ok && health.mode === 'llm') {
        const tier = health.tier ? `${health.tier} · ` : '';
        info.textContent = `${tier}${health.vision ? 'Vision + tool calling ready' : 'Text + tool calling ready'}`;
      } else if (configured) {
        info.textContent = 'Saved · click Check /health to verify tunnel';
      } else {
        info.textContent = meta.metaFallback;
      }
    }
    const cluster = $('gpu-cluster-chip');
    if (cluster) {
      const online = ['gpu_primary', 'gpu_worker'].filter(s => gpuHealthState[s]?.ok).length;
      cluster.classList.remove('is-muted', 'is-warn');
      if (online === 2) cluster.textContent = '2/2 Online';
      else if (online === 1) cluster.textContent = '1/2 Online';
      else { cluster.textContent = Object.values(gpuHealthState).some(Boolean) ? 'Offline' : 'Unchecked'; cluster.classList.add('is-muted'); }
    }
  }

  function saveBlob(filename, content, mime = 'application/x-ipynb+json') {
    const blob = new Blob([content], { type: mime });
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = filename;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1500);
  }

  async function downloadGpuNotebook(filename, statusElId, fallbackNote) {
    const status = $(statusElId);
    if (status) status.textContent = `Preparing ${filename}…`;
    try {
      const suffix = activeZenoMode === 'power' ? '&paired=1' : '&paired=0';
      const res = await fetch(`/api/gpu/notebook?name=${encodeURIComponent(filename)}${suffix}`, {
        headers: { 'X-Zeno-Token': TOKEN },
      });
      if (res.ok) {
        const text = await res.text();
        saveBlob(filename, text);
        if (status) status.textContent = activeZenoMode === 'power'
          ? `Downloaded paired ${filename} — run all cells and paste the single-use ZP1 code above.`
          : `Downloaded ${filename} — keep the notebook Private and run all cells.`;
        return;
      }
    } catch (_) { /* fall back to local notebook guidance */ }
    if (status) status.textContent = fallbackNote;
    toast(`Open deploy/${filename} from your ZenO folder.`);
  }

  $('gpu-kaggle-download')?.addEventListener('click', () => downloadGpuNotebook(
    'ZenO_Kaggle_2xT4_Flagship.ipynb',
    'gpu-primary-status',
    'Upload deploy/ZenO_Kaggle_2xT4_Flagship.ipynb to Kaggle (Private, GPU T4 x2, Internet ON).'
  ));
  $('gpu-colab-llm-download')?.addEventListener('click', () => downloadGpuNotebook(
    'ZenO_Colab_GPU_Server.ipynb',
    'gpu-worker-status',
    'Upload deploy/ZenO_Colab_GPU_Server.ipynb to Colab (Private, T4 GPU).'
  ));
  $('gpu-colab-media-download')?.addEventListener('click', () => downloadGpuNotebook(
    'ZenO_Colab_Media_Worker.ipynb',
    'gpu-worker-status',
    'Upload deploy/ZenO_Colab_Media_Worker.ipynb to Colab (Private, T4 GPU).'
  ));

  $('gpu-primary-preset')?.addEventListener('change', () => {
    if ($('gpu-primary-model')) $('gpu-primary-model').value = $('gpu-primary-preset').value;
  });
  $('gpu-worker-preset')?.addEventListener('change', () => {
    if ($('gpu-worker-model')) $('gpu-worker-model').value = $('gpu-worker-preset').value;
  });

  $('gpu-for-heavy')?.addEventListener('change', async () => {
    const on = Boolean($('gpu-for-heavy').checked);
    try {
      await api('/api/system-console/settings', { gpu_for_heavy: on });
      toast(on ? 'Heavy tasks routed to Cloud GPUs first.' : 'Heavy tasks routed to OpenCode / Cloud APIs.');
    } catch (err) { $('gpu-for-heavy').checked = !on; toast(err.message); }
  });
  $('gpu-for-chat')?.addEventListener('change', async () => {
    const on = Boolean($('gpu-for-chat').checked);
    try {
      await api('/api/system-console/settings', { gpu_for_chat: on });
      loadKeys();
      toast(on ? 'GPU forced ahead of Cloud APIs for everyday chat.' : 'Everyday chat restored to fast Cloud APIs.');
    } catch (err) { $('gpu-for-chat').checked = !on; toast(err.message); }
  });
  $('local-web-toggle')?.addEventListener('change', async () => {
    const on = Boolean($('local-web-toggle').checked);
    try {
      await api('/api/system-console/settings', { local_web_search: on });
      toast(on ? 'Live web context ON for local & GPU models.' : 'Live web context OFF for local & GPU models.');
    } catch (err) { $('local-web-toggle').checked = !on; toast(err.message); }
  });

  const gpuChecks = new Map();
  async function probeGpuSlot(slotId) {
    const check = Symbol();
    gpuChecks.set(slotId, check);
    const meta = GPU_SLOTS[slotId];
    if (!meta) return;
    const status = $(`${meta.prefix}-status`);
    const btn = $(`${meta.prefix}-health-btn`);
    if (btn) btn.disabled = true;
    if (status) status.textContent = `Checking ${meta.label} /health…`;
    try {
      const res = await api(`/api/gpu/health?slot=${encodeURIComponent(slotId)}`, undefined, 50000);
      if (gpuChecks.get(slotId) !== check) return;
      const health = res.health || res;
      const cfg = { base_url: $(`${meta.prefix}-url`)?.value.trim() || '', model: $(`${meta.prefix}-model`)?.value.trim() || '' };
      renderGpuHealth(slotId, health, cfg);
      if (status) status.textContent = health?.ok ? `Healthy · ${health.mode || 'online'}${health.model ? ` (${health.model})` : ''}` : (health?.error || 'Endpoint offline.');
      return;
    } catch (_) {
      if (gpuChecks.get(slotId) !== check) return;
      if (status) status.textContent = 'Check the notebook session and retry.';
      renderGpuHealth(slotId, { ok: false }, { base_url: $(`${meta.prefix}-url`)?.value.trim() || '', model: $(`${meta.prefix}-model`)?.value.trim() || '' });
    } finally {
      if (btn && (!gpuChecks.has(slotId) || gpuChecks.get(slotId) === check)) btn.disabled = false;
    }
  }

  function wireGpuSlot(slotId) {
    const meta = GPU_SLOTS[slotId];
    $(`${meta.prefix}-health-btn`)?.addEventListener('click', () => probeGpuSlot(slotId));
    $(`${meta.prefix}-form`)?.addEventListener('submit', async ev => {
      ev.preventDefault();
      const url = ($(`${meta.prefix}-url`)?.value || '').trim().replace(/\/+$/, '');
      const model = ($(`${meta.prefix}-model`)?.value || '').trim() || meta.defaultModel;
      const key = ($(`${meta.prefix}-key`)?.value || '').trim();
      const status = $(`${meta.prefix}-status`);
      const btn = $(`${meta.prefix}-connect`);
      if (!url || !/^https?:\/\//i.test(url)) {
        if (status) status.textContent = 'Paste the https://...trycloudflare.com URL from the notebook.';
        return;
      }
      if (btn) btn.disabled = true;
      if (status) status.textContent = `Saving and testing ${meta.label}…`;
      try {
        const payload = { provider: meta.provider, slot: slotId, base_url: url, model };
        if (key) payload.key = key;
        await api('/api/keys', payload);
        if ($(`${meta.prefix}-key`)) $(`${meta.prefix}-key`).value = '';
        await probeGpuSlot(slotId);
        toast(`${meta.label} settings saved.`);
        loadKeys({slot: slotId, health: gpuHealthState[slotId]});
      } catch (err) {
        renderGpuHealth(slotId, { ok: false }, { base_url: url, model });
        if (status) status.textContent = err.message;
      } finally {
        if (btn) btn.disabled = false;
      }
    });
    $(`${meta.prefix}-disconnect`)?.addEventListener('click', async () => {
      try {
        await api('/api/keys', { provider: meta.provider, slot: slotId, base_url: '', model: '', key: '' });
        if ($(`${meta.prefix}-url`)) $(`${meta.prefix}-url`).value = '';
        if ($(`${meta.prefix}-key`)) $(`${meta.prefix}-key`).value = '';
        renderGpuHealth(slotId, null, {});
        if ($(`${meta.prefix}-status`)) $(`${meta.prefix}-status`).textContent = `Disconnected ${meta.label}.`;
        toast(`${meta.label} disconnected.`);
        loadKeys();
      } catch (err) {
        if ($(`${meta.prefix}-status`)) $(`${meta.prefix}-status`).textContent = err.message;
      }
    });
  }
  wireGpuSlot('gpu_primary');
  wireGpuSlot('gpu_worker');

  let keysRevision = 0;
  async function loadKeys(paired = null) {
    const revision = ++keysRevision;
    loadLocalModels();
    const box = $('os-keys-list');
    const [kd, sc] = await Promise.allSettled([api('/api/keys'), api('/api/system-console')]);
    if (revision !== keysRevision) return;
    const settings = sc.value?.interaction;
    renderZenoMode(sc.value?.zeno_mode || '');
    $('os-inf-chip').textContent = activeZenoMode === 'power' && settings?.gpu_for_chat ? 'Prefer GPU' : !settings ? 'Unavailable' : settings.local_only ? 'Local only' : settings.prefer_ollama ? 'Prefer Ollama' : 'Prefer API';
    document.querySelectorAll('[data-inf-mode]').forEach(c => {
      c.disabled = !settings || settings.local_only || (activeZenoMode === 'power' && settings.gpu_for_chat);
      const active = !c.disabled && (c.dataset.infMode === 'hybrid') === Boolean(settings?.prefer_ollama);
      c.classList.toggle('is-selected', active); c.setAttribute('aria-pressed', String(active));
    });
    if ($('gpu-for-heavy')) $('gpu-for-heavy').checked = settings ? Boolean(settings.gpu_for_heavy !== false) : true;
    if ($('gpu-for-chat')) $('gpu-for-chat').checked = Boolean(settings?.gpu_for_chat ?? settings?.prefer_colab ?? false);
    if ($('local-web-toggle')) $('local-web-toggle').checked = settings ? Boolean(settings.local_web_search !== false) : true;
    if (kd.status !== 'fulfilled') { box.textContent = 'Could not load keys. Reopen this tab to retry.'; return; }
    const primary = kd.value.gpu_primary || kd.value.custom || {};
    const worker = kd.value.gpu_worker || {};
    for (const [slotId, cfg] of [['gpu_primary', primary], ['gpu_worker', worker]]) {
      const meta = GPU_SLOTS[slotId];
      if ($(`${meta.prefix}-url`) && (paired?.slot === slotId || !$(`${meta.prefix}-url`).value) && cfg.base_url) $(`${meta.prefix}-url`).value = cfg.base_url;
      if ($(`${meta.prefix}-model`) && cfg.model) $(`${meta.prefix}-model`).value = cfg.model;
      const preset = $(`${meta.prefix}-preset`);
      if (preset && cfg.model && Array.from(preset.options).some(o => o.value === cfg.model)) preset.value = cfg.model;
      gpuChecks.delete(slotId);
      const statusLine = $(`${meta.prefix}-status`);
      if (cfg.base_url && statusLine) statusLine.textContent = '';
      renderGpuHealth(slotId, paired?.slot === slotId ? paired.health : null, cfg);
      if (paired?.slot !== slotId && cfg.base_url && activeZenoMode === 'power' && !settings?.local_only) {
        void probeGpuSlot(slotId);
      }
    }
    box.replaceChildren(...Object.entries(kd.value.status || {}).filter(([id]) => id !== 'meta')
      .map(([id, masked]) => providerRow(id, masked, kd.value.custom)));
  }
  document.querySelectorAll('[data-inf-mode]').forEach(card => card.addEventListener('click', async () => {
    const hybrid = card.dataset.infMode === 'hybrid';
    try {
      await api('/api/system-console/settings', { prefer_ollama: hybrid });
      toast(hybrid ? 'Ollama preferred.' : 'API providers preferred.');
      loadKeys();
    } catch (err) { toast(err.message); }
  }));
  $('os-keys-test').addEventListener('click', async () => {
    if (!await confirmChange('Contact configured model providers to check their keys? This may use provider quota.', 'Check online')) return;
    const out = $('os-keys-out'); out.hidden = false; out.textContent = 'Testing configured keys…';
    $('os-keys-test').disabled = true;
    try { out.textContent = (await api('/api/keys/test?scope=models', undefined, 120000)).report || 'No report returned.'; }
    catch (err) { out.textContent = err.message; }
    finally { $('os-keys-test').disabled = false; }
  });
  function renderDevices(data) {
    $('os-dev-grid').replaceChildren(...['smart_home','tuya','android'].map(id => makeAppCard(id, data[id])));
  }
  function loadDevices() { return loadApps(); }
  $('os-dev-refresh')?.addEventListener('click', loadDevices);
  const phoneCommands = {
    get_battery:[],get_device_info:[],volume_get:[],volume_set:['level'],flashlight_on:[],flashlight_off:[],
    launch_app:['app_name'],open_url:['url'],ring_phone:[],media_control:['action'],file_list:['path'],
    file_read:['path'],file_write:['path','content'],file_delete:['path'],clipboard_get:[],clipboard_set:['text'],
    ui_dump:[],ui_tap:['x','y'],ui_swipe:['x1','y1','x2','y2'],ui_type:['text'],capture_screen:[]
  };
  let phoneTimer, codeTimer;
  function hidePhoneCode() {
    $('zc-code').hidden = true;
    $('zc-code').querySelector('input').value = '';
    $('zc-code').querySelector('img').removeAttribute('src');
    clearInterval(phoneTimer); clearTimeout(codeTimer);
  }
  async function phoneAction(name, args = {}) {
    const out = $('zc-result');
    out.textContent = 'Working…';
    try {
      const data = await api('/api/connect/' + name, args);
      if (name === 'start' && data.qr) {
        hidePhoneCode();
        $('zc-code').hidden = false;
        $('zc-code').querySelector('img').src = 'data:image/png;base64,' + data.qr;
        $('zc-code').querySelector('input').value = data.url;
        phoneTimer = setInterval(refreshPhones,3000);
        codeTimer = setTimeout(hidePhoneCode,data.expires_s*1000);
      }
      if (name === 'stop') hidePhoneCode();
      out.textContent = name === 'execute' ? (data.success ? JSON.stringify(data.data || data.result || 'Done').slice(0,4000) : data.error || 'Command failed')
        : name === 'call' ? 'Invitation sent. Answer in Zeno Connect.' : '';
      if (name === 'execute' && data.success && data.data?.png_base64) {
        const img = el('img');
        img.alt = 'Screen captured on your phone';
        img.style.maxWidth = '100%';
        img.src = 'data:image/png;base64,' + data.data.png_base64;
        out.replaceChildren(img);
      }
      if (name !== 'execute') await refreshPhones();
    } catch (err) { out.textContent = err.message; }
  }
  function phoneControls(d) {
    const box = el('details','os-form'), select = el('select'), fields = el('div','os-row-2');
    box.append(el('summary','','Phone controls'),el('small','muted','Files stay in the app folder. Screen tools require Android Accessibility access. Review each change before sending.'));
    for (const key of Object.keys(phoneCommands)) select.append(new Option(key.replaceAll('_',' '),key));
    select.onchange = () => {
      fields.replaceChildren();
      for (const key of phoneCommands[select.value]) {
        const label = el('label','',key.replaceAll('_',' ')), input = el('input');
        input.name = key; label.append(input); fields.append(label);
      }
    };
    box.append(select,fields,actionButton('Send command',async () => {
      const action = select.value, params = Object.fromEntries(Array.from(fields.querySelectorAll('input'), i=>[i.name,i.value]));
      if (!['get_battery','get_device_info','volume_get'].includes(action) &&
          !await confirmChange('Allow ' + action + ' on ' + d.name + '? ' + JSON.stringify(params),'Allow once')) return;
      phoneAction('execute',{device_id:d.id,action,params,approval:true});
    }));
    return box;
  }
  async function refreshPhones() {
    try {
      const {connect:s} = await api('/api/phone-companion');
      if (!s) { $('zc-state').textContent = 'Start the desktop app to pair.'; return; }
      const ip = $('zc-ip'), before = ip.value;
      ip.replaceChildren(...s.addresses.map(addr=>new Option(addr,addr)));
      if (s.address || s.addresses.includes(before)) ip.value = s.address || before;
      ip.disabled = s.active || !$('zc-file').hidden;
      $('zc-pair').disabled = $('zc-download').disabled = !ip.value;
      $('zc-stop').disabled = !s.active;
      $('zc-resume').disabled = s.active || !s.devices.length;
      $('zc-state').textContent = s.active ? (s.tls ? 'Encrypted' : 'Legacy connection') + ' · ' + s.online.length + ' online' : 'Offline';
      if (!ip.value) $('zc-state').textContent = 'Connect to Wi-Fi and press Refresh.';
      if (s.pairing !== 'waiting') hidePhoneCode();
      const box = $('zc-list'); box.replaceChildren();
      if (!s.devices.length) box.textContent = 'No phones paired yet.';
      for (const d of s.devices) {
        const online = s.online.includes(d.id), owner = d.id === s.owner;
        const row = el('div','zc-row'), actions = el('div','os-actions');
        row.append(el('strong','',d.name + ' · ' + d.id.slice(-6) + (online ? ' · online' : ' · offline')),actions);
        const tier = el('select'); tier.setAttribute('aria-label','Device control access');
        for (const [key,label] of Object.entries({chat:'Chat only',control:'Device controls',dangerous:'Advanced controls'})) tier.append(new Option(label,key));
        tier.value = d.tier;
        tier.onchange = async () => {
          if (await confirmChange('Change device access? Advanced controls allow approved file and screen changes.','Change access')) phoneAction('tier',{id:d.id,tier:tier.value});
          else tier.value = d.tier;
        };
        actions.append(tier);
        if (online || owner) actions.append(actionButton(owner ? 'Revoke reviews & calls' : 'Allow reviews & calls',async () => {
          if (owner || await confirmChange('Only enable this on your phone. It can read reminders, review requests and authorize actions until Connect stops.','Allow this phone')) phoneAction('owner',{id:owner?'':d.id});
        }));
        if (owner && online) actions.append(actionButton('Call phone',()=>phoneAction('call'),'os-btn-primary'));
        actions.append(actionButton('Forget',async()=>{ if(await confirmChange('Disconnect and forget this pairing?','Forget')) phoneAction('forget',{id:d.id}); }));
        if (online && d.tier !== 'chat') row.append(phoneControls(d));
        box.append(row);
      }
    } catch (err) { $('zc-state').textContent = err.message; }
  }
  $('zc-refresh').onclick = refreshPhones;
  function showConnect(message = '') {
    openRoom('phone');
    $('zc-result').textContent = message;
  }
  const intro = $('zc-intro');
  $('zc-go').onclick = () => { intro.close(); showConnect(); };
  $('zc-later').onclick = () => intro.close();
  intro.onclose = () => api('/api/connect/intro', {}).catch(err => toast(err.message));
  const modeIntro = $('mode-intro');
  function suggestPhone() {
    api('/api/phone-companion').then(({connect}) => {
      if (connect?.first_launch && !intro.open) intro.showModal();
    }).catch(() => {});
  }
  api('/api/zeno-mode').then(state => {
    if (state.first_launch) modeIntro.showModal();
    else suggestPhone();
  }).catch(suggestPhone);
  modeIntro.addEventListener('cancel', event => {
    event.preventDefault();
    modeIntro.querySelector('[data-start-mode="later"]').click();
  });
  modeIntro.querySelectorAll('button').forEach(button => {
    button.onclick = async () => {
      const mode = button.dataset.startMode;
      const buttons = modeIntro.querySelectorAll('button');
      buttons.forEach(b => b.disabled = true);
      try {
        await api('/api/zeno-mode', {mode});
        modeIntro.close();
        if (mode === 'later') return suggestPhone();
        openRoom('connect');
        document.querySelector('[data-conn-tab="keys"]').click();
        guideMode(mode);
      } catch (err) { $('mode-error').textContent = err.message; }
      finally { buttons.forEach(b => b.disabled = false); }
    };
  });
  function guideMode(mode) {
    const target = $(mode === 'local' ? 'lm-model' : mode === 'instant' ? 'os-keys-list' : 'gpu-pair-form');
    const section = target.closest('details');
    if (section) section.open = true;
    requestAnimationFrame(() => target.scrollIntoView({block:'center'}));
  }
  let shareTimer;
  function clearDownload(note) {
    clearTimeout(shareTimer);
    $('zc-file').hidden = true;
    $('zc-file').querySelector('img').removeAttribute('src');
    $('zc-link').removeAttribute('href');
    $('zc-hash').textContent = '';
    $('zc-note').textContent = note;
    $('zc-download').hidden = false;
    refreshPhones();
  }
  $('zc-download').onclick = async () => {
    $('zc-download').disabled = true;
    $('zc-ip').disabled = true;
    try {
      const data = await api('/api/connect/download', {address:$('zc-ip').value});
      $('zc-file').querySelector('img').src = 'data:image/png;base64,' + data.qr;
      $('zc-link').href = data.url;
      $('zc-hash').textContent = data.sha256;
      $('zc-file').hidden = false;
      $('zc-download').hidden = true;
      $('zc-note').textContent = '';
      shareTimer = setTimeout(() => clearDownload('Download expired. Generate a new code if needed.'), data.expires_s*1000);
    } catch (err) { clearDownload(err.message); }
  };
  async function stopDownload() {
    try {
      await api('/api/connect/download-stop', {});
      clearDownload('Sharing stopped.');
    } catch (err) { $('zc-note').textContent = err.message; }
  }
  $('zc-end').onclick = stopDownload;
  $('zc-stop').onclick = () => { stopDownload(); phoneAction('stop'); };
  $('zc-pair').onclick = () => phoneAction('start',{address:$('zc-ip').value});
  $('zc-resume').onclick = () => phoneAction('start',{address:$('zc-ip').value,reconnect:true});
  function loadConnect() {
    const active = document.querySelector('[data-conn-tab].is-active')?.dataset.connTab || 'voice';
    if (active === 'voice') loadVoice(); else if (active === 'keys') loadKeys(); else { loadDevices(); refreshPhones(); }
  }

  /* ── Memory & Settings ──────────────────────────────────────────────── */
  let memoryRequest = 0;
  async function loadMemory(q = '') {
    const id = ++memoryRequest, query = '?q=' + encodeURIComponent(q);
    const box = $('os-mem-facts'), history = $('memory-turns');
    $('memory-conversations').hidden = !q;
    box.textContent = 'Loading facts…'; history.textContent = 'Searching conversations…';
    const [facts, turns] = await Promise.allSettled([api('/api/memory' + query), q ? api('/api/conversation' + query) : null]);
    if (id !== memoryRequest) return;
    box.replaceChildren(); history.replaceChildren();
    const items = facts.value?.facts || [], messages = turns.value?.turns || [];
    $('fact-count').textContent = items.length; $('turn-count').textContent = messages.length;
    if (!items.length) box.append(el('p', 'muted', facts.reason?.message || (q ? 'No matching facts.' : 'Tell Zeno “remember” followed by something you want to keep.')));
    for (const f of items) {
      const row = el('div', 'os-item'), main = el('div', 'os-item-main');
      main.append(el('strong', '', f.text), el('span', '', [f.topic, f.origin || f.source].filter(Boolean).join(' · ')));
      const controls = el('div', 'os-actions'), edit = el('form', 'os-form fact-edit');
      const field = el('textarea'); field.value = f.text; field.required = true; field.maxLength = 2000;
      field.setAttribute('aria-label', 'Correct saved fact');
      edit.hidden = true;
      const save = el('button', 'os-btn-primary', 'Save correction');
      const update = async action => {
        row.inert = true;
        try {
          await api('/api/memory/fact', {id:f.id, action, text:action === 'edit' ? field.value : undefined});
          if (id === memoryRequest) loadMemory(q);
        } catch (err) { toast(err.message); }
        finally { row.inert = false; }
      };
      edit.addEventListener('submit', ev => { ev.preventDefault(); update('edit'); });
      const cancel = actionButton('Cancel', () => { edit.hidden = true; field.value = f.text; });
      const buttons = el('div', 'os-actions'); buttons.append(save, cancel);
      edit.append(field, buttons);
      const pin = actionButton(f.pinned ? 'Unpin' : 'Pin', () => update(f.pinned ? 'unpin' : 'pin'), 'os-pill-btn');
      pin.setAttribute('aria-pressed', String(Boolean(f.pinned)));
      controls.append(pin, actionButton('Edit', () => { edit.hidden = false; field.focus(); }, 'os-btn os-btn-sm'));
      row.append(main, controls, edit); box.append(row);
    }
    if (!messages.length) history.append(el('p', 'muted', turns.reason?.message || 'No matching conversations.'));
    for (const m of messages) {
      const row = el('div', 'os-item'), body = el('div', 'os-item-main');
      body.append(el('strong', '', m.text), el('p', '', m.reply || ''), el('span', '', m.channel || 'Text'));
      row.append(body); history.append(row);
    }
  }
  $('os-mem-form')?.addEventListener('submit', ev => { ev.preventDefault(); loadMemory($('os-mem-q').value.trim()); });
  async function refreshSystem() {
    const text = $('system-summary');
    try {
      const {system:s} = await api('/api/system');
      text.textContent = [s?.platform, s?.cpu_count && s.cpu_count + ' logical CPUs',
        s?.memory?.used_pct != null && s.memory.used_pct + '% memory used',
        s?.disk_free_gb != null && s.disk_free_gb + ' GB free'].filter(Boolean).join(' · ') || 'System details unavailable.';
    } catch (err) { text.textContent = err.message; }
  }
  $('system-refresh').addEventListener('click', refreshSystem);
  const calculators = {
    profit: {fields:{cost:'Unit cost',price:'Sale price',fees:'Fees',shipping:'Shipping'},
      results:{margin:'Profit',margin_pct:'Margin (%)',breakeven_price:'Break-even price'}},
    ads: {fields:{budget:'Budget',cpc:'Cost per click',ctr_pct:'Click-through rate (%)'},
      results:{est_clicks:'Estimated clicks',est_impressions:'Estimated impressions'}},
    position: {fields:{account:'Account size',risk_pct:'Risk (%)',entry:'Entry price',stop:'Stop price'},
      results:{units:'Units',risk_amount:'Amount at risk',position_value:'Position value'}}
  };
  let calcVersion = 0;
  function resetCalc() {
    calcVersion++;
    $('calc-result').textContent = '';
    $('calc-fields').replaceChildren();
    for (const [key, title] of Object.entries(calculators[$('calc-kind').value].fields)) {
      const label = el('label', '', title), field = el('input');
      field.type = 'number'; field.name = key; field.required = true;
      field.step = 'any'; field.min = '0';
      if (key === 'fees' || key === 'shipping') field.value = '0';
      if (key === 'ctr_pct') field.value = '1';
      label.append(field); $('calc-fields').append(label);
    }
  }
  resetCalc();
  $('calc-kind').addEventListener('change', resetCalc);
  $('calc-fields').addEventListener('input', () => { calcVersion++; $('calc-result').textContent = ''; });
  $('quick-calc').addEventListener('submit', async ev => {
    ev.preventDefault();
    const kind = $('calc-kind').value, version = ++calcVersion;
    const result = $('calc-result');
    try {
      const data = await api('/api/suite/calculate', {kind,...Object.fromEntries(new FormData(ev.target))});
      if (version === calcVersion) result.textContent = Object.entries(calculators[kind].results)
        .filter(([key]) => data[key] != null).map(([key,label]) => label + ' ' + data[key]).join(' · ') || 'No estimate available.';
    } catch (err) { if (version === calcVersion) result.textContent = err.message; }
  });
  async function loadTools() {
    const box = $('tool-examples'), search = $('tool-query');
    try {
      const {tools} = await api('/api/tools');
      search.oninput = () => {
        box.replaceChildren();
        const query = search.value.trim().toLowerCase();
        for (const tool of tools) {
          if (!Object.values(tool).join(' ').toLowerCase().includes(query)) continue;
          const row = el('div','tool-example'), info = el('div');
          info.append(el('strong','',tool.label),el('p','muted',tool.example),el('small','muted','Requires ' + tool.requires));
          row.append(info, actionButton('Use example', () => {
            openRoom('command'); $('cmd-input').value = tool.example; $('cmd-input').focus();
          }, 'os-btn os-btn-sm'));
          box.append(row);
        }
        if (!box.children.length) box.textContent = 'No matching commands.';
      };
      search.oninput();
    } catch (err) { box.textContent = err.message; }
  }

  let ownerOriginal = '';
  async function loadSettings() {
    refreshSystem(); loadTools();
    try { const d = await api('/api/owner'), o = d.owner || {}; ownerOriginal = o.name || ''; $('os-owner-name').value = ownerOriginal; $('os-owner-goals').value = o.goals || ''; $('os-owner-role').value = o.role || ''; $('os-owner-tone').value = o.tone || ''; }
    catch (err) { toast(err.message); }
  }
  $('os-owner-form')?.addEventListener('submit', async ev => {
    ev.preventDefault();
    try { await api('/api/owner', { action: 'profile', original_name:ownerOriginal, goals:$('os-owner-goals').value.trim(), name: $('os-owner-name').value.trim(), role: $('os-owner-role').value.trim(), tone: $('os-owner-tone').value.trim() }); ownerOriginal = $('os-owner-name').value.trim(); $('os-owner-status').textContent = 'Saved.'; toast('Identity updated.'); loadCommandMeta(); }
    catch (err) { $('os-owner-status').textContent = err.message; }
  });

  /* ── Real-Time Audio / State Telemetry (SSE + fast mic/speech poll) ──── */
  function applyLiveTelemetry(mic) {
    if (!mic || typeof mic !== 'object') return;
    audioReact.level = Number(mic.level || 0);
    audioReact.speechLevel = Number(mic.speech_level || 0);
    audioReact.awake = Boolean(mic.awake);
    const p = String(mic.phase || 'idle');
    audioReact.phase = p;
    if (p === 'speaking' && Array.isArray(mic.speech_env) && mic.speech_env.length) {
      const seq = Number(mic.speech_seq || 0);
      const frameMs = Number(mic.speech_frame_ms || 25);
      const startIdx = Number(mic.speech_index || 0);
      const offsetMs = Number(mic.speech_offset_ms || 0);
      const now = performance.now();
      const expectedAnchor = now - offsetMs;
      const expectedSentenceStart = expectedAnchor - startIdx * frameMs;
      const localFramesLeft = audioReact.env.length - ((now - audioReact.envAnchorMs) / audioReact.envFrameMs);
      const drifted = Math.abs(expectedSentenceStart - audioReact.envSentenceStart) > 80;
      if (seq !== audioReact.envSeq || !audioReact.env.length || localFramesLeft < 40 || drifted) {
        audioReact.env = mic.speech_env;
        audioReact.envFrameMs = frameMs;
        audioReact.envAnchorMs = expectedAnchor;
        audioReact.envSentenceStart = expectedSentenceStart;
        audioReact.envSeq = seq;
      }
    } else if (p !== 'speaking' && audioReact.env.length) {
      audioReact.env = [];
    }
    const targetDot = $('cmd-voice-dot'), targetLbl = $('cmd-voice-target');
    if (p === 'speaking' || audioReact.previewActive) {
      setState('speaking', 'SPEAKING');
      if (targetLbl) targetLbl.textContent = 'Speaking live · Esc stops';
      if (targetDot) targetDot.classList.remove('is-off');
    } else if (p === 'listening' || audioReact.awake) {
      setState('listening', 'LISTENING');
      if (targetLbl) targetLbl.textContent = 'Listening…';
    } else if (p === 'thinking' || p === 'preparing') {
      setState('thinking', 'THINKING…');
      if (targetLbl) targetLbl.textContent = 'Thinking through your request…';
    } else if (document.body.dataset.state !== 'thinking' || !audioReact.manualBusy) {
      if (document.body.dataset.state !== 'idle') setState('idle', 'READY');
      if (targetLbl) targetLbl.textContent = 'Esc stops speech';
    }
  }
  function startLiveTelemetry() {
    let streamRevision = 0;
    if (typeof EventSource !== 'undefined' && TOKEN) {
      try {
        const es = new EventSource('/api/events?token=' + encodeURIComponent(TOKEN));
        es.addEventListener('state', ev => {
          try { const d = JSON.parse(ev.data || '{}'); if (d.mic) { streamRevision++; applyLiveTelemetry(d.mic); } } catch {}
        });
      } catch {}
    }
    let polling = false;
    async function poll() {
      if (!document.hidden && !polling) {
        polling = true;
        try {
          const revision = streamRevision;
          const mic = await api('/api/mic/level', undefined, 1600);
          if (revision === streamRevision) applyLiveTelemetry(mic);
        } catch {}
        finally { polling = false; }
      }
      const hot = audioReact.phase === 'listening' || audioReact.phase === 'speaking' || audioReact.phase === 'preparing' || audioReact.awake;
      setTimeout(poll, hot ? 90 : 380);
    }
    poll();
  }

  /* ── Boot ───────────────────────────────────────────────────────────── */
  loadCommandMeta();
  loadVoice();
  startLiveTelemetry();
})();
