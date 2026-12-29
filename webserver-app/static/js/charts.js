// Small charts for the stats page. Each one can be read with the mouse, by touch,
// with the arrow keys, or as a table.
const data = JSON.parse(document.getElementById('chart-data').textContent);

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}
const photos = n => `${n} photo${n === 1 ? '' : 's'}`;

// Round axis steps: 1, 2, 5, 10, 20, 50 ...
function axis(max, parts = 4) {
  const rough = Math.max(1, max / parts);
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 5, 10].map(n => n * power).find(n => n >= rough);
  const top = Math.max(1, Math.ceil(max / step)) * step;
  const ticks = [];
  for (let v = 0; v <= top; v += step) ticks.push(v);
  return { top, ticks };
}

const tip = el('div', 'chart-tip');
tip.setAttribute('role', 'status');
tip.hidden = true;
document.body.append(tip);
let active;
function showTip(mark, value, label) {
  active?.classList.remove('active');
  active = mark;
  mark.classList.add('active');
  tip.replaceChildren(el('strong', '', value), el('span', '', label));
  tip.hidden = false;
  placeTip();
}
function placeTip() {
  const box = active.getBoundingClientRect();
  const half = tip.offsetWidth / 2;
  const x = Math.min(innerWidth - half - 8, Math.max(half + 8, box.left + box.width / 2));
  const above = box.top - tip.offsetHeight - 8;
  tip.style.left = `${x - half}px`;
  tip.style.top = `${above > 8 ? above : box.bottom + 8}px`;
}
function hideTip() {
  active?.classList.remove('active');
  tip.hidden = true;
}
// Keep the tip beside its mark while reading by keyboard, otherwise dismiss it
addEventListener('scroll', () => {
  if (!tip.hidden && document.activeElement.contains(active)) placeTip(); else hideTip();
}, { passive: true, capture: true });

// marks: [{node, value, label}]; columns is the row length for up/down keys
function interactive(plot, name, marks, columns = 0) {
  let index = 0;
  const show = i => { index = i; showTip(marks[i].node, marks[i].value, marks[i].label); };
  plot.tabIndex = 0;
  plot.setAttribute('role', 'group');
  plot.setAttribute('aria-label', `${name}. Use the arrow keys to read the values.`);
  marks.forEach((mark, i) => {
    mark.node.addEventListener('pointerenter', () => show(i));
    mark.node.addEventListener('click', () => show(i));
  });
  plot.addEventListener('pointerleave', hideTip);
  plot.addEventListener('focus', () => { if (plot.matches(':focus-visible')) show(index); });
  plot.addEventListener('blur', hideTip);
  plot.addEventListener('keydown', e => {
    const step = { ArrowRight: 1, ArrowLeft: -1, ArrowDown: columns || 1, ArrowUp: -(columns || 1) }[e.key];
    if (e.key === 'Escape') hideTip();
    if (!step) return;
    e.preventDefault();
    if (!marks[index + step]) return;
    marks[index + step].node.scrollIntoView({ block: 'nearest', inline: 'nearest' });
    show(index + step);
  });
}

function table(headers, rows) {
  const details = el('details', 'chart-table');
  const scroll = el('div', 'table-responsive');
  const node = el('table', 'table table-sm mb-0');
  const head = el('tr');
  headers.forEach(h => { const th = el('th', '', h); th.scope = 'col'; head.append(th); });
  node.append(el('thead'), el('tbody'));
  node.tHead.append(head);
  for (const [first, ...rest] of rows) {
    const row = el('tr');
    const th = el('th', '', first);
    th.scope = 'row';
    row.append(th, ...rest.map(v => el('td', '', v)));
    node.tBodies[0].append(row);
  }
  scroll.append(node);
  details.append(el('summary', '', 'Show as table'), scroll);
  return details;
}

function columns(root, name, rows, short = label => label) {
  const { top, ticks } = axis(Math.max(...rows.map(r => r[1])));
  const plot = el('div', 'columns');
  for (const t of ticks) {
    const line = el('div', 'grid-line');
    line.style.bottom = `${100 * t / top}%`;
    line.append(el('span', '', t.toLocaleString()));
    plot.append(line);
  }
  const labels = el('div', 'column-labels');
  // As many labels as fit side by side
  const em = 0.8 * parseFloat(getComputedStyle(document.documentElement).fontSize);
  const labelWidth = em * (0.6 * Math.max(...rows.map(r => short(r[0]).length)) + 0.5);
  const every = Math.max(1, Math.ceil(rows.length * labelWidth / (root.clientWidth - 6 * em)));
  const marks = rows.map(([label, value], i) => {
    const slot = el('div', 'column');
    const bar = el('span');
    bar.style.height = `${100 * value / top}%`;
    slot.append(bar);
    plot.append(slot);
    labels.append(el('span', '', i % every ? '' : short(label)));
    return { node: slot, value: photos(value), label };
  });
  interactive(plot, name, marks);
  labels.setAttribute('aria-hidden', 'true');
  root.append(plot, labels, table(['', 'Photos'], rows));
}

function bars(root, name, rows) {
  const max = Math.max(1, ...rows.map(r => r[1]));
  const plot = el('div', 'bars');
  const marks = rows.map(([label, value]) => {
    const row = el('div', 'bar');
    const track = el('span', 'bar-track');
    const fill = el('span', 'bar-fill');
    fill.style.width = `${100 * value / max}%`;
    track.append(fill, el('span', 'bar-value', value.toLocaleString()));
    row.append(el('span', 'bar-label', label), track);
    plot.append(row);
    return { node: row, value: photos(value), label };
  });
  if (!rows.length) { root.append(el('p', '', 'No species identified in this period.')); return; }
  interactive(plot, name, marks);
  root.append(plot, table(['Species', 'Photos'], rows));
}

