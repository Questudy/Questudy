import { clearBattle, createExplorationLayout, type StageNode } from './data/exploration.ts';
import { monsterDefinition, monstersForNode } from './data/monsters.ts';
import { art, mapImage, monster, monsterSprite } from './exploration-art.ts';
import { explorationResultMarkup, type QuestionRecord } from './exploration-result.ts';
import { battleService, type BattleMonster, type BattleSnapshot } from './services/battle-service.ts';

const nodes = createExplorationLayout();
const initialNodeStates = nodes.map(node => node.state);
const saveKey = 'questudy:database-3:preview:v2';
type ItemKind = 'potion' | 'pass';
type SavedProgress = {
  cleared: string[]; playerHp: number; inventory?: Record<ItemKind, number>; passArmed?: boolean;
  questionRecords?: [string, QuestionRecord][]; elapsedMs?: number; passedNodes?: number;
};
const questionRecords = new Map<string, QuestionRecord>();
let elapsedMs = 0;
let clockStarted: number | null = performance.now();
let passedNodes = 0;
const inventory = { potion: 2, pass: 1 };
let passArmed = false;
const itemLabels = { potion: '회복 물약', pass: 'PASS' };
const itemDescriptions = { potion: 'HP를 최대 3 회복해요', pass: '다음 도전 가능 노드를 건너뛰어요' };
let playerHp = 8;
try {
  const saved = JSON.parse(localStorage.getItem(saveKey) ?? 'null') as SavedProgress | null;
  if (saved) {
    const cleared = new Set(saved.cleared);
    nodes.forEach(node => {
      if (cleared.has(node.id)) node.state = 'clear';
      else if (node.state === 'locked' && nodes.some(parent => parent.children.includes(node.id) && cleared.has(parent.id))) node.state = 'ready';
    });
    playerHp = Math.max(1, Math.min(10, saved.playerHp));
    for (const kind of ['potion', 'pass'] as const) {
      const count = saved.inventory?.[kind];
      if (typeof count === 'number' && Number.isSafeInteger(count) && count >= 0) inventory[kind] = count;
    }
    passArmed = saved.passArmed === true && inventory.pass > 0;
    elapsedMs = Number.isFinite(saved.elapsedMs) ? Math.max(0, saved.elapsedMs!) : 0;
    passedNodes = Number.isSafeInteger(saved.passedNodes) ? Math.max(0, saved.passedNodes!) : 0;
    for (const [key, record] of saved.questionRecords ?? []) {
      if (typeof key === 'string' && typeof record?.question === 'string' && typeof record.answer === 'string'
        && typeof record.explanation === 'string' && Number.isSafeInteger(record.wrongAttempts) && typeof record.solved === 'boolean') {
        questionRecords.set(key, record);
      }
    }
    if (nodes.every(node => node.state === 'clear')) clockStarted = null;
  }
} catch { /* A corrupt local preview must not block the map. */ }
const byId = new Map(nodes.map(node => [node.id, node]));
const edges = nodes.flatMap(node => node.children.map(id => [node, byId.get(id)!] as const));
const colors = { green: '#5caa82', blue: '#609bcd', purple: '#9e82c9' };
const states = { clear: '클리어', ready: '도전 가능', locked: '잠김' };
const bounds = {
  x: Math.min(...nodes.map(node => node.x)) - 340,
  y: Math.min(...nodes.map(node => node.y)) - 220,
  right: Math.max(...nodes.map(node => node.x)) + 420,
  bottom: Math.max(...nodes.map(node => node.y)) + 260,
};
const worldWidth = bounds.right - bounds.x;
const worldHeight = bounds.bottom - bounds.y;
const worldView = [bounds.x, bounds.y, worldWidth, worldHeight].join(' ');
let selectedId = 'n12';
const total = nodes.filter(node => node.id !== 'n1').length;
let activeBattle: BattleSnapshot | null = null;
let selectedAnswer: number | null = null;
let battleBusy = false;

function saveProgress() {
  if (clockStarted !== null) {
    const now = performance.now();
    elapsedMs += now - clockStarted;
    clockStarted = allNodesCleared() ? null : now;
  }
  const state: SavedProgress = {
    cleared: nodes.filter(node => node.state === 'clear').map(node => node.id),
    playerHp, inventory, passArmed, questionRecords: [...questionRecords], elapsedMs, passedNodes,
  };
  try { localStorage.setItem(saveKey, JSON.stringify(state)); }
  catch { showToast('이 브라우저에 진행 기록을 저장하지 못했어요.'); }
}

function allNodesCleared() {
  return nodes.every(node => node.id === 'n1' || node.state === 'clear');
}

function showExplorationResult(preview = false) {
  const dialog = element<HTMLDialogElement>('exploration-result');
  if (dialog.open) return;
  const duration = elapsedMs + (clockStarted === null ? 0 : performance.now() - clockStarted);
  dialog.innerHTML = explorationResultMarkup([...questionRecords.values()], duration, passedNodes, preview);
  dialog.querySelectorAll<HTMLButtonElement>('[data-close-result]').forEach(button => {
    button.onclick = () => dialog.close();
  });
  const restart = dialog.querySelector<HTMLButtonElement>('#restart-exploration');
  if (restart) restart.onclick = () => {
    dialog.close();
    nodes.forEach((node, index) => { node.state = initialNodeStates[index]; });
    Object.assign(inventory, { potion: 2, pass: 1 });
    playerHp = 8;
    passArmed = false;
    passedNodes = 0;
    questionRecords.clear();
    elapsedMs = 0;
    clockStarted = performance.now();
    selectedId = 'n12';
    Object.assign(camera, { x: 0, y: -8, zoom: 1 });
    saveProgress();
    render();
  };
  dialog.showModal();
}

function element<T extends Element = HTMLElement>(id: string) {
  return document.getElementById(id) as unknown as T;
}

const viewport = element('map-scroll');
const map = element<SVGSVGElement>('map');
const minimap = element<SVGSVGElement>('minimap');
const nodeLayer = element<SVGGElement>('map-nodes');
const lockedNodeLayer = element<SVGGElement>('locked-nodes');
const camera = { x: 0, y: -8, zoom: 1 };
const clamp = (value: number, low: number, high: number) => Math.max(low, Math.min(high, value));

function view() {
  const width = Math.max(1, viewport.clientWidth);
  const height = Math.max(1, viewport.clientHeight);
  const scale = Math.min(width / (width < 620 ? 515 : 870), height / 550) * camera.zoom;
  return { width: width / scale, height: height / scale, scale };
}

function updateCamera() {
  const { width, height } = view();
  camera.x = clamp(camera.x, bounds.x + width * .22, bounds.right - width * .22);
  camera.y = clamp(camera.y, bounds.y + height * .22, bounds.bottom - height * .22);
  const x = camera.x - width / 2;
  const y = camera.y - height / 2;
  map.setAttribute('viewBox', [x, y, width, height].join(' '));
  minimap.querySelector('rect')?.setAttribute('x', String(x));
  minimap.querySelector('rect')?.setAttribute('y', String(y));
  minimap.querySelector('rect')?.setAttribute('width', String(width));
  minimap.querySelector('rect')?.setAttribute('height', String(height));
}

