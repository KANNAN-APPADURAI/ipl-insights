/* IPL Insights frontend: plain JS + Chart.js. All data comes from /api (proxied by the Worker). */
'use strict';

const S = { meta: null, v: '', explore: null };
const app = document.getElementById('app');
const C = {
  champ: '#C24A30', pick: '#2B5FA8', other: '#C3CBC5', bar: '#2F6F5A', bowl: '#1D7F5F', bat: '#B9691F',
  neutral: '#8E978F', ink: '#14261E', muted: '#56665D', line: '#D8DED5', board: '#173D2E',
};
let charts = [];

/* ---------------------------------------------------------------- helpers */
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'html') el.innerHTML = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const kid of kids.flat(3)) {
    if (kid == null || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
const svgNS = 'http://www.w3.org/2000/svg';
function s(tag, attrs, ...kids) {
  const el = document.createElementNS(svgNS, tag);
  for (const [k, v] of Object.entries(attrs || {})) if (v != null) el.setAttribute(k, v);
  for (const kid of kids.flat()) if (kid != null) el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  return el;
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const pct = (p, d = 0) => (p == null ? '–' : `${(p * 100).toFixed(d)}%`);
const num = (v, d = 1) => (v == null ? '–' : Number(v).toFixed(d));
const signed = (v, d = 1) => (v == null ? '–' : `${v > 0 ? '+' : ''}${Number(v).toFixed(d)}`);
const dateFmt = (d, opts) => (d ? new Date(`${String(d).slice(0, 10)}T00:00:00`).toLocaleDateString('en-IN', opts || { day: 'numeric', month: 'short', year: 'numeric' }) : '–');
const shortDate = (d) => dateFmt(d, { day: 'numeric', month: 'short' });
const team = (name) => (S.meta?.teams || []).find((t) => t.team === name) || { team: name, short: name, color: C.neutral };
const swatch = (name) => h('span', { class: 'sw', style: `background:${team(name).color}`, 'aria-hidden': 'true' });
const go = (hash) => { if (location.hash === hash) route(); else location.hash = hash; };
const setUrl = (hash) => history.replaceState(null, '', hash);
function luminance(hex) {
  const c = hex.replace('#', '').match(/.{2}/g).map((x) => parseInt(x, 16) / 255).map((v) => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
  return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
}
function colorDistance(a, b) {
  const p = (x) => x.replace('#', '').match(/.{2}/g).map((v) => parseInt(v, 16));
  const [x, y] = [p(a), p(b)];
  return Math.hypot(x[0] - y[0], x[1] - y[1], x[2] - y[2]);
}

function clear() { charts.forEach((c) => c.destroy()); charts = []; app.replaceChildren(); }
function wake(show, text) {
  const el = document.getElementById('wake');
  el.textContent = text || 'Waking the server up. Free hosting sleeps when idle, so this can take up to a minute.';
  el.classList.toggle('show', show);
}

async function api(path, params = {}, { version = true } = {}) {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== '' && v != null) q.set(k, v);
  if (version && S.v) q.set('v', S.v);
  const url = `/api${path}${q.toString() ? `?${q}` : ''}`;
  const slow = setTimeout(() => wake(true), 2500);
  try {
    for (let attempt = 0; attempt < 40; attempt++) {
      let res;
      try { res = await fetch(url); } catch (e) { await sleep(3000); continue; }
      if (res.status === 503 || res.status === 502 || res.status === 504) {
        wake(true, 'The server is starting and loading the data. This page will fill in on its own.');
        await sleep(4000);
        continue;
      }
      const body = await res.json().catch(() => ({}));
      if (!res.ok) {
        const d = body.detail;
        throw new Error(typeof d === 'string' ? d : d?.message || `The server answered ${res.status}.`);
      }
      return body;
    }
    throw new Error('The server is taking too long to start. Try again in a minute.');
  } finally { clearTimeout(slow); wake(false); }
}

function chart(canvas, config) {
  if (!window.Chart) {
    canvas.replaceWith(h('p', { class: 'muted small' }, 'Charts could not load (the chart library is blocked on this network). The table below has the same data.'));
    return null;
  }
  const c = new window.Chart(canvas, config);
  charts.push(c);
  return c;
}
function setupChartDefaults() {
  if (!window.Chart) return;
  const d = window.Chart.defaults;
  d.font.family = '"Libre Franklin", "Helvetica Neue", Arial, sans-serif';
  d.font.size = 12;
  d.color = C.muted;
  d.borderColor = C.line;
  d.plugins.legend.display = false;
  d.plugins.tooltip.backgroundColor = C.ink;
  d.plugins.tooltip.padding = 10;
  d.plugins.tooltip.titleFont = { weight: '600' };
  d.maintainAspectRatio = false;
  d.animation = window.matchMedia('(prefers-reduced-motion: reduce)').matches ? false : { duration: 400 };
}

function table(columns, rows, opts = {}) {
  return h('div', { class: 'table-wrap' }, h('table', {},
    h('thead', {}, h('tr', {}, columns.map((c) => h('th', { class: c.left ? 'l' : null, scope: 'col' }, c.label)))),
    h('tbody', {}, rows.length ? rows.map((r, i) => h('tr', {}, columns.map((c) => {
      const v = c.render ? c.render(r, i) : r[c.key];
      return h('td', { class: [c.left ? 'l' : '', c.name ? 'name' : ''].join(' ').trim() || null }, v == null ? '–' : v);
    }))) : h('tr', {}, h('td', { colspan: columns.length, class: 'l muted' }, opts.empty || 'Nothing matches these settings.')))));
}

function seasonChips(current, onPick, { all = false } = {}) {
  const items = S.meta.seasons.map((x) => x.season);
  return scrollToPressed(h('div', { class: 'chips seasons', role: 'group', 'aria-label': 'Season' },
    all ? h('button', { class: 'chip', 'aria-pressed': String(current === 'all'), onclick: () => onPick('all') }, 'All seasons') : null,
    items.map((y) => h('button', { class: 'chip', 'aria-pressed': String(String(current) === String(y)), onclick: () => onPick(y) }, y))));
}

// On phones a row of season chips scrolls sideways; bring the selected one into view.
function scrollToPressed(row) {
  requestAnimationFrame(() => {
    const on = row.querySelector('[aria-pressed="true"]');
    if (on && row.scrollWidth > row.clientWidth) row.scrollLeft = on.offsetLeft - row.offsetLeft - row.clientWidth / 2 + on.offsetWidth / 2;
  });
  return row;
}

/* ---------------------------------------------------------------- router */
function parseHash() {
  const raw = location.hash.replace(/^#\/?/, '');
  const [path, query] = raw.split('?');
  return { parts: (path || 'season').split('/'), q: new URLSearchParams(query || '') };
}

async function route() {
  const { parts, q } = parseHash();
  const page = parts[0] || 'season';
  document.querySelectorAll('nav a').forEach((a) => {
    if (a.dataset.nav === page) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  });
  clear();
  app.append(h('div', { class: 'skeleton' }));
  try {
    if (!S.meta) {
      S.meta = await api('/meta', {}, { version: false });
      S.v = S.meta.data.version || '';
      setupChartDefaults();
    }
    const pages = { season: pageSeason, players: pagePlayers, matchup: pageMatchup, compare: pageCompare, tiers: pageTiers, explore: pageExplore, method: pageMethod };
    await (pages[page] || pageSeason)(parts, q);
    window.scrollTo({ top: 0 });
  } catch (e) {
    clear();
    app.append(h('div', { class: 'err' }, h('b', {}, 'This page could not load. '), e.message,
      h('p', {}, h('button', { class: 'btn ghost', onclick: route }, 'Try again'))));
  }
}
window.addEventListener('hashchange', route);
route();

/* ================================================================ SEASON */
async function pageSeason(parts) {
  const seasons = S.meta.seasons.map((x) => x.season);
  const season = Number(parts[1]) || seasons.at(-1);
  const d = await api(`/season/${season}`);
  clear();
  app.append(
    h('div', { class: 'page-head' },
      h('div', {}, h('h1', {}, `IPL ${season}`),
        h('p', { class: 'lede' }, `${d.matches} matches between ${dateFmt(d.start)} and ${dateFmt(d.end)}.`)),
      seasonChips(season, (y) => go(`#/season/${y}`))),
    plate(d), oddsRace(d), awards(d), tablesBlock(d));
}

function plate(d) {
  const champ = d.champion; const pick = d.predicted;
  const finalTxt = d.final ? `Beat ${d.runner_up} in the final, ${d.final.margin.replace(/^won /, '')}.`
    : d.in_progress ? `Season in progress: ${d.matches} matches played so far.` : 'The final is not in the data yet.';
  const champOdds = d.champion_odds_pre_playoffs;
  let pickSub = '';
  if (pick) {
    pickSub = d.model_called_it
      ? `The favourite went on to win the title.`
      : (champOdds ? `${champ} were given ${pct(champOdds.p_title)}.` : '');
  }
  return h('section', { class: 'plate', 'aria-label': 'Champion and predicted champion' },
    h('div', {},
      h('p', { class: 'k' }, 'Champions'),
      champ ? h('span', { class: 'stripe', style: `background:${team(champ).color}` }) : null,
      h('div', { class: 'team' }, champ || 'To be decided'),
      h('p', { class: 'sub' }, finalTxt)),
    h('div', {},
      h('p', { class: 'k' }, `${d.in_progress ? "Model's favourite now" : "Model's favourite before the playoffs"}${d.predicted_as_of ? `, ${dateFmt(d.predicted_as_of)}` : ''}`),
      pick ? h('span', { class: 'stripe', style: `background:${team(pick.team).color}` }) : null,
      h('div', { class: 'team' }, pick ? pick.team : '–'),
      pick ? h('p', { class: 'sub' }, h('span', { class: 'pct' }, pct(pick.p_title)), ' title chance. ', pickSub) : null));
}

function oddsRace(d) {
  const champ = d.champion; const pick = d.predicted?.team;
  const canvas = h('canvas', { role: 'img', 'aria-label': `Title chances for each team through the ${d.season} season` });
  const legend = h('div', { class: 'caps' },
    champ ? h('span', {}, h('span', { class: 'sw', style: `background:${C.champ}` }), `Champions: ${champ}`) : null,
    pick && pick !== champ ? h('span', {}, h('span', { class: 'sw', style: `background:${C.pick}` }), `${d.in_progress ? "Model's current favourite" : "Model's pre-playoff favourite"}: ${pick}`) : null,
    h('span', {}, h('span', { class: 'sw', style: `background:${C.other}` }), 'Other teams'));
  const sec = h('section', {},
    h('h2', {}, 'Title chances through the season'),
    h('p', { class: 'muted' }, 'After every match day the model re-rated the teams and replayed the rest of the season 5,000 times. Hover or tap the chart to see every team.'),
    legend, h('div', { class: 'chart-box' }, canvas));
  const labels = d.timeline.dates.map((x, i) => (i === 0 ? 'Pre-season' : shortDate(x)));
  const series = [...d.timeline.series].sort((a, b) => (a.team === champ) - (b.team === champ) || (a.team === pick) - (b.team === pick));
  queueMicrotask(() => chart(canvas, {
    type: 'line',
    data: {
      labels,
      datasets: series.map((sr) => {
        const color = sr.team === champ ? C.champ : sr.team === pick ? C.pick : C.other;
        const strong = sr.team === champ || sr.team === pick;
        return { label: sr.team, data: sr.p_title.map((p) => (p == null ? null : p * 100)), borderColor: color, backgroundColor: color,
          borderWidth: strong ? 2.5 : 1.25, pointRadius: 0, pointHoverRadius: 4, pointHitRadius: 8, tension: 0.15 };
      }),
    },
    options: {
      interaction: { mode: 'index', intersect: false },
      scales: {
        y: { min: 0, max: 100, ticks: { callback: (v) => `${v}%`, stepSize: 25 }, grid: { color: '#E4E9E1' } },
        x: { ticks: { maxTicksLimit: 8, maxRotation: 0 }, grid: { display: false } },
      },
      plugins: {
        tooltip: {
          itemSort: (a, b) => b.raw - a.raw,
          filter: (item, i, all) => { const v = all.map((x) => x.raw).sort((a, b) => b - a); return item.raw >= v[Math.min(5, v.length - 1)] && item.raw > 0.05; },
          callbacks: { label: (it) => ` ${team(it.dataset.label).short}: ${it.raw.toFixed(1)}%` },
        },
      },
    },
  }));
  return sec;
}

function awards(d) {
  const blocks = [
    ['Best batter', 'batting', (r) => `${r.runs} runs, strike rate ${num(r.strike_rate, 1)}, average ${num(r.average, 1)}`, (r) => `${signed(r.impact)} runs above average`, (r) => signed(r.impact)],
    ['Best bowler', 'bowling', (r) => `${r.wickets} wickets, economy ${num(r.economy, 2)}, best ${r.best}`, (r) => `${signed(r.impact)} runs saved vs average`, (r) => signed(r.impact)],
    ['Best all-rounder', 'allrounder', (r) => `${r.runs} runs (SR ${num(r.strike_rate, 0)}) and ${r.wickets} wickets (econ ${num(r.economy, 2)})`, (r) => `${signed(r.total_impact)} runs: ${signed(r.bat_impact)} bat, ${signed(r.bowl_impact)} ball`, (r) => signed(r.total_impact)],
    ['Best wicketkeeper', 'keeper', (r) => `${r.dismissals} dismissals (${r.stumpings} stumping${r.stumpings === 1 ? '' : 's'}) in ${r.matches_kept} matches, ${r.runs} runs`, (r) => `Keeper index ${signed(r.keeper_index, 2)}`, (r) => signed(r.keeper_index, 2)],
  ];
  const cat = { batting: 'batting', bowling: 'bowling', allrounder: 'allrounder', keeper: 'keeper' };
  return h('section', {},
    h('h2', {}, d.in_progress ? `Best of ${d.season} so far` : `Best of ${d.season}`),
    h('p', { class: 'muted' }, 'Ranked by impact: runs added (or saved) compared with an average player of the season in the same match situations. ',
      h('a', { href: '#/method' }, 'How this works')),
    h('div', { class: 'awards' }, blocks.map(([role, key, stat, imp, short]) => {
      const rows = d.awards[key] || [];
      const top = rows[0];
      return h('div', { class: 'award' },
        h('div', { class: 'role' }, role),
        top ? [
          h('div', { class: 'who' }, top.player),
          h('div', { class: 'small' }, swatch(top.team), top.team),
          h('div', { class: 'stat' }, stat(top)),
          h('div', { class: 'imp' }, imp(top)),
          rows.length > 1 ? h('ol', { start: 2 }, rows.slice(1).map((r) => h('li', {}, `${r.player} (${short(r)})`))) : null,
          h('p', { class: 'small' }, h('a', { href: `#/players?cat=${cat[key]}&season=${d.season}` }, 'Full leaderboard')),
        ] : h('p', { class: 'muted' }, 'Not enough data.'));
    })),
    h('div', { class: 'caps' },
      d.caps.orange ? h('span', {}, 'Orange Cap (most runs): ', h('b', {}, d.caps.orange.player), `, ${d.caps.orange.runs}`) : null,
      d.caps.purple ? h('span', {}, 'Purple Cap (most wickets): ', h('b', {}, d.caps.purple.player), `, ${d.caps.purple.wickets}`) : null));
}

function tablesBlock(d) {
  const acc = d.accuracy;
  return h('section', { class: 'grid2' },
    h('div', {},
      h('h2', {}, 'League table'),
      h('p', { class: 'muted small' }, 'League stage only. NRR is net run rate.'),
      table([
        { key: 'position', label: '#' },
        { label: 'Team', left: true, name: true, render: (r) => [swatch(r.team), r.team] },
        { key: 'played', label: 'P' }, { key: 'won', label: 'W' }, { key: 'lost', label: 'L' }, { key: 'no_result', label: 'NR' },
        { key: 'points', label: 'Pts' }, { label: 'NRR', render: (r) => signed(r.nrr, 3) },
      ], d.standings)),
    h('div', {},
      h('h2', {}, 'Playoffs'),
      table([
        { key: 'stage', label: 'Stage', left: true },
        { label: 'Match', left: true, render: (r) => `${team(r.team1).short} v ${team(r.team2).short}` },
        { label: 'Winner', left: true, name: true, render: (r) => (r.winner ? [swatch(r.winner), team(r.winner).short] : 'No result') },
        { key: 'margin', label: 'Margin', left: true },
      ], d.playoffs, { empty: 'No playoff games in the data.' }),
      acc.matches ? h('div', { class: 'facts' },
        h('div', { class: 'fact' }, h('div', { class: 'v' }, `${acc.correct} of ${acc.matches}`),
          h('div', { class: 'k' }, `matches called correctly by the model before they were played (${acc.pct}%). Single T20 games are close to a coin toss beforehand, so the model is more useful over a whole season.`))) : null));
}

/* ================================================================ PLAYERS */
const CATS = {
  batting: { label: 'Batting', min: 'Min balls faced', sorts: [['impact', 'Impact (runs above average)'], ['runs', 'Runs'], ['strike_rate', 'Strike rate'], ['average', 'Average'], ['sixes', 'Sixes'], ['impact_per_100', 'Impact per 100 balls']] },
  bowling: { label: 'Bowling', min: 'Min balls bowled', sorts: [['impact', 'Impact (runs saved)'], ['wickets', 'Wickets'], ['economy', 'Economy (lowest)'], ['average', 'Average (lowest)'], ['strike_rate', 'Strike rate (lowest)'], ['dot_pct', 'Dot-ball %'], ['impact_per_over', 'Impact per over']] },
  allrounder: { label: 'All-rounders', min: null, sorts: [['total_impact', 'Total impact'], ['bat_impact', 'Batting impact'], ['bowl_impact', 'Bowling impact'], ['runs', 'Runs'], ['wickets', 'Wickets']] },
  keeper: { label: 'Wicketkeepers', min: 'Min matches kept', sorts: [['keeper_index', 'Keeper index'], ['dismissals', 'Dismissals'], ['dismissals_per_match', 'Dismissals per match'], ['stumpings', 'Stumpings'], ['bat_impact', 'Batting impact'], ['runs', 'Runs']] },
};
const LABELS = {
  impact: 'Impact', runs: 'Runs', strike_rate: 'Strike rate', average: 'Average', sixes: 'Sixes', impact_per_100: 'Impact per 100 balls',
  wickets: 'Wickets', economy: 'Economy', dot_pct: 'Dot-ball %', impact_per_over: 'Impact per over', total_impact: 'Total impact',
  bat_impact: 'Batting impact', bowl_impact: 'Bowling impact', keeper_index: 'Keeper index', dismissals: 'Dismissals',
  dismissals_per_match: 'Dismissals per match', stumpings: 'Stumpings',
};

async function pagePlayers(_parts, q) {
  const cat = CATS[q.get('cat')] ? q.get('cat') : 'batting';
  const conf = CATS[cat];
  const seasonQ = q.get('season') || (q.get('from') ? 'custom' : String(S.meta.seasons.at(-1).season));
  const sort = q.get('sort') || conf.sorts[0][0];
  const params = { category: cat, sort, limit: 25, min: q.get('min') || '' };
  if (seasonQ === 'custom') { params.from = q.get('from'); params.to = q.get('to'); }
  else if (seasonQ !== 'all') params.season = seasonQ;
  const d = await api('/leaders', params);

  const state = { cat, season: seasonQ, sort, min: q.get('min') || '', from: q.get('from') || S.meta.date_min, to: q.get('to') || S.meta.date_max };
  const update = (patch) => {
    const st = { ...state, ...patch };
    const p = new URLSearchParams({ cat: st.cat });
    if (st.season === 'custom') { p.set('from', st.from); p.set('to', st.to); } else p.set('season', st.season);
    if (st.sort && st.sort !== CATS[st.cat].sorts[0][0] && !patch.cat) p.set('sort', st.sort);
    if (st.min && !patch.cat) p.set('min', st.min);
    go(`#/players?${p}`);
  };
  clear();
  const minNow = d.min_balls ?? d.min_matches;
  const rangeSel = h('select', { 'aria-label': 'Seasons', onchange: (e) => update({ season: e.target.value }) },
    S.meta.seasons.map((x) => h('option', { value: x.season, selected: String(x.season) === seasonQ }, x.season)),
    h('option', { value: 'all', selected: seasonQ === 'all' }, 'All seasons'),
    h('option', { value: 'custom', selected: seasonQ === 'custom' }, 'Custom dates'));
  const custom = seasonQ === 'custom' ? [
    h('label', { class: 'field' }, 'From', h('input', { type: 'date', value: state.from, min: S.meta.date_min, max: S.meta.date_max, onchange: (e) => update({ from: e.target.value }) })),
    h('label', { class: 'field' }, 'To', h('input', { type: 'date', value: state.to, min: S.meta.date_min, max: S.meta.date_max, onchange: (e) => update({ to: e.target.value }) })),
  ] : null;
  const canvas = h('canvas', { role: 'img', 'aria-label': `Top players by ${LABELS[sort] || sort}` });
  app.append(
    h('div', { class: 'page-head' }, h('div', {}, h('h1', {}, 'Players'),
      h('p', { class: 'lede' }, 'Leaderboards for any season or date range. Impact measures runs added or saved compared with an average player in the same situations.'))),
    h('div', { class: 'tabs', role: 'tablist', style: 'margin-top:22px' }, Object.entries(CATS).map(([k, c]) =>
      h('button', { class: 'tab', role: 'tab', 'aria-selected': String(k === cat), onclick: () => update({ cat: k, sort: null, min: '' }) }, c.label))),
    h('div', { class: 'row', style: 'margin-top:16px' },
      h('label', { class: 'field' }, 'Seasons', rangeSel), custom,
      h('label', { class: 'field' }, 'Rank by', h('select', { onchange: (e) => update({ sort: e.target.value }) },
        conf.sorts.map(([k, l]) => h('option', { value: k, selected: k === sort }, l)))),
      conf.min ? h('label', { class: 'field' }, conf.min, h('input', { type: 'number', min: 0, value: minNow, onchange: (e) => update({ min: e.target.value }) })) : null),
    h('p', { class: 'muted small' }, qualifier(d)),
    h('section', { style: 'margin-top:18px' }, h('div', { class: 'chart-box short' }, canvas)),
    h('section', { style: 'margin-top:18px' }, table(playerColumns(cat), d.rows)));
  const top = d.rows.slice(0, 10);
  chart(canvas, {
    type: 'bar',
    data: { labels: top.map((r) => `${r.player} (${team(r.team).short})`), datasets: [{ data: top.map((r) => r[sort]), backgroundColor: C.bar, borderRadius: 4, barThickness: 16 }] },
    options: {
      indexAxis: 'y',
      scales: { x: { grid: { color: '#E4E9E1' }, title: { display: true, text: LABELS[sort] || sort } }, y: { grid: { display: false }, ticks: { color: C.ink } } },
      plugins: { tooltip: { callbacks: { label: (it) => ` ${LABELS[sort] || sort}: ${it.raw}` } } },
    },
  });
}

function qualifier(d) {
  if (d.category === 'allrounder') return `Players who faced at least ${d.min_bat_balls} balls and bowled at least ${d.min_bowl_balls} balls, across ${d.matches_in_range} matches.`;
  if (d.category === 'keeper') return `Keepers with at least ${d.min_matches} matches behind the stumps, across ${d.matches_in_range} matches. Keeper index: half keeping (dismissals per match), half batting (impact per match), as z-scores.`;
  return `Players with at least ${d.min_balls} balls ${d.category === 'batting' ? 'faced' : 'bowled'}, across ${d.matches_in_range} matches.`;
}

function playerColumns(cat) {
  const p = { label: 'Player', left: true, name: true, render: (r) => r.player };
  const t = { label: 'Team', left: true, render: (r) => [swatch(r.team), team(r.team).short] };
  const rank = { label: '#', render: (r, i) => i + 1 };
  if (cat === 'batting') return [rank, p, t, { key: 'innings', label: 'Inns' }, { key: 'runs', label: 'Runs' }, { key: 'balls', label: 'Balls' },
    { key: 'average', label: 'Avg' }, { key: 'strike_rate', label: 'SR' }, { key: 'fours', label: '4s' }, { key: 'sixes', label: '6s' },
    { label: '50/100', render: (r) => `${r.fifties}/${r.hundreds}` }, { key: 'high_score', label: 'HS' }, { label: 'Impact', render: (r) => signed(r.impact) }];
  if (cat === 'bowling') return [rank, p, t, { key: 'innings', label: 'Inns' }, { key: 'overs', label: 'Overs' }, { key: 'wickets', label: 'Wkts' },
    { key: 'economy', label: 'Econ' }, { key: 'average', label: 'Avg' }, { key: 'strike_rate', label: 'SR' }, { key: 'dot_pct', label: 'Dot %' },
    { key: 'best', label: 'Best' }, { label: 'Impact', render: (r) => signed(r.impact) }];
  if (cat === 'allrounder') return [rank, p, t, { key: 'matches', label: 'M' }, { key: 'runs', label: 'Runs' }, { key: 'strike_rate', label: 'SR' },
    { key: 'wickets', label: 'Wkts' }, { key: 'economy', label: 'Econ' }, { key: 'catches', label: 'Ct' },
    { label: 'Bat impact', render: (r) => signed(r.bat_impact) }, { label: 'Bowl impact', render: (r) => signed(r.bowl_impact) }, { label: 'Total', render: (r) => signed(r.total_impact) }];
  return [rank, p, t, { key: 'matches_kept', label: 'Kept' }, { key: 'catches', label: 'Ct' }, { key: 'stumpings', label: 'St' },
    { key: 'dismissals_per_match', label: 'Dis/match' }, { key: 'byes_per_match', label: 'Byes/match' }, { key: 'runs', label: 'Runs' },
    { key: 'strike_rate', label: 'SR' }, { label: 'Bat impact', render: (r) => signed(r.bat_impact) }, { label: 'Index', render: (r) => signed(r.keeper_index, 2) }];
}

/* ================================================================ COMPARE + TIERS */
const ROLE_LABEL = { batsman: 'Batter', bowler: 'Bowler', allrounder: 'All-rounder' };
const TIER_ORDER = ['S', 'A', 'B', 'C', 'D', 'E'];
const tierBadge = (t) => h('span', { class: `tier tier-${t || 'none'}`, title: t ? `Tier ${t}` : 'Not enough matches to rank' }, t || '–');
const compareHash = (p) => `#/compare?${new URLSearchParams(p)}`;

function rangeSelect(value, onChange) {
  return h('label', { class: 'field' }, 'Seasons', h('select', { onchange: (e) => onChange(e.target.value) },
    h('option', { value: 'all', selected: value === 'all' }, 'All seasons'),
    [...S.meta.seasons].reverse().map((x) => h('option', { value: x.season, selected: String(x.season) === value }, x.season))));
}

async function pageCompare(_parts, q) {
  const st = { a: q.get('a') || 'V Kohli', b: q.get('b') || 'RG Sharma', season: q.get('season') || 'all' };
  const update = (patch) => go(compareHash({ ...st, ...patch }));
  const picker = (key, label) => h('label', { class: 'field' }, label, h('input', {
    type: 'text', list: 'player-names', value: st[key], placeholder: 'Type a name',
    onchange: (e) => { const v = e.target.value.trim(); if (S.meta.players.includes(v)) update({ [key]: v }); else e.target.value = st[key]; },
  }));
  clear();
  const out = h('div', {}, h('div', { class: 'skeleton', style: 'margin-top:24px' }));
  app.append(
    h('div', { class: 'page-head' }, h('div', {}, h('h1', {}, 'Compare players'),
      h('p', { class: 'lede' }, 'Put two players side by side, including what happened when they faced each other.'))),
    h('datalist', { id: 'player-names' }, S.meta.players.map((p) => h('option', { value: p }))),
    h('section', { class: 'panel row', style: 'margin-top:20px' },
      picker('a', 'Player A'), h('span', { class: 'vs', 'aria-hidden': 'true' }, 'v'), picker('b', 'Player B'),
      rangeSelect(st.season, (v) => update({ season: v })),
      h('button', { class: 'btn ghost', onclick: () => update({ a: st.b, b: st.a }) }, 'Swap')),
    out);
  try {
    const d = await api('/compare', { a: st.a, b: st.b, season: st.season === 'all' ? '' : st.season });
    out.replaceChildren(...compareView(d));
  } catch (e) { out.replaceChildren(h('p', { class: 'err', style: 'margin-top:24px' }, e.message)); }
}

function compareView(d) {
  const { a, b } = d;
  const overs = (n) => (n ? `${Math.floor(n / 6)}.${n % 6}` : null);
  // [label, value, 1 = higher is better, -1 = lower is better, 0 = not judged]
  const groups = [
    ['Overall', [['Matches', (p) => p.matches, 0], ['Rating', (p) => p.rating, a.role === b.role ? 1 : 0]]],
    ['Batting', [['Runs', (p) => (p.balls_faced ? p.runs : null), 1], ['Average', (p) => p.batting_average, 1], ['Strike rate', (p) => p.strike_rate, 1],
      ['Fours', (p) => (p.balls_faced ? p.fours : null), 1], ['Sixes', (p) => (p.balls_faced ? p.sixes : null), 1], ['Batting impact', (p) => (p.balls_faced ? p.bat_impact : null), 1]]],
    ['Bowling', [['Overs', (p) => overs(p.balls_bowled), 0], ['Wickets', (p) => (p.balls_bowled ? p.wickets : null), 1], ['Economy', (p) => p.economy, -1],
      ['Average', (p) => p.bowling_average, -1], ['Dot-ball %', (p) => p.dot_pct, 1], ['Bowling impact', (p) => (p.balls_bowled ? p.bowl_impact : null), 1]]],
  ];
  const card = (p) => h('div', { class: 'award' },
    h('div', { class: 'role' }, ROLE_LABEL[p.role]),
    h('div', { class: 'who' }, tierBadge(p.tier), ' ', p.player),
    h('div', { class: 'small' }, swatch(p.team), p.team),
    h('p', { class: 'muted small' }, p.tier ? `Ranked ${p.rank} of ${p.of} in this role` : `Unranked: needs ${d.min_matches} matches`));
  const cell = (mine, other, dir) => {
    if (mine == null) return '–';
    const better = dir && other != null && (mine - other) * dir > 0;
    return better ? h('b', { class: 'better' }, mine) : mine;
  };
  const statTables = groups.map(([title, stats]) => {
    const rows = stats.filter(([, f]) => f(a) != null || f(b) != null);
    if (!rows.length) return null;
    return h('div', {}, h('h3', { style: 'margin:22px 0 8px' }, title), table([
      { label: a.player, render: ([, f, dir]) => cell(f(a), f(b), dir) },
      { label: '', render: ([label]) => h('span', { class: 'muted' }, label) },
      { label: b.player, render: ([, f, dir]) => cell(f(b), f(a), dir) },
    ], rows));
  });
  const canvas = h('canvas', { role: 'img', 'aria-label': 'Impact in each season for both players' });
  const years = [...new Set(d.seasons.map((x) => x.season))];
  const colorA = C.pick; const colorB = C.champ;
  queueMicrotask(() => chart(canvas, {
    type: 'bar',
    data: { labels: years, datasets: [[a, colorA], [b, colorB]].map(([p, color]) => ({ label: p.player, backgroundColor: color, borderRadius: 3,
      data: years.map((y) => d.seasons.find((x) => x.season === y && x.player === p.player)?.impact ?? null) })) },
    options: { scales: { y: { title: { display: true, text: 'Impact (runs above average)' }, grid: { color: '#E4E9E1' } }, x: { grid: { display: false } } } },
  }));
  const duelBox = (bat, bowl, x) => h('div', {}, h('h3', {}, `${bat.player} batting, ${bowl.player} bowling`),
    x.balls || x.runs ? h('div', { class: 'facts' }, [
      [x.runs, `runs off ${x.balls} balls`], [x.dismissals, `time${x.dismissals === 1 ? '' : 's'} dismissed`],
      [x.balls ? num((100 * x.runs) / x.balls, 1) : '–', 'strike rate'], [`${x.fours} / ${x.sixes}`, 'fours / sixes'], [x.dots, 'dot balls'],
    ].map(([v, k]) => h('div', { class: 'fact' }, h('div', { class: 'v' }, v), h('div', { class: 'k' }, k))))
      : h('p', { class: 'muted' }, 'They never faced each other this way in this range.'));
  return [
    h('section', { class: 'duo', style: 'margin-top:24px' }, card(a), card(b)),
    h('section', {}, statTables),
    h('section', {}, h('h2', {}, 'Head to head'), duelBox(a, b, d.a_batting), h('div', { style: 'margin-top:20px' }, duelBox(b, a, d.b_batting))),
    h('section', {}, h('h2', {}, 'Season by season'),
      h('div', { class: 'caps' }, [[a, colorA], [b, colorB]].map(([p, c]) => h('span', {}, h('span', { class: 'sw', style: `background:${c}` }), p.player))),
      h('div', { class: 'chart-box short' }, canvas)),
  ];
}

async function pageTiers(_parts, q) {
  const st = { role: ROLE_LABEL[q.get('role')] ? q.get('role') : 'batsman', season: q.get('season') || String(S.meta.seasons.at(-1).season) };
  const update = (patch) => go(`#/tiers?${new URLSearchParams({ ...st, ...patch })}`);
  const d = await api('/tiers', { season: st.season === 'all' ? '' : st.season });
  clear();
  const rows = d.rows.filter((r) => r.role === st.role);
  app.append(
    h('div', { class: 'page-head' }, h('div', {}, h('h1', {}, 'Tier list'),
      h('p', { class: 'lede' }, 'Players ranked S, then A to E, against others in the same role.'))),
    h('div', { class: 'tabs', role: 'tablist', style: 'margin-top:22px' }, Object.entries(ROLE_LABEL).map(([k, l]) =>
      h('button', { class: 'tab', role: 'tab', 'aria-selected': String(k === st.role), onclick: () => update({ role: k }) }, `${l}s`))),
    h('div', { class: 'row', style: 'margin-top:16px' }, rangeSelect(st.season, (v) => update({ season: v }))),
    h('p', { class: 'muted small' }, `${rows.length} players with at least ${d.min_matches} matches. Tap a name to compare. `, h('a', { href: '#/method' }, 'How tiers work')),
    h('section', { class: 'tier-board' }, TIER_ORDER.map((t) => {
      const list = rows.filter((r) => r.tier === t);
      const first = rows[0]?.player;
      return h('div', { class: 'tier-row' }, tierBadge(t), h('div', { class: 'chips' },
        list.length ? list.map((r) => h('a', { class: 'chip', title: `#${r.rank}, rating ${r.rating}, ${r.matches} matches`,
          href: compareHash({ a: r.player, b: r.player === first ? (rows[1]?.player || '') : first, season: st.season }) }, swatch(r.team), r.player))
          : h('span', { class: 'muted small' }, 'No players')));
    })));
}

/* ================================================================ MATCH-UP + PITCH */
const DAY = 86400000;
const toDay = (iso) => Math.round(Date.parse(`${iso}T00:00:00Z`) / DAY);
const fromDay = (n) => new Date(n * DAY).toISOString().slice(0, 10);

async function pageMatchup(_parts, q) {
  const min = toDay(S.meta.date_min); const max = toDay(S.meta.date_max);
  const st = {
    from: q.get('from') || S.meta.seasons.at(-Math.min(2, S.meta.seasons.length)).start, to: q.get('to') || S.meta.date_max,
    a: q.get('a') || 'Chennai Super Kings', b: q.get('b') || 'Mumbai Indians',
    scope: q.get('scope') || 'all', venue: q.get('venue') || '',
  };
  clear();
  const out = h('div', {});
  const pitchOut = h('div', {});
  const fromLbl = h('span', {}); const toLbl = h('span', {});
  const r1 = h('input', { type: 'range', min, max, step: 1, value: toDay(st.from), 'aria-label': 'Start date' });
  const r2 = h('input', { type: 'range', min, max, step: 1, value: toDay(st.to), 'aria-label': 'End date' });
  const fill = h('div', { class: 'fill' });
  const nS = S.meta.seasons.length;
  const ticks = h('div', { class: 'ticks', 'aria-hidden': 'true' }, S.meta.seasons.map((x, i) =>
    h('span', { class: nS > 10 && (nS - 1 - i) % 2 ? 'alt' : null, style: `left:${((toDay(x.start) - min) / (max - min)) * 100}%` }, x.season)));
  const selA = teamSelect(st.a, 'Team A'); const selB = teamSelect(st.b, 'Team B');
  const presets = h('div', { class: 'chips seasons', role: 'group', 'aria-label': 'Quick ranges' },
    h('button', { class: 'chip', onclick: () => setRange(S.meta.date_min, S.meta.date_max) }, 'All'),
    S.meta.seasons.map((x) => h('button', { class: 'chip', onclick: () => setRange(x.start, x.end) }, x.season)));

  function paintSlider() {
    let a = +r1.value; let b = +r2.value;
    if (a > b) [a, b] = [b, a];
    fill.style.left = `${((a - min) / (max - min)) * 100}%`;
    fill.style.width = `${((b - a) / (max - min)) * 100}%`;
    fromLbl.textContent = dateFmt(fromDay(a)); toLbl.textContent = dateFmt(fromDay(b));
    st.from = fromDay(a); st.to = fromDay(b);
    presets.querySelectorAll('.chip').forEach((c, i) => {
      const x = i === 0 ? { start: S.meta.date_min, end: S.meta.date_max } : S.meta.seasons[i - 1];
      c.setAttribute('aria-pressed', String(st.from === x.start && st.to === x.end));
    });
  }
  function setRange(f, t) { r1.value = toDay(f); r2.value = toDay(t); paintSlider(); refresh(); }
  let timer;
  const refreshSoon = () => { clearTimeout(timer); timer = setTimeout(refresh, 350); };
  r1.addEventListener('input', paintSlider); r2.addEventListener('input', paintSlider);
  r1.addEventListener('change', refreshSoon); r2.addEventListener('change', refreshSoon);
  selA.addEventListener('change', () => { st.a = selA.value; refresh(); });
  selB.addEventListener('change', () => { st.b = selB.value; refresh(); });

  app.append(
    h('div', { class: 'page-head' }, h('div', {}, h('h1', {}, 'Match-up & pitch'),
      h('p', { class: 'lede' }, 'Choose a date range and two teams. The model rates every team on the matches in that range and gives each side a win probability.'))),
    h('section', { class: 'panel', style: 'margin-top:20px' },
      h('div', { class: 'slider-labels' }, fromLbl, toLbl),
      h('div', { class: 'slider' }, h('div', { class: 'track' }), fill, r1, r2), ticks,
      h('div', { style: 'margin-top:12px' }, presets),
      h('div', { class: 'row', style: 'margin-top:18px' },
        h('label', { class: 'field' }, 'Team A', selA), h('span', { class: 'vs', 'aria-hidden': 'true' }, 'v'),
        h('label', { class: 'field' }, 'Team B', selB),
        h('button', { class: 'btn ghost', onclick: () => { [st.a, st.b] = [st.b, st.a]; selA.value = st.a; selB.value = st.b; refresh(); } }, 'Swap teams'))),
    out, pitchOut);
  paintSlider();
  await refresh();

  async function refresh() {
    if (st.a === st.b) { out.replaceChildren(h('p', { class: 'err', style: 'margin-top:24px' }, 'Pick two different teams.')); return; }
    setUrl(`#/matchup?${new URLSearchParams({ from: st.from, to: st.to, a: st.a, b: st.b, scope: st.scope, venue: st.venue })}`);
    out.replaceChildren(h('div', { class: 'skeleton', style: 'margin-top:24px' }));
    charts.forEach((c) => c.destroy()); charts = [];
    try {
      const [m, p] = await Promise.all([
        api('/matchup', { team_a: st.a, team_b: st.b, from: st.from, to: st.to }),
        api('/pitch', pitchParams()),
      ]);
      out.replaceChildren(matchupView(m));
      pitchOut.replaceChildren(pitchView(p, st, async (patch) => { Object.assign(st, patch); await refreshPitch(); }));
    } catch (e) { out.replaceChildren(h('p', { class: 'err', style: 'margin-top:24px' }, e.message)); }
  }
  function pitchParams() {
    return { from: st.from, to: st.to, venue: st.venue, team_a: st.scope === 'h2h' ? st.a : '', team_b: st.scope === 'h2h' ? st.b : '', only_h2h: st.scope === 'h2h' ? 1 : '' };
  }
  async function refreshPitch() {
    setUrl(`#/matchup?${new URLSearchParams({ from: st.from, to: st.to, a: st.a, b: st.b, scope: st.scope, venue: st.venue })}`);
    try {
      const p = await api('/pitch', pitchParams());
      charts.filter((c) => c.canvas.dataset.kind === 'pitch').forEach((c) => c.destroy());
      charts = charts.filter((c) => c.canvas && c.canvas.dataset.kind !== 'pitch');
      pitchOut.replaceChildren(pitchView(p, st, async (patch) => { Object.assign(st, patch); await refreshPitch(); }));
    } catch (e) { pitchOut.replaceChildren(h('p', { class: 'err' }, e.message)); }
  }
}

function teamSelect(value, label) {
  return h('select', { 'aria-label': label }, S.meta.teams.map((t) =>
    h('option', { value: t.team, selected: t.team === value }, `${t.team}${t.last_season < S.meta.seasons.at(-1).season ? ` (to ${t.last_season})` : ''}`)));
}

function matchupView(m) {
  const A = m.team_a; const B = m.team_b;
  let ca = team(A.team).color; let cb = team(B.team).color;
  if (colorDistance(ca, cb) < 70) cb = C.neutral;
  const pa = m.probability.team_a; const pb = m.probability.team_b;
  const fav = m.favourite === A.team ? A : B;
  const favP = Math.max(pa, pb);
  const h2h = m.head_to_head;
  const textOn = (c) => (luminance(c) > 0.45 ? C.ink : '#fff');
  return h('section', {},
    h('h2', {}, 'Win probability'),
    h('div', { class: 'prob', role: 'img', 'aria-label': `${A.team} ${pct(pa)}, ${B.team} ${pct(pb)}` },
      h('div', { class: 'prob-bar' },
        h('div', { style: `flex:${pa};background:${ca};color:${textOn(ca)}` }, pct(pa)),
        h('div', { style: `flex:${pb};background:${cb};color:${textOn(cb)}` }, pct(pb))),
      h('div', { class: 'prob-names' }, h('span', {}, A.team), h('span', {}, B.team))),
    h('p', { style: 'margin-top:12px;font-size:1.05rem' },
      Math.abs(pa - pb) < 0.04 ? `Too close to call on ${m.matches_used} matches in this range.`
        : `${fav.team} are favourites at ${pct(favP)}, based on ${m.matches_used} matches in this range.`),
    m.notes.map((n) => h('p', { class: 'muted small' }, n)),
    h('div', { class: 'facts' },
      h('div', { class: 'fact' }, h('div', { class: 'v' }, pct(m.components.results_model)), h('div', { class: 'k' }, `Results model: ${A.short}'s chance from wins and losses`)),
      h('div', { class: 'fact' }, h('div', { class: 'v' }, pct(m.components.margin_model)), h('div', { class: 'k' }, `Margin model: ${A.short}'s chance from net run rate margins`)),
      h('div', { class: 'fact' }, h('div', { class: 'v' }, `${h2h.team_a_wins}–${h2h.team_b_wins}`), h('div', { class: 'k' }, `Head to head in range (${A.short} first)${h2h.no_result ? `, ${h2h.no_result} no result` : ''}`)),
      h('div', { class: 'fact' }, h('div', { class: 'v' }, pct(pa)), h('div', { class: 'k' }, `${A.short}'s final chance: the two models averaged, then adjusted for the head-to-head record`))),
    h('div', { class: 'grid2', style: 'margin-top:26px' },
      h('div', {},
        h('h3', {}, 'Form and record in range'),
        table([
          { label: 'Team', left: true, name: true, render: (r) => [swatch(r.team), r.team] },
          { label: 'W–L', render: (r) => `${r.won}–${r.lost}` },
          { label: 'NRR', render: (r) => signed(r.nrr, 2) },
          { label: 'Last 5', render: (r) => h('span', { class: 'form' }, r.form.map((f) => h('b', { class: f.result, title: `${f.result === 'W' ? 'Won' : f.result === 'L' ? 'Lost' : 'No result'} v ${f.opponent}, ${dateFmt(f.date)}` }, f.result))) },
        ], [A, B]),
        h('h3', { style: 'margin-top:22px' }, 'Team strength in this range'),
        h('p', { class: 'muted small' }, 'Chance of beating an average side, from the same two models.'),
        table([
          { label: 'Team', left: true, render: (r) => [swatch(r.team), r.team] },
          { label: 'vs average', render: (r) => pct(r.strength) },
        ], m.ratings)),
      h('div', {},
        h('h3', {}, `Head-to-head games (${h2h.played})`),
        table([
          { label: 'Date', left: true, render: (r) => dateFmt(r.date) },
          { key: 'stage', label: 'Stage', left: true },
          { label: 'Winner', left: true, name: true, render: (r) => (r.winner ? [swatch(r.winner), team(r.winner).short] : 'No result') },
          { key: 'score', label: 'Score', left: true },
          { label: 'Pitch', render: (r) => (r.pitch_class ? h('span', { class: `badge ${r.pitch_class}` }, r.pitch_class) : '–') },
        ], h2h.matches, { empty: 'These teams did not meet in this range.' }))));
}

/* ---------- pitch report: the strip */
const PITCH_LIM = 2.4;
function pitchStrip(rows, avg, onPick) {
  const W = 1000; const top = 34; const sh = 112; const x0 = 70; const x1 = 930;
  const xOf = (v) => x0 + ((Math.max(-PITCH_LIM, Math.min(PITCH_LIM, v)) + PITCH_LIM) / (2 * PITCH_LIM)) * (x1 - x0);
  const n = rows.length;
  const r = n > 300 ? 3.2 : n > 120 ? 4.5 : n > 50 ? 6 : 7.5;
  const placed = [];
  const cy0 = top + sh / 2;
  const dots = [...rows].sort((a, b) => a.pitch_index - b.pitch_index).map((row) => {
    const x = xOf(row.pitch_index);
    let y = cy0;
    for (let k = 0; k < 40; k++) {
      const off = Math.ceil(k / 2) * (r * 2 + 1) * (k % 2 ? -1 : 1);
      const yy = cy0 + off;
      if (yy < top + r + 2 || yy > top + sh - r - 2) continue;
      if (placed.every((p) => Math.hypot(p.x - x, p.y - yy) >= r * 2 + 0.6)) { y = yy; break; }
    }
    placed.push({ x, y });
    const label = `${dateFmt(row.match_date)}: ${row.teams} at ${row.venue}. Run rate ${num(row.run_rate, 2)}, ${num(row.wkts_per_20, 1)} wickets per 20 overs, index ${signed(row.pitch_index, 2)} (${row.pitch_class}).`;
    const g = s('circle', { cx: x.toFixed(1), cy: y.toFixed(1), r, fill: '#FFFFFF', stroke: C.ink, 'stroke-width': n > 120 ? 1 : 1.4, tabindex: n <= 120 ? 0 : null, role: 'button', 'aria-label': label, style: 'cursor:pointer' }, s('title', {}, label));
    g.addEventListener('click', () => onPick(row, label));
    g.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onPick(row, label); } });
    return g;
  });
  const crease = (x) => s('line', { x1: x, x2: x, y1: top - 10, y2: top + sh + 10, stroke: '#FFFFFF', 'stroke-width': 3, opacity: 0.9 });
  const stumps = (x) => [-9, 0, 9].map((dy) => s('circle', { cx: x, cy: cy0 + dy, r: 2.6, fill: '#FFFFFF' }));
  const guide = (v, label) => [
    s('line', { x1: xOf(v), x2: xOf(v), y1: top, y2: top + sh, stroke: '#FFFFFF', 'stroke-width': 1.2, 'stroke-dasharray': '4 5', opacity: 0.85 }),
    s('text', { x: xOf(v), y: top + sh + 22, 'text-anchor': 'middle', 'font-size': 13, fill: C.muted }, label)];
  return s('svg', { viewBox: `0 0 ${W} ${top + sh + 34}`, class: 'pitch-svg', role: 'group', 'aria-label': 'Pitch strip: each ball is one match, placed from bowling-friendly on the left to batting-friendly on the right' },
    s('defs', {}, s('linearGradient', { id: 'pitchGrad', x1: 0, x2: 1, y1: 0, y2: 0 },
      s('stop', { offset: '0%', 'stop-color': C.bowl }), s('stop', { offset: '50%', 'stop-color': '#A8ADA4' }), s('stop', { offset: '100%', 'stop-color': C.bat }))),
    s('rect', { x: 0, y: top, width: W, height: sh, rx: 4, fill: 'url(#pitchGrad)' }),
    crease(22), crease(58), crease(W - 22), crease(W - 58), stumps(22), stumps(W - 22),
    guide(-0.5, '−0.5'), guide(0.5, '+0.5'),
    avg != null ? [s('line', { x1: xOf(avg), x2: xOf(avg), y1: top - 16, y2: top + sh + 4, stroke: C.ink, 'stroke-width': 2.5 }),
      s('text', { x: xOf(avg), y: top - 20, 'text-anchor': 'middle', 'font-size': 14, 'font-weight': 700, fill: C.ink }, `Average ${signed(avg, 2)}`)] : null,
    dots);
}

function miniStrip(v) {
  const W = 140; const xOf = (x) => 6 + ((Math.max(-PITCH_LIM, Math.min(PITCH_LIM, x)) + PITCH_LIM) / (2 * PITCH_LIM)) * (W - 12);
  return s('svg', { viewBox: `0 0 ${W} 16`, class: 'mini-strip', 'aria-hidden': 'true' },
    s('defs', {}, s('linearGradient', { id: 'mg', x1: 0, x2: 1 }, s('stop', { offset: '0%', 'stop-color': C.bowl }), s('stop', { offset: '50%', 'stop-color': '#A8ADA4' }), s('stop', { offset: '100%', 'stop-color': C.bat }))),
    s('rect', { x: 0, y: 3, width: W, height: 10, rx: 2, fill: 'url(#mg)' }),
    s('circle', { cx: xOf(v), cy: 8, r: 5.5, fill: '#fff', stroke: C.ink, 'stroke-width': 1.5 }));
}

function pitchView(p, st, change) {
  const info = h('p', { class: 'small', style: 'min-height:1.5em;margin-top:6px' }, p.matches ? 'Tap or hover a ball to see that match.' : '');
  const scatter = h('canvas', { role: 'img', 'aria-label': 'Run rate against wickets per 20 overs for each match', 'data-kind': 'pitch' });
  const venueSel = h('select', { 'aria-label': 'Venue', onchange: (e) => change({ venue: e.target.value }) },
    h('option', { value: '' }, 'Any venue'), S.meta.venues.map((v) => h('option', { value: v.venue, selected: v.venue === st.venue }, v.venue)));
  const sec = h('section', {},
    h('h2', {}, 'Pitch report for the same dates'),
    h('p', { class: 'muted' }, 'Each match is judged on its combined run rate and wickets, compared with the average for its season. Scoring well above par with few wickets makes a batting pitch; the reverse makes a bowling pitch.'),
    h('div', { class: 'row', style: 'margin:14px 0 6px' },
      h('div', { class: 'chips', role: 'group', 'aria-label': 'Which matches' },
        h('button', { class: 'chip', 'aria-pressed': String(st.scope !== 'h2h'), onclick: () => change({ scope: 'all' }) }, 'All matches'),
        h('button', { class: 'chip', 'aria-pressed': String(st.scope === 'h2h'), onclick: () => change({ scope: 'h2h' }) }, `Only ${team(st.a).short} v ${team(st.b).short}`)),
      h('label', { class: 'field' }, 'Venue', venueSel)));
  if (!p.matches) { sec.append(h('p', { class: 'err' }, 'No completed matches for these settings. Widen the dates or pick another venue.')); return sec; }
  sec.append(
    h('div', { class: 'counts' },
      h('div', { style: `color:${C.bowl}` }, h('span', {}, p.counts.Bowling), 'bowling pitches'),
      h('div', { style: `color:${C.muted}` }, h('span', {}, p.counts.Balanced), 'balanced'),
      h('div', { style: `color:${C.bat}` }, h('span', {}, p.counts.Batting), 'batting pitches'),
      h('div', {}, h('span', { style: 'font-size:1.3rem' }, p.verdict))),
    pitchStrip(p.rows, p.avg_index, (row, label) => { info.textContent = label; }),
    h('div', { class: 'pitch-legend' }, h('span', { class: 'bo' }, 'Bowling-friendly'), h('span', { class: 'muted' }, 'Balanced'), h('span', { class: 'ba' }, 'Batting-friendly')),
    info,
    h('div', { class: 'grid2', style: 'margin-top:22px' },
      h('div', {},
        h('h3', {}, 'Venues'),
        table([
          { key: 'venue', label: 'Venue', left: true, name: true },
          { key: 'matches', label: 'M' },
          { label: 'Leans', left: true, render: (r) => h('span', {}, miniStrip(r.avg_index), ' ', h('span', { class: `badge ${r.verdict}` }, r.verdict)) },
          { label: '1st inns avg', render: (r) => num(r.avg_first_innings, 0) },
          { label: 'Bat-first wins', render: (r) => (r.bat_first_win_pct == null ? '–' : `${num(r.bat_first_win_pct, 0)}%`) },
        ], p.venues.slice(0, 15))),
      h('div', {},
        h('h3', {}, 'Run rate and wickets in each match'),
        h('div', { class: 'chart-box short' }, scatter),
        h('div', { class: 'caps' },
          [['Bowling', C.bowl], ['Balanced', C.neutral], ['Batting', C.bat]].map(([k, c]) => h('span', {}, h('span', { class: 'sw', style: `background:${c}` }), `${k} pitch`))))),
    h('h3', { style: 'margin-top:24px' }, 'Matches'),
    table([
      { label: 'Date', left: true, render: (r) => dateFmt(r.match_date) },
      { key: 'teams', label: 'Match', left: true },
      { key: 'venue', label: 'Venue', left: true },
      { key: 'first_innings', label: '1st inns' },
      { label: 'vs par', render: (r) => signed(r.vs_par, 0) },
      { key: 'second_innings', label: '2nd inns' },
      { label: 'Run rate', render: (r) => num(r.run_rate, 2) },
      { label: 'Wkts/20', render: (r) => num(r.wkts_per_20, 1) },
      { label: 'Pitch', render: (r) => h('span', { class: `badge ${r.pitch_class}` }, r.pitch_class) },
    ], p.rows.slice(0, 80)),
    ...(p.rows.length > 80 ? [h('p', { class: 'muted small' }, `Showing the latest 80 of ${p.rows.length} matches.`)] : []));
  queueMicrotask(() => chart(scatter, {
    type: 'scatter',
    data: { datasets: ['Bowling', 'Balanced', 'Batting'].map((k) => ({
      label: `${k} pitch`, data: p.rows.filter((r) => r.pitch_class === k).map((r) => ({ x: r.run_rate, y: r.wkts_per_20, r })),
      backgroundColor: { Bowling: C.bowl, Balanced: C.neutral, Batting: C.bat }[k], borderColor: '#fff', borderWidth: 1,
      pointRadius: p.rows.length > 200 ? 3.5 : 5, pointHoverRadius: 7 })) },
    options: {
      scales: { x: { title: { display: true, text: 'Run rate (both innings)' }, grid: { color: '#E4E9E1' } },
        y: { title: { display: true, text: 'Wickets per 20 overs' }, grid: { color: '#E4E9E1' } } },
      plugins: { tooltip: { callbacks: { label: (it) => { const r = it.raw.r; return ` ${dateFmt(r.match_date)} ${r.teams}: RR ${num(r.run_rate, 2)}, ${num(r.wkts_per_20, 1)} wkts/20`; } } } },
    },
  }));
  return sec;
}

/* ================================================================ EXPLORE */
const FILTER_UI = {
  team: { label: 'Team', kind: 'team' }, opponent: { label: 'Opponent', kind: 'team' }, venue: { label: 'Venue', kind: 'venue' },
  stage: { label: 'Stage', kind: 'list', options: ['League', 'Semi Final', '3rd Place Play-Off', 'Qualifier 1', 'Eliminator', 'Qualifier 2', 'Final'] },
  innings_no: { label: 'Innings', kind: 'list', options: ['1', '2'] }, phase: { label: 'Phase', kind: 'list', options: ['Powerplay', 'Middle', 'Death'] },
  pitch_class: { label: 'Pitch type', kind: 'list', options: ['Batting', 'Balanced', 'Bowling'] },
  wicket_kind: { label: 'Wicket type', kind: 'list', options: ['caught', 'bowled', 'lbw', 'run out', 'stumped', 'caught and bowled', 'hit wicket'] },
  player: { label: 'Player name contains', kind: 'text' }, batter: { label: 'Batter name contains', kind: 'text' }, bowler: { label: 'Bowler name contains', kind: 'text' },
};

function defaultSpec(ds) {
  const d = S.meta.explorer[ds].default;
  return { dataset: ds, mode: 'summary', group_by: [...d.group_by], metrics: [...d.metrics], columns: S.meta.explorer[ds].columns.slice(0, 8),
    filters: {}, sort: d.sort, dir: d.dir || 'desc', limit: 50, min: {} };
}

async function pageExplore(_parts, q) {
  let spec;
  try { spec = q.get('spec') ? JSON.parse(q.get('spec')) : null; } catch { spec = null; }
  if (!spec || !S.meta.explorer[spec.dataset]) spec = S.explore || defaultSpec('batting');
  spec = { ...defaultSpec(spec.dataset), ...spec, filters: { ...(spec.filters || {}) }, min: { ...(spec.min || {}) } };
  S.explore = spec;
  clear();
  const schema = S.meta.explorer[spec.dataset];
  const results = h('div', {});
  const rerender = () => go(`#/explore?spec=${encodeURIComponent(JSON.stringify(S.explore))}`);
  const toggle = (arr, key, maxN) => (arr.includes(key) ? arr.filter((x) => x !== key) : arr.length >= maxN ? arr : [...arr, key]);
  const chipGroup = (items, selected, onClick, label) => h('div', { class: 'chips', role: 'group', 'aria-label': label },
    items.map((it) => h('button', { class: 'chip', 'aria-pressed': String(selected.includes(it.key)), onclick: () => onClick(it.key) }, it.label)));
  const f = spec.filters;
  const filterField = (name) => {
    const ui = FILTER_UI[name]; if (!ui) return null;
    const set = (v) => { if (v === '' || v == null) delete f[name]; else f[name] = v; };
    if (ui.kind === 'text') return h('label', { class: 'field' }, ui.label, h('input', { type: 'text', value: f[name] || '', placeholder: 'e.g. Kohli', onchange: (e) => set(e.target.value.trim()) }));
    let opts = ui.options || [];
    if (ui.kind === 'team') opts = S.meta.teams.map((t) => t.team);
    if (ui.kind === 'venue') opts = S.meta.venues.map((v) => v.venue);
    const cur = Array.isArray(f[name]) ? f[name][0] : f[name];
    return h('label', { class: 'field' }, ui.label, h('select', { onchange: (e) => set(e.target.value ? (name === 'innings_no' ? Number(e.target.value) : [e.target.value]) : '') },
      h('option', { value: '' }, 'Any'), opts.map((o) => h('option', { value: o, selected: String(cur) === String(o) }, o))));
  };
  const metricsOrDims = spec.mode === 'rows'
    ? schema.columns.map((c) => ({ key: c, label: c.replace(/_/g, ' ') }))
    : [...schema.dims.filter((d) => spec.group_by.includes(d.key)), ...schema.metrics.filter((m) => spec.metrics.includes(m.key))];
  const seasonsSel = f.seasons || [];
  app.append(
    h('div', { class: 'page-head' }, h('div', {}, h('h1', {}, 'Explore'),
      h('p', { class: 'lede' }, 'Pick a category, choose what to group by and what to measure, add filters, then run it. Every query is read-only.'))),
    h('section', { class: 'panel qgrid', style: 'margin-top:20px' },
      h('div', {}, h('div', { class: 'lbl' }, 'Category'),
        chipGroup(Object.entries(S.meta.explorer).map(([k, v]) => ({ key: k, label: v.label })), [spec.dataset], (k) => { S.explore = defaultSpec(k); rerender(); }, 'Category')),
      h('div', {}, h('div', { class: 'lbl' }, 'Show'),
        chipGroup([{ key: 'summary', label: 'Totals grouped by…' }, { key: 'rows', label: 'Individual rows' }], [spec.mode], (k) => { spec.mode = k; rerender(); }, 'Show')),
      spec.mode === 'summary' ? [
        h('div', {}, h('div', { class: 'lbl' }, 'Group by (up to 3)'),
          chipGroup(schema.dims, spec.group_by, (k) => { spec.group_by = toggle(spec.group_by, k, 3); rerender(); }, 'Group by')),
        h('div', {}, h('div', { class: 'lbl' }, 'Measures (up to 8)'),
          chipGroup(schema.metrics, spec.metrics, (k) => { spec.metrics = toggle(spec.metrics, k, 8); rerender(); }, 'Measures')),
      ] : h('div', {}, h('div', { class: 'lbl' }, 'Columns'),
        chipGroup(schema.columns.map((c) => ({ key: c, label: c.replace(/_/g, ' ') })), spec.columns, (k) => { spec.columns = toggle(spec.columns, k, 20); rerender(); }, 'Columns')),
      h('div', {}, h('div', { class: 'lbl' }, 'Seasons'),
        h('div', { class: 'chips', role: 'group', 'aria-label': 'Seasons filter' },
          S.meta.seasons.map((x) => h('button', { class: 'chip', 'aria-pressed': String(seasonsSel.includes(x.season)),
            onclick: (e) => { f.seasons = toggle(f.seasons || [], x.season, 30); if (!f.seasons.length) delete f.seasons; e.target.setAttribute('aria-pressed', String((f.seasons || []).includes(x.season))); } }, x.season)))),
      h('div', { class: 'row' },
        h('label', { class: 'field' }, 'From', h('input', { type: 'date', value: f.from || '', min: S.meta.date_min, max: S.meta.date_max, onchange: (e) => { if (e.target.value) f.from = e.target.value; else delete f.from; } })),
        h('label', { class: 'field' }, 'To', h('input', { type: 'date', value: f.to || '', min: S.meta.date_min, max: S.meta.date_max, onchange: (e) => { if (e.target.value) f.to = e.target.value; else delete f.to; } })),
        schema.filters.map(filterField)),
      h('div', { class: 'row' },
        spec.mode === 'summary' && spec.group_by.length ? h('label', { class: 'field' }, 'Only rows where',
          h('select', { onchange: (e) => { spec.min.metric = e.target.value || undefined; } },
            h('option', { value: '' }, '(no minimum)'), schema.metrics.map((m) => h('option', { value: m.key, selected: spec.min.metric === m.key }, m.label)))) : null,
        spec.mode === 'summary' && spec.group_by.length ? h('label', { class: 'field' }, 'is at least',
          h('input', { type: 'number', value: spec.min.value ?? '', onchange: (e) => { spec.min.value = e.target.value; } })) : null,
        h('label', { class: 'field' }, 'Sort by', h('select', { onchange: (e) => { spec.sort = e.target.value; } },
          metricsOrDims.map((m) => h('option', { value: m.key, selected: spec.sort === m.key }, m.label)))),
        h('label', { class: 'field' }, 'Order', h('select', { onchange: (e) => { spec.dir = e.target.value; } },
          h('option', { value: 'desc', selected: spec.dir !== 'asc' }, 'Highest first'), h('option', { value: 'asc', selected: spec.dir === 'asc' }, 'Lowest first'))),
        h('label', { class: 'field' }, 'Rows', h('select', { onchange: (e) => { spec.limit = Number(e.target.value); } },
          [10, 25, 50, 100, 250, 500, 1000].map((n) => h('option', { value: n, selected: Number(spec.limit) === n }, n)))),
        h('button', { class: 'btn', onclick: rerender }, 'Run query'))),
    results);
  await runExplore(spec, results);
}

async function runExplore(spec, out) {
  out.replaceChildren(h('div', { class: 'skeleton', style: 'margin-top:20px' }));
  try {
    const d = await api('/explore', { spec: JSON.stringify(spec) });
    const canvas = h('canvas', { role: 'img', 'aria-label': 'Query result chart' });
    const isNum = (c) => c && d.rows.some((r) => typeof r[c.key] === 'number');
    const sortCol = d.columns.find((c) => c.key === spec.sort);
    const numCol = (spec.mode === 'summary' && isNum(sortCol) && !spec.group_by.includes(spec.sort)) ? sortCol
      : d.columns.find((c, i) => i >= (spec.mode === 'summary' ? spec.group_by.length : 0) && isNum(c));
    const dimCols = spec.mode === 'summary' ? d.columns.slice(0, spec.group_by.length) : [];
    const showChart = spec.mode === 'summary' && dimCols.length >= 1 && numCol && d.rows.length > 1;
    out.replaceChildren(
      h('section', { style: 'margin-top:22px' },
        h('div', { class: 'row', style: 'justify-content:space-between' },
          h('h2', {}, `${d.row_count} row${d.row_count === 1 ? '' : 's'}`),
          h('div', { class: 'row' },
            h('button', { class: 'btn ghost', onclick: () => downloadCsv(d) }, 'Download CSV'),
            h('button', { class: 'btn ghost', onclick: (e) => { navigator.clipboard?.writeText(location.href); e.target.textContent = 'Link copied'; } }, 'Copy link'))),
        showChart ? h('div', { class: 'chart-box short', style: 'margin:14px 0' }, canvas) : null,
        table(d.columns.map((c, i) => ({ label: c.label, left: i < dimCols.length || typeof d.rows[0]?.[c.key] === 'string', render: (r) => fmtCell(r[c.key]) })), d.rows),
        h('details', { style: 'margin-top:14px' }, h('summary', {}, 'View the SQL'),
          h('pre', { class: 'sql' }, `${d.sql}\n\n-- parameters\n${JSON.stringify(d.params, null, 1)}`))));
    if (showChart) {
      const top = d.rows.slice(0, 30);
      const timeLike = ['season', 'month', 'over_no', 'position'].includes(spec.group_by[0]) && spec.group_by.length === 1;
      chart(canvas, {
        type: timeLike ? 'line' : 'bar',
        data: { labels: top.map((r) => dimCols.map((c) => r[c.key]).join(' / ')),
          datasets: [{ label: numCol.label, data: top.map((r) => r[numCol.key]), backgroundColor: C.bar, borderColor: C.bar, borderRadius: 4, borderWidth: timeLike ? 2 : 0, pointRadius: 3, maxBarThickness: 28 }] },
        options: { scales: { y: { title: { display: true, text: numCol.label }, grid: { color: '#E4E9E1' } }, x: { grid: { display: false }, ticks: { maxRotation: 50, autoSkip: true } } } },
      });
    }
  } catch (e) { out.replaceChildren(h('p', { class: 'err', style: 'margin-top:20px' }, e.message)); }
}

function fmtCell(v) {
  if (v == null) return '–';
  if (typeof v === 'boolean') return v ? 'Yes' : 'No';
  if (typeof v === 'number' && !Number.isInteger(v)) return v.toFixed(2).replace(/\.?0+$/, '');
  return v;
}
function downloadCsv(d) {
  const esc = (v) => { const x = v == null ? '' : String(v); return /[",\n]/.test(x) ? `"${x.replace(/"/g, '""')}"` : x; };
  const lines = [d.columns.map((c) => esc(c.label)).join(','), ...d.rows.map((r) => d.columns.map((c) => esc(r[c.key])).join(','))];
  const a = h('a', { href: URL.createObjectURL(new Blob([lines.join('\n')], { type: 'text/csv' })), download: 'ipl-query.csv' });
  document.body.append(a); a.click(); a.remove();
}

/* ================================================================ METHOD */
async function pageMethod() {
  clear();
  const info = S.meta.data;
  const sec = (title, ...ps) => h('section', {}, h('h2', {}, title), ps.map((p) => h('p', {}, p)));
  app.append(
    h('h1', {}, 'How it works'),
    h('p', { class: 'lede' }, `Every number comes from Cricsheet's ball-by-ball records for IPL ${S.meta.seasons[0].season} to ${S.meta.seasons.at(-1).season}: ${S.meta.seasons.reduce((a, x) => a + x.matches, 0)} matches. Data last built ${dateFmt(info.generated_at)}.`),
    sec('Impact: runs above average',
      'An expected-runs table answers one question: from this point of an innings (balls left, wickets down), how many more runs does a side usually score? It is fitted on complete first innings and rescaled to each season, because sides score far more now than in the early seasons.',
      'Every ball then moves that expectation. A batter is credited with the runs they hit minus what an average ball was worth at that moment, and loses the value of their wicket when they are out, which is larger early in an innings. A bowler gets the reverse, plus the wicket\'s value when it is theirs. Totals are centred, so an average player of that season scores zero.',
      'Best batter and bowler: highest total impact. Best all-rounder: batting impact plus bowling impact, for players with a real workload in both. Best wicketkeeper: half keeping (dismissals per match) and half batting (impact per match), as z-scores. Cricsheet does not mark the keeper, so it is inferred from who made stumpings.'),
    sec('Roles and tiers',
      'Each player is a batter, bowler or all-rounder. A player who bowls at least 9 balls a match and also faces at least 8 is an all-rounder. Otherwise 9 or more balls bowled makes a bowler, and below that a player is whichever they do more.',
      'The rating is impact per match: batting impact for batters, bowling impact for bowlers, both for all-rounders. Ten average matches are mixed in, so a few big games cannot top the list. Within each role the top 5% are S, the next 10% A, then 20% B, 25% C, 25% D and 15% E. Players with too few matches are not ranked.'),
    sec('Win probability',
      'Two ratings are fitted on the matches in your date range. One looks only at who won (a Bradley-Terry model); the other at how big the margins were (net run rate). Both are pulled towards average, because a few T20 results are noisy, and recent games count more (half-life of one year).',
      'The two probabilities are averaged, then nudged by the direct head-to-head record in the range, which counts as much as it should and no more: the rating-based estimate is worth 12 matches against it.'),
    sec('Predicted champion',
      'For every match day of a season the model re-rates the teams using only the games played so far, with last season counting about a third as a starting point. It then plays the rest of the league and the playoff bracket (semi-finals until 2010, qualifiers and an eliminator since 2011) 5,000 times. The Season page shows its favourite on the eve of the playoffs next to the real champion, and how every team\'s chances moved. While a season is running, it shows the current favourite; the rest of the fixture list is not in the data, so the remaining games are filled in to give each side its usual number. Each match also has a pre-match prediction made the same way, so you can see how often the model was right.'),
    sec('Batting or bowling pitch',
      'For each completed match: the run rate across both innings and the wickets per 20 overs, each compared with that season\'s average. The pitch index is the run-rate score minus the wickets score, halved. At +0.5 or more it was a batting pitch, at −0.5 or less a bowling pitch, otherwise balanced. A venue leans one way when its average is beyond ±0.3.'),
    sec('Staying up to date',
      'Every four hours the site checks Cricsheet for new matches, usually published within a day or two of being played. When there are any, the data is rebuilt and these pages update on their own, including new seasons, venues and teams.'),
    sec('What it does not know',
      'Weather, dew, injuries, team changes after the auction and impact-player choices are not modelled. Rain-shortened matches are handled approximately. Probabilities describe what the results so far suggest, not certainties.'),
    sec('Built with', 'Supabase Postgres for the data, a FastAPI service in Docker on Render, and this page served by a Cloudflare Worker that also caches answers at the edge. The API is private: it answers only this Worker, and the Worker answers only these pages. ',
      h('a', { href: 'https://github.com/KANNAN-APPADURAI/ipl-insights', rel: 'noopener' }, 'Source code on GitHub')));
}