function heatmap(root, name, rows) {
  if (!rows.length) { root.append(el('p', '', 'No species identified in this period.')); return; }
  const max = Math.max(1, ...rows.flatMap(r => r[1]));
  const plot = el('div', 'heatmap');
  const marks = [];
  for (const [species, hours] of rows) {
    plot.append(el('span', 'heat-label', species));
    hours.forEach((n, h) => {
      const cell = el('span', 'heat-cell');
      if (n) cell.style.setProperty('--level', `${20 + 80 * n / max}%`);
      plot.append(cell);
      const hour = String(h).padStart(2, '0');
      marks.push({ node: cell, value: photos(n), label: `${species}, ${hour}:00` });
    });
  }
  plot.append(el('span'));
  for (let h = 0; h < 24; h++) plot.append(el('span', 'heat-hour', h % 3 ? '' : String(h).padStart(2, '0')));
  interactive(plot, name, marks, 24);
  const legend = el('p', 'heat-legend');
  legend.append('0', ...[0, 20, 47, 73, 100].map(level => {
    const cell = el('span', 'heat-cell');
    if (level) cell.style.setProperty('--level', `${level}%`);
    return cell;
  }), photos(max));
  const scroll = el('div', 'heat-scroll');
  scroll.append(plot);
  root.append(scroll, legend,
    table(['Species', ...Array.from({ length: 24 }, (_, h) => String(h).padStart(2, '0'))],
      rows.map(([species, hours]) => [species, ...hours])));
}

function battery(root, name, rows) {
  if (!rows.length) {
    root.append(el('p', '', 'The camera has not reported its battery in this period.'));
    return;
  }
  const span = rows.at(-1)[0] - rows[0][0];
  const format = new Intl.DateTimeFormat('en', span > 90 * 86400
    ? { month: 'short', year: 'numeric' }
    : span > 2 * 86400 ? { month: 'short', day: 'numeric' } : { hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
  const full = new Intl.DateTimeFormat('en', { dateStyle: 'medium', timeStyle: 'short', hourCycle: 'h23' });
  const volts = rows.map(r => r[1]);
  const low = Math.min(3.2, Math.floor(Math.min(...volts) * 5) / 5);
  const high = Math.max(4.2, Math.ceil(Math.max(...volts) * 5) / 5);
  const x = t => span ? 100 * (t - rows[0][0]) / span : 50;
  const y = v => 100 * (high - v) / (high - low);

  const plot = el('div', 'line-chart');
  for (let i = 0; i <= 4; i++) {
    const v = low + (high - low) * i / 4;
    const line = el('div', 'grid-line');
    line.style.bottom = `${25 * i}%`;
    line.append(el('span', '', `${v.toFixed(2)}`));
    plot.append(line);
  }
  // Break the line where readings are missing, instead of inventing values
  const gaps = rows.slice(1).map((r, i) => r[0] - rows[i][0]).sort((a, b) => a - b);
  const usual = gaps[Math.floor(gaps.length / 2)] || 0;
  const svgNS = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(svgNS, 'svg');
  svg.setAttribute('viewBox', '0 0 100 100');
  svg.setAttribute('preserveAspectRatio', 'none');
  svg.setAttribute('aria-hidden', 'true');
  const path = document.createElementNS(svgNS, 'path');
  path.setAttribute('d', rows.map(([t, v], i) =>
    `${i && t - rows[i - 1][0] <= usual * 4 ? 'L' : 'M'}${x(t).toFixed(2)} ${y(v).toFixed(2)}`).join(''));
  svg.append(path);
  plot.append(svg);
  const marks = rows.map(([t, v], i) => {
    const point = el('span', 'point');
    if (i === rows.length - 1) point.classList.add('last');
    point.style.left = `${x(t)}%`;
    point.style.top = `${y(v)}%`;
    plot.append(point);
    return { node: point, value: `${v.toFixed(2)} V`, label: full.format(t * 1000) };
  });
  interactive(plot, name, marks);
  // Point at any height: the nearest reading in time answers
  plot.addEventListener('pointermove', e => {
    const box = plot.getBoundingClientRect();
    const at = 100 * (e.clientX - box.left) / box.width;
    let best = 0;
    rows.forEach(([t], i) => { if (Math.abs(x(t) - at) < Math.abs(x(rows[best][0]) - at)) best = i; });
    showTip(marks[best].node, marks[best].value, marks[best].label);
  });
  const labels = el('div', 'line-labels');
  labels.setAttribute('aria-hidden', 'true');
  labels.append(el('span', '', format.format(rows[0][0] * 1000)));
  if (span) labels.append(el('span', '', format.format(rows.at(-1)[0] * 1000)));
  root.append(plot, labels, table(['Time', 'Volts'], rows.map(([t, v]) => [full.format(t * 1000), v.toFixed(2)])));
}

const draw = {
  hours: (root, name) => columns(root, name, data.hours, label => label.slice(0, 2)),
  weekdays: (root, name) => columns(root, name, data.weekdays, label => label.slice(0, 3)),
  timeline: (root, name) => columns(root, name, data.timeline, label => label.replace('Week of ', '')),
  species: (root, name) => bars(root, name, data.species),
  heatmap: (root, name) => heatmap(root, name, data.heatmap),
  battery: (root, name) => battery(root, name, data.battery),
};
for (const root of document.querySelectorAll('[data-chart]')) {
  draw[root.dataset.chart](root, root.parentElement.querySelector('.card-header').textContent);
}