function zoom(factor: number, anchorX = 0, anchorY = 0) {
  const before = view().scale;
  camera.zoom = clamp(camera.zoom * factor, .7, 2.6);
  const after = view().scale;
  camera.x += anchorX * (1 / before - 1 / after);
  camera.y += anchorY * (1 / before - 1 / after);
  updateCamera();
}

function path(from: StageNode, to: StageNode) {
  const dx = to.x - from.x;
  const dy = to.y - from.y;
  return `M${from.x} ${from.y} Q${from.x + dx * .51 - dy * .11} ${from.y + dy * .51 + dx * .11} ${to.x} ${to.y}`;
}

function routeMarkup() {
  return edges.filter(([from, to]) => from.state !== 'locked' && to.state !== 'locked')
    .map(([from, to]) => `<path class="route" d="${path(from, to)}" stroke="${colors[to.color]}"/>`).join('');
}

function partialPath(from: StageNode, to: StageNode, amount = .48) {
  const dx = to.x - from.x;
  const dy = to.y - from.y;
  const controlX = from.x + dx * .51 - dy * .11;
  const controlY = from.y + dy * .51 + dx * .11;
  const midControlX = from.x + (controlX - from.x) * amount;
  const midControlY = from.y + (controlY - from.y) * amount;
  const endX = (1 - amount) ** 2 * from.x + 2 * (1 - amount) * amount * controlX + amount ** 2 * to.x;
  const endY = (1 - amount) ** 2 * from.y + 2 * (1 - amount) * amount * controlY + amount ** 2 * to.y;
  return `M${from.x} ${from.y} Q${midControlX} ${midControlY} ${endX} ${endY}`;
}

function frontierRouteMarkup() {
  return edges.filter(([from, to]) => from.state !== 'locked' && to.state === 'locked')
    .map(([from, to]) => `<path class="route frontier-route" d="${partialPath(from, to)}" stroke="${colors[to.color]}"/>`).join('');
}

function minimapMarkup() {
  const visibleIds = new Set(nodes.filter(node => node.state !== 'locked').map(node => node.id));
  const routes = edges
    .filter(([from, to]) => visibleIds.has(from.id) && visibleIds.has(to.id))
    .map(([from, to]) => `<path class="route" d="${path(from, to)}" stroke="${colors[to.color]}"/>`).join('');
  const markers = nodes.filter(node => visibleIds.has(node.id)).map(node =>
    `<circle cx="${node.x}" cy="${node.y}" r="${node.id === selectedId ? 24 : 14}" fill="${node.id === selectedId ? '#c95748' : node.state === 'clear' ? '#2f6864' : '#e1b64c'}"/>`
  ).join('');
  return routes + markers + '<rect class="mini-view"/>';
}

