/* ring-libre web app. Static: no server, no analytics, no third-party requests.
   Data comes from your own Mac (ringlibre serve), an export file, or the demo,
   and stays in this browser unless you choose "Remember on this device". */
(() => {
  'use strict';

  const FINISHES = {
    'Silver':         { key: 'silver',         accent: '#C9D6FF', tint: 'rgba(120,145,255,.20)', sw: ['#F7F9FD', '#A3AABB', '#394052', '#DCE1EA', '#F0F3F8'] },
    'Brushed Silver': { key: 'brushed-silver', accent: '#CFD8F2', tint: 'rgba(140,155,210,.18)', sw: ['#E6E9EF', '#B1B7C4', '#6E7586', '#D2D6DF', '#E3E6EC'] },
    'Gold':           { key: 'gold',           accent: '#F6D49A', tint: 'rgba(255,190,100,.20)', sw: ['#FFF3CF', '#DDB56A', '#6B5122', '#F5D893', '#FFE8B2'] },
    'Deep Rose':      { key: 'deep-rose',      accent: '#F7BEB0', tint: 'rgba(255,150,135,.20)', sw: ['#FFE3DA', '#D79A8A', '#653633', '#F1BCAC', '#FCD6CA'] },
    'Black':          { key: 'black',          accent: '#C5CCE0', tint: 'rgba(130,145,200,.16)', sw: ['#9095A2', '#3C404B', '#0C0E13', '#5E636F', '#80858F'] },
    'Stealth':        { key: 'stealth',        accent: '#B4BBCF', tint: 'rgba(110,120,160,.14)', sw: ['#55585F', '#2A2C32', '#111216', '#393C43', '#474A51'] },
  };
  const STORE_KEY = 'ring-libre';
  const S = { data: null, source: null, finish: null, remember: false, conn: null, error: null };

  // ---------- helpers
  const $ = (sel) => document.querySelector(sel);
  const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const num = (v, d = 1) => (v === null || v === undefined ? '–' : Number(v).toFixed(d).replace(/\.0+$/, ''));
  const median = (xs) => { const s = [...xs].sort((a, b) => a - b); const m = s.length >> 1; return s.length ? (s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2) : null; };
  const mean = (xs) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null);
  const fmtDay = (iso, opts = { day: 'numeric', month: 'short' }) => new Date(iso + 'T12:00:00').toLocaleDateString(undefined, opts);

  function save() {
    if (!S.remember) { localStorage.removeItem(STORE_KEY); return; }
    localStorage.setItem(STORE_KEY, JSON.stringify({ remember: true, conn: S.conn, finish: S.finish, source: S.source,
      data: S.source === 'mac' ? null : S.data }));
  }
  function forgetDevice() {
    localStorage.removeItem(STORE_KEY);
    Object.assign(S, { data: null, source: null, finish: null, remember: false, conn: null, error: null });
    if ('caches' in window) caches.keys().then((ks) => ks.forEach((k) => caches.delete(k)));
    location.hash = '#start';
  }

  function applyFinish() {
    const f = FINISHES[S.finish] || FINISHES.Silver;
    document.documentElement.style.setProperty('--accent', f.accent);
    document.documentElement.style.setProperty('--tint', f.tint);
  }

  // ---------- data in
  async function fromMac(url, token) {
    const base = url.replace(/\/+$/, '');
    const r = await fetch(base + '/api/snapshot', { headers: { Authorization: 'Bearer ' + token }, cache: 'no-store' });
    const body = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(body.error || `Your Mac answered ${r.status}.`);
    return body;
  }

  async function decryptExport(buf, passphrase) {
    const bytes = new Uint8Array(buf);
    const head = new TextDecoder().decode(bytes.slice(0, 4));
    if (head === 'RLX1') throw new Error('This export uses an older format. Run ringlibre export again on your Mac.');
    if (head !== 'RLX2') throw new Error("That isn't a ring-libre export.");
    const salt = bytes.slice(4, 20), iv = bytes.slice(20, 32), body = bytes.slice(32);
    const base = await crypto.subtle.importKey('raw', new TextEncoder().encode(passphrase), 'PBKDF2', false, ['deriveKey']);
    const key = await crypto.subtle.deriveKey({ name: 'PBKDF2', hash: 'SHA-256', salt, iterations: 600000 }, base,
      { name: 'AES-GCM', length: 256 }, false, ['decrypt']);
    try {
      const plain = await crypto.subtle.decrypt({ name: 'AES-GCM', iv, additionalData: bytes.slice(0, 4) }, key, body);
      return JSON.parse(new TextDecoder().decode(plain));
    } catch { throw new Error('Wrong passphrase, or the file was changed.'); }
  }

  // An export holds nights and days; work out the readout and signals the same way the Mac does.
  function fromExport(doc) {
    const nights = doc.nights || [];
    return { client: 'file', readout: buildReadout(nights), nights, days: doc.days || [],
      signals: detectSignals(nights), signal_history: [], status: null,
      permissions: { granted: true, metrics: ['sleep', 'heart_rate', 'hrv', 'temperature', 'breathing', 'activity'] } };
  }

  function buildReadout(nights) {
    if (!nights.length) return { day: null, signals: [], notes: ['No nights yet.'] };
    const last = nights[nights.length - 1], prior = nights.slice(-15, -1), out = [];
    for (const [f, better] of [['hrv_avg_ms', true], ['hr_lowest', false], ['hr_avg', false], ['breath_avg', null]]) {
      const v = last[f], base = prior.map((n) => n[f]).filter((x) => x != null);
      if (v == null || base.length < 3) continue;
      const b = median(base), pct = b ? Math.round(((v - b) / b) * 1000) / 10 : null;
      const dir = pct == null || Math.abs(pct) < 5 || better === null ? (pct != null && Math.abs(pct) >= 5 ? 'changed' : 'steady') : ((pct > 0) === better ? 'better' : 'worse');
      out.push({ metric: f, value: v, baseline: b, change_pct: pct, direction: dir });
    }
    if (last.temp_deviation_c != null) out.push({ metric: 'temp_deviation_c', value: last.temp_deviation_c, baseline: 0, change_pct: null, direction: Math.abs(last.temp_deviation_c) < 0.4 ? 'steady' : 'changed' });
    return { day: last.day, duration_h: last.duration_h, signals: out, notes: [] };
  }

  function detectSignals(nights) {
    if (nights.length < 8) return [];
    const recent = nights.slice(-7), prior = nights.slice(-35, -7);
    const base = (f) => { const v = prior.map((n) => n[f]).filter((x) => x != null); if (v.length < 7) return null; const m = median(v); return [m, median(v.map((x) => Math.abs(x - m))) || 1e-9]; };
    const run = (flags) => { let n = 0; for (let i = flags.length - 1; i >= 0 && flags[i]; i--) n++; return n; };
    const out = [];
    let b = base('hrv_avg_ms');
    if (b) { const [m, mad] = b; const fl = recent.map((n) => n.hrv_avg_ms != null && n.hrv_avg_ms < m - 1.5 * Math.max(mad, m * 0.05)); const r = run(fl), t = fl.filter(Boolean).length;
      if (r >= 3 || t >= 4) { const drop = Math.round((1 - mean(recent.filter((_, i) => fl[i]).map((n) => n.hrv_avg_ms)) / m) * 100);
        out.push({ kind: 'hrv_low', level: r >= 4 || drop >= 25 ? 'watch' : 'notice', title: 'HRV has been lower than usual', detail: `About ${drop}% below your usual on ${t} of the last ${recent.length} nights.`, metric: 'hrv' }); } }
    b = base('hr_lowest');
    if (b) { const [m, mad] = b; const fl = recent.map((n) => n.hr_lowest != null && n.hr_lowest > m + Math.max(3, 2 * mad)); const r = run(fl), t = fl.filter(Boolean).length;
      if (r >= 2 || t >= 3) out.push({ kind: 'resting_hr_high', level: r >= 3 ? 'watch' : 'notice', title: 'Resting heart rate is running high', detail: `Above your usual on ${t} of the last ${recent.length} nights.`, metric: 'heart_rate' }); }
    const tf = recent.map((n) => n.temp_deviation_c != null && n.temp_deviation_c >= 0.5); const tr = run(tf);
    if (tr >= 2) out.push({ kind: 'temp_high', level: tr >= 3 ? 'watch' : 'notice', title: 'Skin temperature has stayed warm', detail: `${tr} nights in a row above your usual.`, metric: 'temperature' });
    b = base('breath_avg');
    if (b) { const [m, mad] = b; const t = recent.filter((n) => n.breath_avg != null && n.breath_avg > m + Math.max(1, 2 * mad)).length;
      if (t >= 3) out.push({ kind: 'breath_high', level: 'notice', title: 'Breathing rate is higher at night', detail: `Above your usual on ${t} of the last ${recent.length} nights.`, metric: 'breathing' }); }
    if (!out.length) out.push({ kind: 'steady', level: 'calm', title: 'Nothing out of your usual range', detail: 'HRV, heart rate, temperature and breathing all sat near your baseline this week.', metric: 'hrv' });
    return out.sort((a, b2) => ({ watch: 0, notice: 1, calm: 2 }[a.level] - { watch: 0, notice: 1, calm: 2 }[b2.level]));
  }

  async function refresh() {
    if (S.source !== 'mac' || !S.conn) return;
    try { S.data = await fromMac(S.conn.url, S.conn.token); S.error = null; }
    catch (e) { S.error = `Couldn't reach your Mac: ${e.message}`; }
    render();
  }

  // ---------- views
  const lastNight = () => (S.data?.nights || []).slice(-1)[0] || null;

  function hero() {
    const f = FINISHES[S.finish] || FINISHES.Silver;
    const hrv = lastNight()?.hrv_avg_ms;
    const sig = (S.data?.readout?.signals || []).find((s) => s.metric === 'hrv_avg_ms');
    const label = hrv == null ? 'No HRV yet' : `ms HRV${sig?.change_pct != null ? `, ${sig.change_pct >= 0 ? 'above' : 'below'} your usual` : ''}`;
    return `<figure class="hero" role="img" aria-label="${esc(S.finish || 'Silver')} ring. ${esc(hrv == null ? 'No HRV yet' : `HRV ${num(hrv, 0)} milliseconds`)}">
      <div class="glow"></div><div class="shadow"></div>
      <div class="layer"><img src="assets/ring-${f.key}-back.png" alt=""></div>
      <div class="num"><b>${hrv == null ? '–' : num(hrv, 0)}</b><span>${esc(label)}</span></div>
      <div class="layer"><img src="assets/ring-${f.key}-front.png" alt=""></div>
    </figure>`;
  }

  function sentence() {
    const n = lastNight(); if (!n) return 'Sync your ring to see last night.';
    const r = S.data.readout?.signals || [];
    const hr = r.find((s) => s.metric === 'hr_lowest');
    const dur = n.duration_h ? `You were in bed ${Math.floor(n.duration_h)} hours ${Math.round((n.duration_h % 1) * 60)} minutes` : 'Last night';
    const tail = hr ? (hr.direction === 'steady' ? ', and your heart rate held steady.' : hr.direction === 'better' ? ', and your heart rate settled lower than usual.' : ', and your heart rate ran higher than usual.') : '.';
    return dur + tail;
  }

  function viewToday() {
    const n = lastNight(), detected = S.data?.status?.finish;
    const sw = Object.entries(FINISHES).map(([name, f]) => `<button type="button" data-finish="${esc(name)}" aria-label="${esc(name)}" aria-pressed="${name === (S.finish || 'Silver')}"><span style="background:linear-gradient(135deg,${f.sw.join(',')})"></span></button>`).join('');
    const finishNote = detected ? (S.finish === detected ? `${esc(detected)}, read from your ring` : `${esc(S.finish)} <button class="btn link" data-finish="${esc(detected)}" style="display:inline;min-height:0;font-size:13px">Match my ring</button>`) : esc(S.finish || 'Silver');
    return `<div class="stack" style="align-items:center;gap:6px">
      <div class="row" style="align-self:stretch;font-size:14px"><span style="font-weight:500">${greeting()}</span><span style="color:#9AA3BA">${n ? esc(fmtDay(n.day, { weekday: 'long', day: 'numeric', month: 'short' })) : ''}</span></div>
      ${hero()}
      <div class="swatches" role="group" aria-label="Ring finish">${sw}</div>
      <div class="small" style="color:var(--muted);min-height:22px">${finishNote}</div>
      <p style="margin-top:10px;max-width:310px;text-align:center;font-size:20px;font-weight:300;line-height:1.4;text-wrap:balance">${esc(sentence())}</p>
      <div class="glass trio" style="align-self:stretch;margin-top:26px">
        <a href="#nights"><b>${num(n?.hr_lowest, 0)}</b><span>Lowest bpm</span></a>
        <a href="#nights"><b style="color:var(--warm)">${n?.temp_deviation_c == null ? '–' : (n.temp_deviation_c >= 0 ? '+' : '') + Number(n.temp_deviation_c).toFixed(1)}°</b><span>Skin temp</span></a>
        <a href="#nights"><b>${num(n?.breath_avg)}</b><span>Breaths/min</span></a>
      </div>
      ${S.error ? `<p class="error" style="margin-top:14px">${esc(S.error)}</p>` : ''}
    </div>`;
  }
  const greeting = () => { const h = new Date().getHours(); return h < 12 ? 'Good morning' : h < 18 ? 'Good afternoon' : 'Good evening'; };

  function trend(nights, field, color) {
    const pts = nights.map((n, i) => [i, n[field]]).filter(([, v]) => v != null);
    if (pts.length < 2) return '<p class="small">Not enough nights yet.</p>';
    const vs = pts.map(([, v]) => v), lo = Math.min(...vs), hi = Math.max(...vs), W = 340, H = 110, pad = 8;
    const x = (i) => pad + (i / (nights.length - 1)) * (W - 2 * pad), y = (v) => pad + (1 - (v - lo) / ((hi - lo) || 1)) * (H - 2 * pad);
    const d = pts.map(([i, v], k) => `${k ? 'L' : 'M'}${x(i).toFixed(1)} ${y(v).toFixed(1)}`).join(' ');
    const [li, lv] = pts[pts.length - 1];
    return `<svg class="chart" viewBox="0 0 ${W} ${H + 18}" role="img" aria-label="${esc(field)} over ${nights.length} nights, from ${num(lo)} to ${num(hi)}">
      <path class="line" d="${d}" pathLength="1" stroke="${color}"/><circle cx="${x(li)}" cy="${y(lv)}" r="4" fill="${color}"/>
      <text x="${pad}" y="${H + 16}" fill="#8E97AE" font-size="11">${esc(fmtDay(nights[0].day))}</text>
      <text x="${W - pad}" y="${H + 16}" fill="#8E97AE" font-size="11" text-anchor="end">${esc(fmtDay(nights[nights.length - 1].day))}</text></svg>`;
  }

  function viewNights() {
    const all = S.data?.nights || [], nights = all.slice(-28), n = lastNight();
    if (!n) return `<div class="stack"><h1>Nights</h1><p class="sub">No nights yet.</p></div>`;
    const hasHrv = nights.some((x) => x.hrv_avg_ms != null), hasHr = nights.some((x) => x.hr_lowest != null);
    return `<div class="stack" style="gap:18px">
      <div><h1 style="font-size:56px;font-weight:200;letter-spacing:-.04em">${n.duration_h ? `${Math.floor(n.duration_h)}h ${Math.round((n.duration_h % 1) * 60)}m` : '–'}</h1>
      <p class="sub">In bed, night ending ${esc(fmtDay(n.day, { weekday: 'long', day: 'numeric', month: 'short' }))}</p></div>
      ${hasHrv ? `<section class="stack" style="gap:6px"><div class="row"><h2>HRV, last ${nights.length} nights</h2><span class="small">${num(n.hrv_avg_ms, 0)} ms last night</span></div>${trend(nights, 'hrv_avg_ms', 'var(--accent)')}</section>` : ''}
      ${hasHr ? `<section class="stack" style="gap:6px"><div class="row"><h2>Lowest heart rate</h2><span class="small">${num(n.hr_lowest, 0)} bpm last night</span></div>${trend(nights, 'hr_lowest', 'var(--warm)')}</section>` : ''}
      <div class="list kv">
        ${n.hr_avg != null ? `<div><span>Average heart rate</span><b>${num(n.hr_avg)} <small>bpm</small></b></div>` : ''}
        ${n.hrv_max_ms != null ? `<div><span>HRV, highest</span><b>${num(n.hrv_max_ms, 0)} <small>ms</small></b></div>` : ''}
        ${n.skin_temp_c != null ? `<div><span>Skin temperature</span><b>${num(n.skin_temp_c, 1)} <small>°C</small></b></div>` : ''}
        ${n.breath_avg != null ? `<div><span>Breathing</span><b>${num(n.breath_avg)} <small>/min</small></b></div>` : ''}
      </div>
      <p class="small">Estimates from raw ring data, not Oura's scores and not medical advice. Sleep stages aren't decoded from Ring 5 yet.</p>
    </div>`;
  }

  const SKY = { calm: 'assets/sky-calm.jpg', notice: 'assets/sky-notice.jpg', watch: 'assets/sky-watch.jpg' };
  const CHIP = { calm: 'Steady', notice: 'Worth a look', watch: 'Worth watching' };
  function viewSignals() {
    const now = S.data?.signals, hist = S.data?.signal_history || [];
    if (now === null) return `<div class="stack"><h1>Signals</h1><p class="sub">Your web grant doesn't include HRV, heart rate, temperature or breathing. Add them on your Mac with <code>ringlibre grant web</code>.</p></div>`;
    if (!now?.length) return `<div class="stack"><h1>Signals</h1><p class="sub">Signals start once there are 8 nights on record.</p></div>`;
    const [first, ...rest] = now;
    const small = (s, when, chip) => `<div class="card"><img src="${SKY[s.level]}" alt=""><div class="shade">
      <div class="row small" style="color:#C8CEDD"><span>${esc(when)}</span><span class="chip" style="background:none;border:1px solid rgba(255,255,255,.25)">${esc(chip)}</span></div>
      <div class="t">${esc(s.title)}</div><div class="d">${esc(s.detail)}</div></div></div>`;
    return `<div class="stack">
      <div class="row" style="align-items:baseline"><h1>Signals</h1><span class="small">Last 7 nights</span></div>
      <div class="card big"><img src="${SKY[first.level]}" alt=""><div class="shade">
        <span class="chip">${esc(CHIP[first.level])}</span><div class="t">${esc(first.title)}</div><div class="d">${esc(first.detail)}</div></div></div>
      ${rest.map((s) => small(s, 'This week', CHIP[s.level])).join('')}
      ${hist.length ? `<h2 style="color:var(--muted);margin-top:4px">Earlier</h2>${hist.slice(0, 4).map((s) => small(s, s.from === s.to ? fmtDay(s.from) : `${fmtDay(s.from)} to ${fmtDay(s.to)}`, 'Resolved')).join('')}` : ''}
      <p class="small">Patterns against your own baseline, not a diagnosis. If something worries you, talk to a clinician.</p>
    </div>`;
  }

  const ICON = { desk: 'M3 5h18v11H3zM8 20h8M12 16v4', chip: 'M7 7h10v10H7zM10 3v4M14 3v4M10 17v4M14 17v4M3 10h4M3 14h4M17 10h4M17 14h4', key: 'M14 10a4 4 0 1 0-3.5 3.97L10 14v3h3v2h3v-3l-2.03-2.03A4 4 0 0 0 14 10z', code: 'M8 8l-4 4 4 4M16 8l4 4-4 4', none: 'M6 6l12 12M18 6L6 18' };
  function viewAI() {
    const opt = (icon, name, sub, how) => `<details class="opt"><summary><span class="ico"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="${ICON[icon]}"/></svg></span>
      <span style="flex:1;display:flex;flex-direction:column;gap:2px"><span>${name}</span><span class="small">${sub}</span></span><span class="small" aria-hidden="true">Set up</span></summary><div class="how">${how}</div></details>`;
    return `<div class="stack">
      <h1>Choose who reads your data.</h1>
      <p class="sub">Your data, your choice. Each AI gets its own permissions and end date, and every read is logged on your Mac. Run these on the Mac that syncs your ring.</p>
      <div>
        ${opt('desk', 'Claude Desktop', 'Reads through ring-libre on your Mac', '<pre class="code">ringlibre connect claude-desktop</pre><p class="small">Then quit and reopen Claude Desktop.</p>')}
        ${opt('desk', 'ChatGPT desktop', 'Set up once through Codex', '<pre class="code">ringlibre connect chatgpt</pre><p class="small">ChatGPT desktop shares its MCP setup with Codex.</p>')}
        ${opt('chip', 'LM Studio', 'A local model. Nothing leaves your Mac', '<pre class="code">ringlibre connect lm-studio</pre><p class="small">LM Studio asks you to approve each read.</p>')}
        ${opt('chip', 'Ollama', 'A local model, asked from ring-libre', '<pre class="code">ringlibre grant api-ollama --metrics sleep,hrv\nringlibre ask ollama "how did I sleep this week?"</pre>')}
        ${opt('key', 'Your own API key', 'Anthropic or OpenAI. Only what you allow is sent', '<pre class="code">export ANTHROPIC_API_KEY=...\nringlibre grant api-anthropic --metrics sleep,hrv\nringlibre ask anthropic "anything unusual this week?"</pre><p class="small">ring-libre never stores your key.</p>')}
        ${opt('code', 'Cursor or Claude Code', 'For people who live in code', '<pre class="code">ringlibre connect cursor\nringlibre connect claude-code</pre>')}
        ${opt('none', 'No AI at all', 'Everything still works without one', '<p class="small">Nothing to do. ring-libre only shares when you set it up.</p>')}
      </div>
      <p class="small">Turn any of them off with <code>ringlibre disconnect &lt;app&gt;</code>, or all at once with <code>ringlibre revoke --all</code>.</p>
    </div>`;
  }

  function viewPrivacy() {
    const src = { mac: 'your Mac, live', file: 'an export file', demo: 'demo data' }[S.source] || 'nothing yet';
    const perms = S.data?.permissions;
    return `<div class="stack">
      <h1>Your data stays with you.</h1>
      <p class="sub">${PRIVATE ? 'This app runs on your own Mac and only your devices can reach it. Nothing goes anywhere else.' : 'This app is a static page. It has no server or database, and it sends nothing to anyone, including whoever hosts it.'}</p>
      <div class="glass stack" style="gap:10px">
        <div class="row"><h2>Showing</h2><span class="small">${esc(src)}</span></div>
        ${S.source === 'mac' ? `<div class="row"><span class="small">Mac address</span><span class="small" style="max-width:60%;overflow-wrap:anywhere;text-align:right">${esc(S.conn?.url)}</span></div>` : ''}
        ${perms?.metrics ? `<div class="row"><span class="small">This app may read</span><span class="small" style="text-align:right">${esc(perms.metrics.join(', '))}</span></div>` : ''}
        ${perms?.expires ? `<div class="row"><span class="small">Until</span><span class="small">${esc(perms.expires)}</span></div>` : ''}
        <label style="flex-direction:row;align-items:center;justify-content:space-between;min-height:44px;font-size:14px;color:var(--ink)">Remember on this device
          <input id="remember" type="checkbox" ${S.remember ? 'checked' : ''} style="width:22px;min-height:22px;accent-color:var(--accent)"></label>
        <p class="small">${PRIVATE ? 'Private mode: this page and your data both come from your own Mac over your tailnet. Only the sign-in token is kept on this device, never your readings.' : `Off by default. When it's on, your connection${S.source !== 'mac' ? ' and data' : ''} stay in this browser's storage on this device only.`}</p>
      </div>
      <div class="list">
        ${S.source === 'mac' ? `<button class="btn link" data-act="refresh" style="justify-content:flex-start">Refresh from my Mac</button>` : ''}
        <a class="btn link" href="#start" style="justify-content:flex-start">Load different data</a>
        <button class="btn link" data-act="forget" style="justify-content:flex-start;color:var(--danger)">Forget everything on this device</button>
      </div>
      <div class="glass stack" style="gap:8px">
        <h2>On your Mac</h2>
        <pre class="code">ringlibre doctor
ringlibre export ~/ring.rlx --encrypt
ringlibre forget 2026-12-20 --yes
ringlibre audit</pre>
      </div>
    </div>`;
  }

  function viewStart() {
    return `<div class="stack" style="gap:20px">
      <div class="stack" style="gap:10px"><span class="brand"><img src="assets/mark.svg" alt="" width="26" height="26">ring-libre</span>
        <h1 style="font-size:34px">Free your data in four steps.</h1>
        <p class="sub">About 15 minutes on a Mac. You keep the history you already have.</p></div>
      <div class="stack">
        <div class="step"><div class="n">1</div><div class="stack" style="gap:4px"><h2>Save your history</h2><p class="sub">Sync in the Oura app, then request your data export from Oura's Membership Hub.</p></div></div>
        <div class="step"><div class="n">2</div><div class="stack" style="gap:6px"><h2>Install ring-libre on your Mac</h2><pre class="code">git clone https://github.com/shahcolate/ring-libre
cd ring-libre && ./scripts/install.sh</pre></div></div>
        <div class="step"><div class="n">3</div><div class="stack" style="gap:4px"><h2>Pair your ring</h2><p class="sub">A one-time reset gives the ring a key only you hold. Sync first: the reset erases anything not yet synced.</p></div></div>
        <div class="step"><div class="n">4</div><div class="stack" style="gap:4px"><h2>Open it here</h2><p class="sub">Connect this app to your Mac, or open an export file.</p></div></div>
      </div>
      <div class="stack" style="gap:10px">
        <a class="btn" href="#connect">Connect to my Mac</a>
        <label class="btn ghost" style="flex-direction:row;color:var(--ink);font-size:15px">Open an export file<input id="file" type="file" accept=".json,.rlx,application/json" hidden></label>
        <button class="btn link" data-act="demo">Try it with demo data</button>
      </div>
      ${S.error ? `<p class="error">${esc(S.error)}</p>` : ''}
    </div>`;
  }

  function viewConnect() {
    const origin = location.origin;
    return `<div class="stack">
      <a href="#start" class="btn link" style="justify-content:flex-start;width:max-content">Back</a>
      <h1>Connect to your Mac.</h1>
      <p class="sub">Your Mac answers only this app's address, only with your token, and only with what you've granted.</p>
      <div class="glass stack" style="gap:8px"><h2>On your Mac</h2>
        <pre class="code">ringlibre grant web --metrics sleep,heart_rate,hrv,temperature,breathing,activity,device --days 60 --expires 2027-06-30
ringlibre serve --allow-origin ${esc(origin)}
tailscale serve --bg 8765</pre>
        <p class="small">Tailscale gives your Mac a private HTTPS address that only your own devices can reach. Install it on your Mac and phone first.</p></div>
      <form id="conn" class="stack" style="gap:12px">
        <label>Your Mac's address<input name="url" type="url" required placeholder="https://your-mac.your-tailnet.ts.net" value="${esc(S.conn?.url || '')}"></label>
        <label>Token<input name="token" type="password" required autocomplete="off" placeholder="Shown by ringlibre serve"></label>
        <label style="flex-direction:row;align-items:center;gap:10px;font-size:14px;color:var(--ink)"><input name="remember" type="checkbox" style="width:22px;min-height:22px;accent-color:var(--accent)">Remember on this device</label>
        <button class="btn" type="submit">Connect</button>
      </form>
      ${S.error ? `<p class="error">${esc(S.error)}</p>` : ''}
    </div>`;
  }

  function viewPrivateSetup() {
    return `<div class="stack" style="gap:16px">
      <span class="small" style="color:var(--accent)">ring-libre, private mode</span>
      <h1>Open the setup link from your Mac.</h1>
      <p class="sub">This app is running on your own Mac and only your devices can reach it. To sign this device in, run this on the Mac and open the link it prints, here, once:</p>
      <pre class="code">ringlibre serve --private</pre>
      <p class="small">The link carries a token after the #, which never reaches a server or a log. After that, add this page to your Home Screen.</p>
      ${S.error ? `<p class="error">${esc(S.error)} If you ran <code>--new-token</code>, open the new link.</p>` : ''}
    </div>`;
  }

  function viewPassphrase() {
    return `<form id="pass" class="stack">
      <h1>This export is locked.</h1><p class="sub">Your passphrase opens it here, in this browser. It's never sent anywhere.</p>
      <label>Passphrase<input name="p" type="password" required autocomplete="off"></label>
      <button class="btn" type="submit">Open</button>
      ${S.error ? `<p class="error">${esc(S.error)}</p>` : ''}
    </form>`;
  }

  // ---------- routing and events
  const ROUTES = { today: viewToday, nights: viewNights, signals: viewSignals, ai: viewAI, privacy: viewPrivacy, start: viewStart, connect: viewConnect, passphrase: viewPassphrase, private: viewPrivateSetup };
  const DATA_ROUTES = new Set(['today', 'nights', 'signals']);
  let pendingFile = null;

  function render() {
    let route = (location.hash || '#today').slice(1);
    if (!ROUTES[route]) route = 'today';
    if (DATA_ROUTES.has(route) && !S.data) route = PRIVATE ? 'private' : 'start';
    applyFinish();
    const tabs = $('#tabs');
    tabs.hidden = !S.data;
    tabs.querySelectorAll('a').forEach((a) => { if (a.dataset.tab === route) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
    $('#view').innerHTML = (S.source === 'demo' && S.data ? '<div class="demo-flag">Demo data</div>' : '') + ROUTES[route]();
  }

  document.addEventListener('click', (e) => {
    const t = e.target.closest('[data-finish],[data-act]');
    if (!t) return;
    if (t.dataset.finish) { S.finish = t.dataset.finish; save(); render(); }
    if (t.dataset.act === 'demo') loadDemo();
    if (t.dataset.act === 'forget' && confirm('Forget your data and connection on this device? Your Mac keeps everything.')) forgetDevice();
    if (t.dataset.act === 'refresh') refresh();
  });

  document.addEventListener('change', async (e) => {
    if (e.target.id === 'remember') { S.remember = e.target.checked; save(); }
    if (e.target.id === 'file' && e.target.files[0]) {
      const f = e.target.files[0], buf = await f.arrayBuffer(), head = new TextDecoder().decode(new Uint8Array(buf).slice(0, 4));
      if (head.startsWith('RLX')) { pendingFile = buf; S.error = null; location.hash = '#passphrase'; return; }
      try { setData(fromExport(JSON.parse(new TextDecoder().decode(buf))), 'file'); }
      catch { S.error = "That file isn't a ring-libre export."; render(); }
    }
  });

  document.addEventListener('submit', async (e) => {
    e.preventDefault();
    const form = new FormData(e.target);
    const btn = e.target.querySelector('button[type=submit]'); if (btn) { btn.disabled = true; btn.textContent = 'Working…'; }
    if (e.target.id === 'conn') {
      const url = String(form.get('url')).trim(), token = String(form.get('token')).trim();
      try {
        if (location.protocol === 'https:' && url.startsWith('http:')) throw new Error('Use your Mac\u2019s https address from tailscale serve. Browsers block plain http from a secure page.');
        S.conn = { url, token }; S.remember = form.get('remember') === 'on';
        setData(await fromMac(url, token), 'mac');
      } catch (err) { S.error = err.message; render(); }
    }
    if (e.target.id === 'pass') {
      try { setData(fromExport(await decryptExport(pendingFile, String(form.get('p')))), 'file'); pendingFile = null; }
      catch (err) { S.error = err.message; render(); }
    }
  });

  function setData(data, source) {
    S.data = data; S.source = source; S.error = null;
    if (!S.finish) S.finish = data?.status?.finish || 'Silver';
    save();
    location.hash = '#today'; render();
  }

  async function loadDemo() {
    const r = await fetch('demo.json'); S.remember = false; S.conn = null;
    setData(await r.json(), 'demo');
  }

  window.addEventListener('hashchange', () => {
    if (PRIVATE && takeToken()) { refresh(); return; }
    render(); $('#view').focus({ preventScroll: true }); window.scrollTo(0, 0);
  });

  // ---------- start
  let PRIVATE = false;
  try {
    const saved = JSON.parse(localStorage.getItem(STORE_KEY) || 'null');
    if (saved?.remember) Object.assign(S, { remember: true, conn: saved.conn, finish: saved.finish, source: saved.source, data: saved.data });
  } catch { localStorage.removeItem(STORE_KEY); }

  // A setup link from `ringlibre serve --private` carries the token after the #.
  // Keep it on this device only, and take it out of the address bar and history.
  function takeToken() {
    const m = location.hash.match(/^#token=([A-Za-z0-9_-]{20,})$/);
    if (!m) return false;
    S.conn = { url: location.origin, token: m[1] }; S.source = 'mac'; S.remember = true; S.error = null;
    history.replaceState(null, '', location.pathname + '#today');
    save();
    return true;
  }

  async function boot() {
    // Private mode: this page was served by `ringlibre serve --private` on your own Mac.
    try {
      const r = await fetch('api/mode', { cache: 'no-store' });
      PRIVATE = r.ok && (await r.json()).mode === 'private';
    } catch { PRIVATE = false; }
    if (PRIVATE) {
      takeToken();
      if (S.conn && S.conn.url !== location.origin) S.conn = null;
      if (S.conn) { S.source = 'mac'; await refresh(); }
    }
    render();
    if (!PRIVATE && S.source === 'mac' && S.conn) refresh();
  }
  boot();
  if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => {});
})();