function renderTerrain() {
  const suppliedTerrain = mapImage('terrain.webp', bounds.x, bounds.y, worldWidth, worldHeight);
  const isClearOfNodes = (x: number, y: number, radius: number) => nodes.every(node => Math.hypot(node.x - x, node.y - y) > radius);
  const trees = (x: number, y: number, scale = 1, warm = false) => `<g class="paper-forest" transform="translate(${x} ${y}) scale(${scale})" aria-hidden="true">
    <g transform="translate(-27 2) rotate(-3)"><path d="M0-44-22-8h13l-17 26h20v15h12V18h20L9-8h13z" fill="${warm ? '#6f9b64' : '#4e8a60'}"/><path d="M0-44v62" stroke="#315c45" stroke-width="2" opacity=".42"/></g>
    <g transform="translate(18 8) rotate(3)"><path d="M0-39-19-6h11l-15 24h17v14H6V18h18L8-6h11z" fill="#39795a"/><path d="M0-39v57" stroke="#244d3a" stroke-width="2" opacity=".38"/></g>
    <g transform="translate(42 19)"><path d="M0-31c-18 0-23 14-16 23-10 9-3 24 12 22 8 10 27 4 25-10 11-9 2-27-10-25C9-28 5-31 0-31z" fill="${warm ? '#75a263' : '#5a9869'}"/><path d="M2 6v27" stroke="#6b5a3a" stroke-width="5"/></g>
    <path d="M-44 34q37 9 93 1" fill="none" stroke="#6b8858" stroke-width="4" opacity=".28"/>
  </g>`;
  const mountain = (x: number, y: number, scale = 1) => `<g class="paper-mountain" transform="translate(${x} ${y}) scale(${scale})" aria-hidden="true">
    <path d="M-72 36-27-34 3 10 31-53 79 36z" fill="#9aab92" stroke="#71836e" stroke-width="2"/>
    <path d="M-27-34-45-5-31-11-20 1-9-7 3 10z" fill="#f4f0dc"/>
    <path d="M31-53 10-13 26-22 37-10 48-19 79 36z" fill="#e9ead8"/>
    <path d="M-72 36q44-10 151 0" fill="none" stroke="#687b63" stroke-width="5" opacity=".3"/>
  </g>`;
  const cottage = (x: number, y: number, scale = 1) => `<g class="paper-cottage" transform="translate(${x} ${y}) scale(${scale})" aria-hidden="true">
    <path d="M-32-5 0-32 34-5v38h-66z" fill="#f2ddb0" stroke="#987856" stroke-width="2"/>
    <path d="M-41-4 0-41 43-4 32 2 0-27-31 2z" fill="#b45f49" stroke="#82473c" stroke-width="2"/>
    <rect x="-9" y="10" width="18" height="23" rx="2" fill="#7d5b43"/><rect x="16" y="7" width="10" height="11" fill="#b9d5ce" stroke="#6f8b83"/>
    <path d="M-48 34q49 8 96 0" fill="none" stroke="#789168" stroke-width="5" opacity=".34"/>
  </g>`;
  const groundDetail = (x: number, y: number, variant: number) => {
    const art = [
      '<g><path d="M-21 11Q-24-5-10-7-3-23 9-9 25-10 22 8 9 18-21 11z" fill="#789e68"/><path d="M-12 8Q-9-7-2-12M1 11Q4-7 11-11" stroke="#507750" stroke-width="2" fill="none"/></g>',
      '<g><path d="M-22 10-13-9 5-13 18 2 14 12-5 15z" fill="#a9a58e" stroke="#807d6c"/><path d="m-13-8 8 8 10-12M-5 14 3 1 17 2" stroke="#d7d2b8" fill="none" opacity=".7"/></g>',
      '<g><path d="M0 13V-8M-14 11-8-5M14 12 9-3" stroke="#678c5c" stroke-width="2"/><circle cx="0" cy="-11" r="5" fill="#e3a895"/><circle cx="-9" cy="-8" r="4" fill="#e8ce6c"/><circle cx="10" cy="-6" r="4" fill="#bfa8d6"/></g>',
      '<g><path d="M-2 17V-16" stroke="#795f3e" stroke-width="4"/><path d="M-22-16H21L14-5h-36z" fill="#e8d49f" stroke="#94754c"/><path d="M-12-11h20" stroke="#a57452" stroke-width="2"/></g>',
      '<g><path d="M-24 9q21-11 48 0" stroke="#718960" stroke-width="3" fill="none"/><path d="M-17 7-8-9 0 7 8-13 18 7" fill="#93aa75" stroke="#637b59"/></g>',
    ][variant % 5];
    return `<g class="ground-detail" transform="translate(${x} ${y}) rotate(${variant % 2 ? 4 : -3})" aria-hidden="true">${art}</g>`;
  };
  const mapMonster = (x: number, y: number, row: number) => `<g class="map-monster-decoration" transform="translate(${x} ${y})" aria-hidden="true">
    <ellipse cx="0" cy="11" rx="14" ry="3.5" fill="#43534335"/>
    ${monsterSprite(row, 0, 'map-monster-sprite', { x: -25.5, y: -24.75, scale: .3 })}
  </g>`;
  const forestCandidates: Array<[number, number, number, boolean]> = [
    [-590, -270, .84, false], [-565, 36, .7, true], [-505, 315, .76, false], [-310, 395, .72, true],
    [6, 420, .7, false], [350, 385, .76, true], [535, 245, .76, false], [575, -35, .7, true], [500, -310, .82, false], [175, -405, .7, true],
  ];
  const forests = forestCandidates.filter(([x, y, scale]) => isClearOfNodes(x, y, 74 * scale)).map(([x, y, scale, warm]) => trees(x, y, scale, warm)).join('');
  const mountains = [[-620, -70, .78], [-400, -390, .82], [390, -400, .7], [610, 105, .78], [470, 390, .66]]
    .filter(([x, y, scale]) => isClearOfNodes(x, y, 96 * scale)).map(([x, y, scale]) => mountain(x, y, scale)).join('');
  const cottages = [[-525, 180, .66], [-145, 405, .62], [505, -185, .64], [590, 330, .6]]
    .filter(([x, y, scale]) => isClearOfNodes(x, y, 76 * scale)).map(([x, y, scale]) => cottage(x, y, scale)).join('');
  const detailCandidates: Array<[number, number]> = [
    [-470,-210],[-360,-245],[-260,-315],[-155,-335],[-55,-365],[70,-345],[285,-325],[390,-300],
    [-505,-115],[-415,-65],[-250,-30],[-145,-105],[-55,-50],[75,-35],[225,5],[345,25],[455,-70],
    [-475,70],[-360,135],[-255,80],[-145,55],[-55,125],[120,145],[235,90],[350,125],[475,75],
    [-455,245],[-345,290],[-235,225],[-145,175],[-115,330],[10,345],[185,245],[250,355],[390,275],
  ];
  const groundDetails = detailCandidates.filter(([x, y]) => isClearOfNodes(x, y, 47)).map(([x, y], index) => groundDetail(x, y, index)).join('');
  const mapMonsters = [[-236, 63, 0], [-250, -320, 4], [292, 296, 6], [430, -260, 5], [410, 105, 2]]
    .filter(([x, y]) => isClearOfNodes(x, y, 66)).map(([x, y, row]) => mapMonster(x, y, row)).join('');
  element('terrain').innerHTML = `<defs>
    <filter id="watercolor-map" x="-15%" y="-15%" width="130%" height="130%"><feTurbulence type="fractalNoise" baseFrequency=".008 .014" numOctaves="3" seed="18" result="noise"/><feDisplacementMap in="SourceGraphic" in2="noise" scale="13"/><feGaussianBlur stdDeviation=".35"/></filter>
    <filter id="paper-grain"><feTurbulence type="fractalNoise" baseFrequency=".72" numOctaves="4" seed="8" result="grain"/><feColorMatrix in="grain" values=".7 0 0 0 .2 0 .7 0 0 .2 0 0 .7 0 .2 0 0 0 .16 0"/></filter>
    <pattern id="paper-fibres" width="94" height="94" patternUnits="userSpaceOnUse"><path d="M8 17q18-9 35 2M55 66q12 7 30-2M16 78q17 6 28-4" fill="none" stroke="#768a6640" stroke-width=".7"/><circle cx="71" cy="21" r="1" fill="#8c987140"/></pattern>
    <linearGradient id="map-wash" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#f4efdc"/><stop offset=".38" stop-color="#e9efdc"/><stop offset=".7" stop-color="#f1ead7"/><stop offset="1" stop-color="#dfe9d6"/></linearGradient>
  </defs>${suppliedTerrain || `<rect x="${bounds.x}" y="${bounds.y}" width="${worldWidth}" height="${worldHeight}" fill="url(#map-wash)"/>
    <g filter="url(#watercolor-map)" opacity=".72">
      <path d="M${bounds.x - 30} ${bounds.y + 80}C-410-330-245-185-92-260S195-335 430-210L${bounds.right + 30} ${bounds.y - 30}V82C294 29 190 105 44 69S-233 58-391 132S-590 80 ${bounds.x - 30} 45z" fill="#dbe9cf"/>
      <path d="M${bounds.x - 30} 44C-437-12-323 195-144 157S103 72 250 152S394 258 ${bounds.right + 30} 201V${bounds.bottom + 20}H${bounds.x - 30}z" fill="#eee8d3"/>
      <path d="M-520 193C-367 112-282 252-134 218S78 156 211 221 378 293 487 258" fill="none" stroke="#cadcbf" stroke-width="86" opacity=".35"/>
      <path d="M-480-181C-318-98-191-167-43-115S208-71 381-156" fill="none" stroke="#f4f0d6" stroke-width="59" opacity=".38"/>
    </g><rect x="${bounds.x}" y="${bounds.y}" width="${worldWidth}" height="${worldHeight}" fill="url(#paper-fibres)"/><rect x="${bounds.x}" y="${bounds.y}" width="${worldWidth}" height="${worldHeight}" filter="url(#paper-grain)" opacity=".18"/>`}
    <g class="paper-river" aria-hidden="true" filter="url(#watercolor-map)">
      <path d="M600 ${bounds.y - 20}C520-315 645-185 574-52S654 197 565 330 601 462 530 ${bounds.bottom + 35}" fill="none" stroke="#b7dce1" stroke-width="62" opacity=".78"/>
      <path d="M600 ${bounds.y - 20}C520-315 645-185 574-52S654 197 565 330 601 462 530 ${bounds.bottom + 35}" fill="none" stroke="#edf5e9" stroke-width="5" stroke-dasharray="18 27" opacity=".7"/>
    </g>
    ${mountains}${forests}${cottages}${groundDetails}${mapMonsters}
    <g class="map-grass" opacity=".58" fill="none" stroke="#79996e" stroke-width="2" stroke-linecap="round">
      <path d="M-90-174q-2-14-8-21m8 21q4-15 11-22m-11 22q-14-10-18-8M118 42q0-12-7-18m7 18q5-13 12-17M-318 62q-2-12-10-17m10 17q5-15 11-19M214-91q-1-13-8-19m8 19q7-14 13-17"/>
    </g>`;
}

function paperCloud(x: number, y: number, width: number, tone: 'ivory' | 'blue' | 'lilac', opacity = 1) {
  const imageName = tone === 'blue' ? 'cloud-blue.png' : tone === 'lilac' ? 'cloud-lilac.png' : 'cloud-ivory.png';
  const asset = mapImage(imageName, x, y, width, width * .56);
  if (asset) return asset;
  const palette = tone === 'blue' ? ['#d9eaf0', '#c9e0e9', '#edf3ec'] : tone === 'lilac' ? ['#e7e2ef', '#d9d7e8', '#f1eee8'] : ['#f3f0e3', '#e9e6da', '#faf7ea'];
  const height = width * .56;
  return `<g class="paper-cloud tone-${tone}" transform="translate(${x} ${y})" opacity="${opacity}">
    <path d="M0 ${height * .62}Q${width * .05} ${height * .34} ${width * .22} ${height * .38}Q${width * .3} ${height * .08} ${width * .48} ${height * .27}Q${width * .66} ${height * .02} ${width * .75} ${height * .36}Q${width * .94} ${height * .29} ${width} ${height * .62}L${width * .94} ${height * .88}Q${width * .77} ${height} ${width * .63} ${height * .87}Q${width * .42} ${height * 1.04} ${width * .29} ${height * .86}Q${width * .1} ${height * .97} 0 ${height * .72}z" fill="${palette[1]}" filter="drop-shadow(2px 5px 3px #58606b2b)"/>
    <path d="M${width * .05} ${height * .53}Q${width * .15} ${height * .3} ${width * .28} ${height * .42}Q${width * .4} ${height * .13} ${width * .57} ${height * .38}Q${width * .76} ${height * .2} ${width * .9} ${height * .52}L${width * .96} ${height * .7}Q${width * .75} ${height * .87} ${width * .58} ${height * .72}Q${width * .35} ${height * .9} ${width * .2} ${height * .7}Q${width * .1} ${height * .78} ${width * .05} ${height * .53}z" fill="${palette[0]}"/>
    <path d="M${width * .12} ${height * .57}Q${width * .26} ${height * .42} ${width * .39} ${height * .57}Q${width * .55} ${height * .35} ${width * .72} ${height * .55}Q${width * .86} ${height * .48} ${width * .92} ${height * .67}Q${width * .77} ${height * .82} ${width * .58} ${height * .71}Q${width * .39} ${height * .86} ${width * .24} ${height * .7}Q${width * .15} ${height * .75} ${width * .12} ${height * .57}z" fill="${palette[2]}"/>
  </g>`;
}

function renderFog() {
  const fog = element<SVGGElement>('fog');
  const signature = nodes.map(node => `${node.id}:${node.state}`).join('|');
  if (fog.dataset.signature === signature) return;
  fog.dataset.signature = signature;
  const visible = nodes.filter(node => node.state !== 'locked');
  const cleared = visible.filter(node => node.state === 'clear');
  const available = visible.filter(node => node.state !== 'clear');
  const clearedTerminals = cleared.filter(node => node.children.length === 0);
  const locked = nodes.filter(node => node.state === 'locked');
  const visibleIds = new Set(visible.map(node => node.id));
  const corridors = edges.filter(([from, to]) => visibleIds.has(from.id) && visibleIds.has(to.id));
  const banks: Array<[number, number, number, 'ivory' | 'blue' | 'lilac']> = [];
  for (let y = bounds.y - 80, row = 0; y < bounds.bottom + 80; y += 76, row++) {
    for (let x = bounds.x - 100, column = 0; x < bounds.right + 80; x += 142, column++) {
      const tones = ['ivory', 'blue', 'lilac'] as const;
      banks.push([x + (row % 2) * 54, y + ((column * 17 + row * 11) % 23), 205 + ((row + column) % 3) * 28, tones[(row + column) % 3]]);
    }
  }
  fog.innerHTML = `<defs>
    <filter id="fog-hole-soft" x="-25%" y="-25%" width="150%" height="150%"><feGaussianBlur stdDeviation="12"/></filter>
    <filter id="fog-drift" x="-10%" y="-10%" width="120%" height="120%"><feTurbulence type="fractalNoise" baseFrequency=".011 .025" numOctaves="2" seed="31" result="n"/><feDisplacementMap in="SourceGraphic" in2="n" scale="16"/></filter>
    <mask id="fog-visibility-mask" maskUnits="userSpaceOnUse" x="${bounds.x - 120}" y="${bounds.y - 120}" width="${worldWidth + 240}" height="${worldHeight + 240}">
      <rect x="${bounds.x - 120}" y="${bounds.y - 120}" width="${worldWidth + 240}" height="${worldHeight + 240}" fill="white"/>
      <g fill="none" stroke="black" stroke-linecap="round" filter="url(#fog-hole-soft)">
        ${corridors.map(([from, to]) => `<path d="${path(from, to)}" stroke-width="52"/>`).join('')}
        ${clearedTerminals.map(node => {
          const length = Math.max(1, Math.hypot(node.x, node.y));
          const endX = node.x + node.x / length * 430;
          const endY = node.y + node.y / length * 430;
          return `<path d="M${node.x} ${node.y}L${endX} ${endY}" stroke-width="235"/>`;
        }).join('')}
      </g>
      <g fill="black" filter="url(#fog-hole-soft)">
        ${cleared.map(node => `<ellipse cx="${node.x}" cy="${node.y}" rx="108" ry="88"/>`).join('')}
        ${available.map(node => `<ellipse cx="${node.x}" cy="${node.y}" rx="62" ry="51"/>`).join('')}
      </g>
      <g fill="black">
        ${cleared.map(node => `<ellipse cx="${node.x}" cy="${node.y}" rx="77" ry="60"/>`).join('')}
        ${available.map(node => `<ellipse cx="${node.x}" cy="${node.y}" rx="49" ry="37"/>`).join('')}
      </g>
    </mask>
  </defs>
  <g class="fog-blanket" mask="url(#fog-visibility-mask)">
    <rect x="${bounds.x - 120}" y="${bounds.y - 120}" width="${worldWidth + 240}" height="${worldHeight + 240}" fill="#eef0ea" opacity="1"/>
    <g filter="url(#fog-drift)">${banks.map(([x, y, width, tone], index) => paperCloud(x, y, width, tone, .78 + index % 3 * .07)).join('')}</g>
    <rect x="${bounds.x - 120}" y="${bounds.y - 120}" width="${worldWidth + 240}" height="${worldHeight + 240}" fill="url(#paper-fibres)" opacity=".45"/>
  </g>
  <g class="locked-fog-caps">${locked.map((node, index) => paperCloud(node.x - 105, node.y - 61, 210, (['ivory', 'blue', 'lilac'] as const)[index % 3], 1)).join('')}</g>`;
}

function renderNodes() {
  const rendered = nodes.map(node => {
    const selected = node.id === selectedId;
    const start = node.id === 'n1';
    const locked = node.state === 'locked';
    const asset = art('node-' + node.state + '.png');
    const selection = selected && (mapImage('pencil-ring.png', -42, -30, 84, 60) || `
      <g class="pencil-ring" transform="scale(1.38)" filter="url(#pencil-tooth)" aria-hidden="true">
        <path stroke-width="2.4" d="M16 12C3 17-22 17-26 7C-34-3-17-13 0-13C15-14 28-8 28 0C28 6 23 9 18 11"/>
        <path stroke-width="1.3" opacity=".64" d="M-21-9C-7-15 11-15 22-10C35-3 31 7 17 13C7 17-13 17-21 13"/>
        <path stroke-width=".8" opacity=".72" d="M-29 1Q-31 6-26 9M-12 17Q-2 18 8 16"/>
      </g>`);
    const label = start ? '' : `<text class="node-caption${selected ? ' caption-visible' : ''}" text-anchor="middle" y="32">${node.title}</text>`;
    const tagWidth = node.file ? node.file.length * 11 + 25 : 0;
    const chapter = node.file && !start ? `<g class="chapter-tag" transform="translate(${-tagWidth / 2} -40) rotate(${node.color === 'purple' ? 2 : -2})" style="--route-color:${colors[node.color]}">
      <rect width="${tagWidth}" height="19"/><circle cx="8" cy="9.5" r="3"/>
      <text x="16" y="13.2">${node.file}</text>
    </g>` : '';
    const markup = `<g class="stage-node state-${node.state}${start ? ' start-node' : ''}" ${locked ? `data-locked-node="${node.id}" aria-hidden="true"` : `data-node="${node.id}" role="button" tabindex="0" aria-pressed="${selected}" aria-label="${node.title} · ${states[node.state]}"`}
      transform="translate(${node.x} ${node.y})">
      <title>${node.title} · ${node.pageStart}–${node.pageEnd}쪽</title><rect class="node-hit" x="-35" y="-28" width="70" height="62" rx="10"/>
      <g class="node-platform" transform="scale(${start ? 1.52 : 1.28})">
        ${asset ? mapImage('node-' + node.state + '.png', -24, -18, 48, 36) : '<ellipse class="node-ground-shadow" cx="2" cy="11" rx="21" ry="5"/><path class="node-bottom-rim" d="M-20 2v3c2 6 10 9 20 9s18-3 20-9V2c-4 6-11 8-20 8s-16-2-20-8z"/><path class="node-side" d="M-20-5V4c2 6 10 9 20 9s18-3 20-9v-9C16 2 10 6 0 6S-17 2-20-5z"/><path class="node-surface" d="M-20-6C-17-15 15-15 20-6 23 3 14 8 0 8S-23 3-20-6z"/><path class="node-inner-ring" d="M-15-5C-12-11 11-11 15-5 17 1 10 4 0 4S-17 1-15-5z"/>'}
        ${node.state === 'locked' ? '<path class="node-lock" d="M-2-1v-2a2 2 0 0 1 4 0v2 M-3-1h6v5h-6z"/>' : ''}
      </g>
      ${start ? '<g class="start-beacon" aria-hidden="true"><path d="M0-3V-40"/><path class="start-flag" d="M1-39q14 2 20 9-10 7-20 4z"/></g>' : ''}
      ${selection || ''}
      ${chapter}${label}</g>`;
    return { locked, markup };
  });
  lockedNodeLayer.innerHTML = rendered.filter(node => node.locked).map(node => node.markup).join('');
  nodeLayer.innerHTML = rendered.filter(node => !node.locked).map(node => node.markup).join('');
}

function renderCard() {
  const node = byId.get(selectedId)!;
  if (node.id === 'n1') {
    element('battle-card').innerHTML = `
      <div class="card-tabs"><span>출발 노드</span></div>
      <h2>탐험의 시작점</h2>
      <p class="card-file">데이터베이스 3장 · 중앙 야영지</p>
      <div class="start-card-flag" aria-hidden="true"><i></i><b></b></div>
      <dl><div><dt>상태</dt><dd>안전 지역 · 전투 없음</dd></div>
      <div><dt>역할</dt><dd>모든 학습 경로가 시작되는 장소</dd></div></dl>
      <p class="card-note">주변의 황금색 노드를 선택해 첫 전투를 시작하세요.</p>`;
    return;
  }
  const unlocks = node.children.filter(id => byId.get(id)?.state === 'locked').length;
  const encounter = monstersForNode(node.id);
  const previewMonsters = encounter.slice(0, 2);
  element('battle-card').innerHTML = `
    <div class="card-tabs"><span>전투 노드</span><span>보통 난이도</span></div>
    <h2>몬스터 ${encounter.length}마리가 기다려요</h2>
    <p class="card-file">${node.title} · ${node.pageStart}–${node.pageEnd}쪽</p>
    <div class="monster-board monster-count-${previewMonsters.length}">
      ${previewMonsters.map(definition => `<div><span>${definition.name}</span>${monster(definition.kind)}</div>`).join('')}
    </div>
    <dl><div><dt>문제</dt><dd>${encounter.length}개 · 객관식</dd></div>
    <div><dt>보상</dt><dd>${unlocks ? '클리어하면 길 ' + unlocks + '개 열기' : '학습 진행도 갱신'}</dd></div>
    <div><dt>내 HP</dt><dd>${playerHp} / 10 · 지도 전체에서 이어져요</dd></div></dl>
    <button class="battle-button" id="battle-button">${node.state === 'clear' ? '복습 전투' : '전투 시작'} <span aria-hidden="true">→</span></button>
    <p class="card-note">몬스터를 모두 물리치거나 HP가 0이 될 때까지 싸워요.</p>`;
  element('battle-button').addEventListener('click', startSelectedBattle);
}

function render() {
  element('routes').innerHTML = routeMarkup();
  renderNodes();
  renderFog();
  element('frontier-routes').innerHTML = frontierRouteMarkup();
  renderCard();
  const progress = nodes.filter(node => node.id !== 'n1' && node.state === 'clear').length;
  const percent = Math.round(progress / total * 100);
  element('progress-count').textContent = `${progress} / ${total}`;
  element('progress-percent').textContent = `${percent}%`;
  element('progress-fill').style.width = `${percent}%`;
  element('end-button').textContent = progress === total ? '탐험 결과' : '탐험 종료';
  renderHearts();
  minimap.innerHTML = minimapMarkup();
  updateCamera();
}

function heartMarkup(hp: number, maxHp: number) {
  return Array.from({ length: Math.ceil(maxHp / 2) }, (_, index) => {
    const remaining = hp - index * 2;
    return `<i class="${remaining >= 2 ? 'full' : remaining === 1 ? 'half' : ''}" aria-hidden="true">♥</i>`;
  }).join('');
}

function renderHearts() {
  renderInventory(false);
  const hearts = element('hearts');
  hearts.innerHTML = heartMarkup(playerHp, 10);
  hearts.setAttribute('aria-label', `체력 ${playerHp}/10`);
  const label = hearts.nextElementSibling;
  if (label) label.textContent = `${playerHp} / 10`;
}

function itemArt(kind: ItemKind) {
  const drawing = kind === 'potion'
    ? '<path d="M25 9h14v12l-4 4v5c24 7 19 27-3 27S5 37 29 30v-5l-4-4z" fill="#f5dfbf"/><path d="M25 23h14l-4 5v4c22 6 18 24-3 24S11 38 29 32v-4z" fill="#d65d52"/><path d="M32 47c-3-3-10-7-7-11 2-3 5-1 7 1 2-2 5-4 7-1 3 4-4 8-7 11Z" fill="#fff0db"/><rect x="25" y="8" width="14" height="7" rx="2" fill="#b78350"/>'
    : '<path d="M6 16h52v10a6 6 0 0 0 0 12v10H6V38a6 6 0 0 0 0-12z" fill="#f5ca61" stroke="#cc923a" stroke-width="2"/><path d="M17 21h30v22H17z" fill="none" stroke="#b7792c" stroke-dasharray="2 2"/><path d="m32 23 3 6 7 1-5 4 1 7-6-4-6 4 1-7-5-4 7-1z" fill="#bb7b29"/>';
  return `<svg class="item-art" viewBox="0 0 64 64" aria-hidden="true">${drawing}</svg>`;
}

function renderInventory(inBattle: boolean) {
  const container = element(inBattle ? 'battle-items' : 'map-items');
  container.innerHTML = `<button class="item-counter inventory-trigger${passArmed ? ' pass-armed' : ''}" type="button"
    aria-label="아이템 가방 · 회복 물약 ${inventory.potion}개 · PASS ${inventory.pass}개${passArmed ? ' · PASS 예약됨' : ''}" aria-haspopup="dialog"
    ${inBattle && (battleBusy || activeBattle?.status !== 'active') ? 'disabled' : ''}>
    ${itemArt('potion')}<b>${inventory.potion}</b>${itemArt('pass')}<b>${inventory.pass}</b>${passArmed ? '<small class="pass-status">예약</small>' : ''}
  </button>`;
  container.querySelector('button')!.onclick = showInventory;
}

function showInventory() {
  if (battleBusy) return;
  const dialog = element<HTMLDialogElement>('inventory-dialog');
  dialog.innerHTML = `<h2 id="inventory-title">아이템 가방</h2>
    <p>현재 HP ${playerHp} / 10${passArmed ? ' · PASS 사용 예약 중' : ''}</p>
    <div class="reward-options">${(['potion', 'pass'] as const).map(kind => {
      const disabled = !inventory[kind] || (kind === 'potion' && playerHp >= 10);
      const label = kind === 'potion' ? '바로 사용' : passArmed ? '예약 취소' : '다음 노드에 사용';
      return `<button type="button" class="inventory-option" data-item="${kind}" ${kind === 'pass' ? `aria-pressed="${passArmed}"` : ''} ${disabled ? 'disabled' : ''}>
        ${itemArt(kind)}<strong>${itemLabels[kind]} · ${inventory[kind]}개</strong><small>${itemDescriptions[kind]}</small>
        <span>${!inventory[kind] ? '보유량 없음' : disabled ? 'HP가 가득 찼어요' : label}</span>
      </button>`;
    }).join('')}</div>
    <form method="dialog"><button type="submit" autofocus>닫기</button></form>`;
  dialog.querySelectorAll<HTMLButtonElement>('[data-item]').forEach(button => {
    button.onclick = async () => {
      if (battleBusy) return;
      const kind = button.dataset.item;
      let message: string;
      if (kind === 'pass' && inventory.pass > 0) {
        passArmed = !passArmed;
        message = passArmed ? '다음에 선택하는 도전 가능 노드를 PASS해요.' : 'PASS 예약을 취소했어요.';
      } else if (kind === 'potion' && inventory.potion > 0 && playerHp < 10) {
        const previousHp = playerHp;
        battleBusy = true;
        try {
          if (activeBattle) {
            activeBattle = await battleService.useRecoveryPotion(activeBattle.id);
            playerHp = activeBattle.playerHp;
          } else {
            playerHp = Math.min(10, playerHp + 3);
          }
          inventory.potion--;
        } catch {
          showToast('회복 물약을 사용하지 못했어요.');
          return;
        } finally { battleBusy = false; }
        message = `HP가 ${playerHp - previousHp} 회복됐어요.`;
      } else {
        return;
      }
      saveProgress();
      dialog.close();
      if (activeBattle) renderBattle();
      else render();
      element(activeBattle ? 'battle-items' : 'map-items').querySelector('button')?.focus();
      showToast(message);
    };
  });
  dialog.showModal();
}

function monsterFigureMarkup(entry: BattleMonster) {
  const columns = { idle: 0, selected: 1, hit: 2, attack: 3, defeated: 4 } as const;
  return monsterSprite(monsterDefinition(entry.kind).row, columns[entry.visualState], 'paper-monster battle-monster-sprite');
}

function renderBattle() {
  if (!activeBattle) return;
  const battle = activeBattle;
  const result = battle.lastResult;
  const resolved = result?.correct === true;
  const remaining = battle.monsters.filter(entry => entry.currentHp > 0).length;
  element('battle-title').textContent = `DB_03.pdf · 전투 중 · ${battle.nodeTitle}`;
  element('battle-banner-title').textContent = `남은 몬스터 ${remaining} / ${battle.monsters.length}`;
  const cleared = nodes.filter(node => node.id !== 'n1' && node.state === 'clear').length;
  element('battle-progress').textContent = `${cleared} / ${total} · ${Math.round(cleared / total * 100)}%`;
  element('battle-progress-fill').style.width = `${cleared / total * 100}%`;
  element('battle-hearts').innerHTML = heartMarkup(battle.playerHp, battle.playerMaxHp);
  element('battle-hp-text').textContent = `${battle.playerHp} / ${battle.playerMaxHp}`;
  renderInventory(true);
  const party = element('monster-party');
  party.innerHTML = battle.monsters.map((entry, index) => {
    const defeated = entry.currentHp <= 0;
    const targeted = battle.selectedMonsterId === entry.id && !resolved;
    return `<button class="monster-slot state-${entry.visualState}${targeted ? ' is-target' : ''}" data-monster="${entry.id}" ${defeated || battle.status !== 'active' || battleBusy || resolved ? 'disabled' : ''} aria-pressed="${targeted}" aria-label="${entry.name}${defeated ? ', 처치됨' : ', 선택'}">
      <span class="monster-shadow"></span>${monsterFigureMarkup(entry.visualState === 'selected' && !targeted ? { ...entry, visualState: 'idle' } : entry)}
      <strong>문제 ${index + 1} · ${entry.name}</strong>
      ${entry.visualState === 'attack' && result?.damageTaken ? '<span class="damage-tag">−1</span>' : ''}
    </button>`;
  }).join('');
  party.querySelectorAll<HTMLButtonElement>('[data-monster]').forEach(button => {
    button.onclick = async () => {
      if (!activeBattle || battleBusy) return;
      battleBusy = true;
      try {
        activeBattle = await battleService.selectMonster(activeBattle.id, button.dataset.monster!);
        selectedAnswer = null;
      } catch (error) { showToast(error instanceof Error ? error.message : '몬스터를 선택하지 못했어요.'); }
      finally { battleBusy = false; renderBattle(); }
    };
  });

  const selected = battle.monsters.find(entry => entry.id === (resolved || battle.status === 'defeat' ? result?.monsterId : battle.selectedMonsterId));
  const question = selected && battle.questions.find(entry => entry.id === selected.questionId);
  const card = element('question-card');
  if (!selected || !question) {
    card.innerHTML = '<p class="battle-wait">전투 결과를 정리하고 있어요…</p>';
  } else {
    const heading = `<div class="question-heading"><span>문제 ${battle.monsters.indexOf(selected) + 1} · ${selected.name}</span><strong>${resolved ? '정답' : '객관식'}</strong></div>`;
    if (resolved && result) {
      card.innerHTML = `${heading}<h2 class="correct-title">정답! ${question.choices[result.correctAnswer]}</h2>
        <p class="answered-question">${question.content}</p>
        <div class="answer-feedback correct"><strong>해설</strong><span>${result.explanation}</span><small>${result.source}</small></div>
        <div class="question-actions"><button class="submit-answer" id="next-monster" ${battleBusy ? 'disabled' : ''}>${remaining ? '다음 몬스터로 →' : '전투 결과 보기 →'}</button></div>`;
      element('next-monster').onclick = async () => {
        if (battleBusy) return;
        if (!battle.selectedMonsterId) return renderBattleResult();
        battleBusy = true;
        try {
          activeBattle = await battleService.selectMonster(battle.id, battle.selectedMonsterId);
        } catch (error) {
          showToast(error instanceof Error ? error.message : '다음 문제를 열지 못했어요.');
        } finally { battleBusy = false; renderBattle(); }
      };
      return;
    }
    card.innerHTML = `${heading}
      <h2>${question.content}</h2>
      <div class="answer-grid">${question.choices.map((choice, index) => `<button class="answer-option${selectedAnswer === index ? ' selected' : ''}${result?.selectedAnswer === index ? ' wrong-choice' : ''}" data-answer="${index}" aria-pressed="${selectedAnswer === index}" ${battleBusy || battle.status !== 'active' ? 'disabled' : ''}><b>${index + 1}</b><span>${choice}</span></button>`).join('')}</div>
      <div class="question-actions"><span class="retry-note">${result ? `오답 · 반격으로 HP가 ${result.damageTaken} 감소했어요.` : ''}</span>
      <button class="submit-answer" id="submit-answer" ${selectedAnswer === null || battleBusy || battle.status !== 'active' ? 'disabled' : ''}>${result ? '다시 제출' : '정답 제출'}</button></div>`;
    card.querySelectorAll<HTMLButtonElement>('[data-answer]').forEach(button => {
      button.onclick = () => { selectedAnswer = Number(button.dataset.answer); renderBattle(); };
    });
    const submit = card.querySelector<HTMLButtonElement>('#submit-answer');
    if (submit) submit.onclick = () => { if (selectedAnswer !== null) void submitBattleAnswer(selectedAnswer); };
  }

  if (battle.status === 'defeat' && !battleBusy) renderBattleResult();
}

async function startSelectedBattle() {
  const node = byId.get(selectedId)!;
  if (node.id === 'n1') return showToast('출발 지점은 전투 노드가 아니에요.');
  if (node.state === 'locked' || battleBusy) return;
  battleBusy = true;
  const button = element<HTMLButtonElement>('battle-button');
  button.disabled = true;
  button.textContent = '전투 준비 중…';
  try {
    activeBattle = await battleService.startBattle(node.id, node.title, playerHp);
    selectedAnswer = null;
    element('exploration-screen').hidden = true;
    element('battle-screen').hidden = false;
  } catch (error) {
    showToast(error instanceof Error ? error.message : '전투를 시작하지 못했어요.');
    button.disabled = false;
    button.textContent = '전투 시작 →';
  } finally { battleBusy = false; renderBattle(); }
}

async function waitForPose(ms: number) {
  if (!window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    await new Promise(resolve => window.setTimeout(resolve, ms));
  }
}

async function submitBattleAnswer(answer: number) {
  if (!activeBattle || !activeBattle.selectedMonsterId || battleBusy) return;
  battleBusy = true;
  const targetId = activeBattle.selectedMonsterId;
  try {
    activeBattle = await battleService.submitAnswer(activeBattle.id, targetId, answer);
    playerHp = activeBattle.playerHp;
    const result = activeBattle.lastResult;
    const target = activeBattle.monsters.find(monster => monster.id === targetId);
    const questionIndex = activeBattle.questions.findIndex(question => question.id === target?.questionId);
    const question = activeBattle.questions[questionIndex];
    if (result && question && !allNodesCleared()) {
      const key = `${activeBattle.nodeId}:${questionIndex}`;
      const previous = questionRecords.get(key);
      if (!previous?.solved) {
        questionRecords.set(key, {
          question: question.content, answer: question.choices[result.correctAnswer],
          explanation: result.explanation, solved: result.correct,
          wrongAttempts: (previous?.wrongAttempts ?? 0) + (result.correct ? 0 : 1),
        });
      }
    }
    selectedAnswer = null;
    renderBattle();
    if (activeBattle.lastResult?.correct) {
      await waitForPose(400);
      activeBattle = await battleService.setMonsterVisualState(activeBattle.id, targetId, 'defeated');
      renderBattle();
      if (activeBattle.status === 'victory') await waitForPose(300);
    } else {
      await waitForPose(480);
      for (const entry of activeBattle.monsters) {
        entry.visualState = entry.id === activeBattle.selectedMonsterId ? 'selected' : 'idle';
      }
    }
  } catch (error) { showToast(error instanceof Error ? error.message : '답안을 제출하지 못했어요.'); }
  finally {
    battleBusy = false;
    renderBattle();
    if (activeBattle?.status === 'victory') renderBattleResult();
  }
}

function renderBattleResult() {
  if (!activeBattle) return;
  const battle = activeBattle;
  const victory = battle.status === 'victory';
  const node = byId.get(battle.nodeId)!;
  const hasReward = victory && node.state === 'ready';
  const newPaths = node.children.filter(id => byId.get(id)?.state === 'locked').length;
  const result = element<HTMLDialogElement>('battle-result-card');
  if (result.open) return;
  result.innerHTML = `
    ${victory ? '<span class="clear-trophy" aria-hidden="true">🏆</span><span class="clear-sticker">STAGE CLEAR</span>' : ''}
    <h2 id="battle-result-title">${hasReward ? '노드 클리어!' : victory ? '복습 완료!' : '이번 탐험은 여기까지예요'}</h2>
    <p>${victory ? `몬스터 ${battle.monsters.length}마리를 모두 물리쳤어요.${hasReward && newPaths ? ` · 새로운 길 ${newPaths}개가 열려요` : ''}` : 'HP가 모두 소진되었어요.'}</p>
    <form id="battle-reward-form">
      ${hasReward ? `<fieldset class="reward-choices">
        <legend>보상을 하나 골라 가져가요</legend>
        <p>현재 HP ${battle.playerHp} / ${battle.playerMaxHp} · 받은 아이템은 가방에서 사용할 수 있어요.</p>
        <div class="reward-options">${(['potion', 'pass'] as const).map(kind => `<label class="reward-option">
          <input type="radio" name="reward" value="${kind}" ${kind === 'potion' ? 'checked autofocus' : ''}>
          <small class="reward-count">지금 ${inventory[kind]}개</small><span class="reward-check" aria-hidden="true">✓</span>
          ${itemArt(kind)}<strong>${itemLabels[kind]} 1개</strong><small>${itemDescriptions[kind]}</small>
        </label>`).join('')}</div>
      </fieldset>` : ''}
      <button class="battle-button" id="return-to-map" ${hasReward ? '' : 'autofocus'}>${hasReward ? '회복 물약 받고 지도 돌아가기 →' : '지도로 돌아가기 →'}</button>
    </form>`;
  const form = result.querySelector<HTMLFormElement>('#battle-reward-form')!;
  const getReward = () => {
    const choice = new FormData(form).get('reward');
    return choice === 'potion' || choice === 'pass' ? choice : undefined;
  };
  form.onchange = () => {
    const choice = getReward();
    if (choice) element('return-to-map').textContent = `${itemLabels[choice]} 받고 지도 돌아가기 →`;
  };
  form.onsubmit = event => {
    event.preventDefault();
    const choice = getReward();
    if (hasReward && !choice) return;
    finishBattle(victory, choice);
  };
  result.oncancel = event => event.preventDefault();
  result.showModal();
}

function finishBattle(victory: boolean, reward?: ItemKind) {
  if (!activeBattle) return;
  const node = byId.get(activeBattle.nodeId)!;
  if (victory && node.state === 'ready' && !reward) return renderBattleResult();
  const newlyCleared = Boolean(victory && reward && clearBattle(node, byId));
  if (newlyCleared && reward) inventory[reward]++;
  if (!victory) playerHp = Math.max(4, playerHp);
  saveProgress();
  activeBattle = null;
  element('battle-screen').hidden = true;
  element('exploration-screen').hidden = false;
  element<HTMLDialogElement>('battle-result-card').close();
  render();
  if (newlyCleared && allNodesCleared()) showExplorationResult();
  showToast(reward ? `${itemLabels[reward]} 1개를 받았어요.` : victory ? '복습을 마쳤어요.' : '체력을 조금 회복하고 지도에 돌아왔어요.');
}

let toastTimer = 0;
function showToast(message: string) {
  const toast = element('toast');
  toast.textContent = message;
  toast.classList.add('visible');
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => toast.classList.remove('visible'), 2600);
}

let pointer: { id: number; x: number; y: number; cameraX: number; cameraY: number } | undefined;
let dragged = false;
viewport.addEventListener('pointerdown', event => {
  if (event.button !== 0 || pointer) return;
  dragged = false;
  pointer = { id: event.pointerId, x: event.clientX, y: event.clientY, cameraX: camera.x, cameraY: camera.y };
});
viewport.addEventListener('pointermove', event => {
  if (!pointer || pointer.id !== event.pointerId) return;
  const dx = event.clientX - pointer.x;
  const dy = event.clientY - pointer.y;
  if (!dragged && Math.hypot(dx, dy) < 5) return;
  if (!dragged) viewport.setPointerCapture(event.pointerId);
  dragged = true;
  viewport.classList.add('dragging');
  camera.x = pointer.cameraX - dx / view().scale;
  camera.y = pointer.cameraY - dy / view().scale;
  updateCamera();
});
for (const event of ['pointerup', 'pointercancel', 'lostpointercapture'] as const) {
  window.addEventListener(event, e => {
    if (pointer?.id !== e.pointerId) return;
    pointer = undefined;
    viewport.classList.remove('dragging');
  });
}
viewport.addEventListener('click', event => {
  if (!dragged) return;
  dragged = false;
  event.stopPropagation();
}, true);
viewport.addEventListener('wheel', event => {
  event.preventDefault();
  const box = viewport.getBoundingClientRect();
  zoom(Math.exp(-event.deltaY * .0015), event.clientX - box.left - box.width / 2, event.clientY - box.top - box.height / 2);
}, { passive: false });

function selectNode(target: EventTarget | null, keyboard = false) {
  const id = (target as Element | null)?.closest<SVGGElement>('[data-node]')?.dataset.node;
  if (!id) return;
  const node = byId.get(id);
  if (!node) return;
  if (node.state === 'locked') return showToast('앞의 노드를 먼저 클리어해 주세요.');
  selectedId = id;
  const passed = passArmed && inventory.pass > 0 && id !== 'n1' && clearBattle(node, byId);
  if (passed) {
    inventory.pass--;
    passArmed = false;
    passedNodes++;
    saveProgress();
    showToast(`PASS로 ‘${node.title}’ 노드를 건너뛰었어요.`);
  }
  render();
  if (passed && allNodesCleared()) showExplorationResult();
  else if (keyboard) nodeLayer.querySelector<SVGElement>(`[data-node="${id}"]`)?.focus();
}
nodeLayer.addEventListener('click', event => selectNode(event.target));
nodeLayer.addEventListener('keydown', event => {
  if (event.key !== 'Enter' && event.key !== ' ') return;
  event.preventDefault();
  selectNode(event.target, true);
});
viewport.addEventListener('keydown', event => {
  if (event.target !== viewport) return;
  const step = 55 / camera.zoom;
  switch (event.key) {
    case 'ArrowLeft': camera.x -= step; break;
    case 'ArrowRight': camera.x += step; break;
    case 'ArrowUp': camera.y -= step; break;
    case 'ArrowDown': camera.y += step; break;
    case '+': case '=': zoom(1.2); break;
    case '-': zoom(1 / 1.2); break;
    default: return;
  }
  event.preventDefault();
  updateCamera();
});
minimap.addEventListener('pointerdown', event => {
  const transform = minimap.getScreenCTM();
  if (!transform) return;
  const point = new DOMPoint(event.clientX, event.clientY).matrixTransform(transform.inverse());
  camera.x = point.x;
  camera.y = point.y;
  updateCamera();
});

function confirm(title: string) {
  const dialog = element<HTMLDialogElement>('confirm-dialog');
  dialog.innerHTML = `<h2>${title}</h2><p>탐험 진행도와 HP는 이 브라우저에 자동 저장돼요.</p>
    <form method="dialog"><button value="continue">계속 탐험하기</button><button value="close">확인</button></form>`;
  dialog.showModal();
}

const tape = art('tape.png');
if (tape) element('battle-card').style.setProperty('--tape', `url("${tape}")`);
const paper = art('paper.webp');
if (paper) document.documentElement.style.setProperty('--paper', `url("${paper}")`);
minimap.setAttribute('viewBox', worldView);
element('leave-button').onclick = () => confirm('지도를 나갈까요?');
element('end-button').onclick = () => {
  if (allNodesCleared()) showExplorationResult();
  else confirm('오늘의 탐험을 마칠까요?');
};
element('battle-retreat').onclick = () => {
  if (battleBusy) return;
  if (!activeBattle || activeBattle.status !== 'active') return finishBattle(activeBattle?.status === 'victory');
  const dialog = element<HTMLDialogElement>('confirm-dialog');
  dialog.innerHTML = '<h2>전투에서 물러날까요?</h2><p>이 노드는 클리어되지 않으며 전투 중 받은 피해는 유지돼요.</p><form method="dialog"><button value="continue">계속 싸우기</button><button id="confirm-retreat" value="close">지도로 돌아가기</button></form>';
  dialog.showModal();
  dialog.querySelector<HTMLButtonElement>('#confirm-retreat')!.onclick = () => {
    playerHp = activeBattle?.playerHp ?? playerHp;
    saveProgress();
    activeBattle = null;
    element('battle-screen').hidden = true;
    element('exploration-screen').hidden = false;
    render();
  };
};
renderTerrain();
render();
if (import.meta.env.DEV) {
  element('map-scroll').insertAdjacentHTML('afterend', `<div class="map-debug" role="group" aria-label="지도 디버그">
    <button type="button" id="debug-fog" aria-controls="fog" aria-pressed="false">구름 끄기</button>
    <button type="button" id="debug-complete">지도 완성하기</button>
  </div>`);
  const debugFog = element<HTMLButtonElement>('debug-fog');
  debugFog.onclick = () => {
    const hidden = element<SVGGElement>('fog').classList.toggle('debug-hidden');
    debugFog.textContent = hidden ? '구름 켜기' : '구름 끄기';
    debugFog.setAttribute('aria-pressed', String(hidden));
  };
  element('debug-complete').onclick = () => {
    const originalStates = nodes.map(node => node.state);
    nodes.forEach(node => { node.state = 'clear'; });
    render();
    element('exploration-result').addEventListener('close', () => {
      nodes.forEach((node, index) => { node.state = originalStates[index]; });
      render();
    }, { once: true });
    showExplorationResult(true);
  };
}
new ResizeObserver(updateCamera).observe(viewport);
