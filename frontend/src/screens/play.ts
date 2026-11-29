// Figma 04 탐험·전투, 05 탐험 완료.
// 화면은 백엔드 snapshot과 이벤트를 표시만 한다. 정답 여부·피해·입장 가능 여부·진행도는 엔진이 판정한다.
import { ApiError, api } from '../api.ts';
import type { BattleView, GameEvent, MapNode, Result, Reveal, ReviewView, Snapshot } from '../types.ts';
import {
  DIFFICULTY_LABEL, asset, confirmModal, h, hearts, icon, modal, monster, primaryButton, progressBar,
  textButton, toast, yellowButton, type ModalHandle,
} from '../ui.ts';

const ITEM = {
  recovery: { name: '회복 물약', image: 'item-recovery.png', text: (n: number) => `HP를 ${n} 회복해요` },
  pass: { name: 'PASS', image: 'item-pass.png', text: () => '문제 하나를 건너뛰어요' },
} as const;

/** 정답·PASS·오류 제외 뒤 보여 줄 해설. 마지막 몬스터면 snapshot.battle이 이미 비어 있으므로 직전 전투 화면을 함께 둔다. */
interface Feedback {
  kind: 'correct' | 'passed' | 'excluded';
  slot: number;
  question: { question: string; options: string[] };
  reveal: Reveal;
  battle: BattleView;
}

export function renderPlay(app: HTMLElement, mapId: string): () => void {
  let snap: Snapshot | null = null;
  let selected: string | null = null;
  let feedback: Feedback | null = null;
  let wrongNotice = false;
  let choice: number | null = null;
  let busy = false;
  let pendingEnd = false;
  let camera = { x: 0, y: 0, zoom: 0.8 };
  let cameraReady = false;
  let lastMapNodes: MapNode[] = [];
  let miniResize: ResizeObserver | undefined;
  let disposed = false;
  let popup: ModalHandle | null = null;
  /** 복기에서 맞힌 문제의 해설. 마지막 문제면 snapshot.review가 이미 비어 있다. */
  let reviewFeedback: { question: ReviewView['current']; reveal: Reveal; firstTry: boolean; index: number; total: number; last: boolean } | null = null;
  let reviewDone: { total: number; firstTry: number } | null = null;

  const top = h('header', { class: 'play-top' });
  const stage = h('div', { class: 'play-stage' });
  app.append(h('main', { class: 'play' }, top, stage));

  api.getMap(mapId).then((s) => {
    snap = s;
    if (s.session.status === 'ended') pendingEnd = true;
    draw();
  }).catch((e: ApiError) => {
    stage.replaceChildren(h('div', { class: 'empty' }, h('h2', { class: 'empty-title' }, '지도를 열지 못했어요'), h('p', { class: 'muted' }, e.message),
      primaryButton('내 지도로', () => { location.hash = '#/maps'; })));
  });

  return () => { disposed = true; miniResize?.disconnect(); popup?.close(); };

  // ------------------------------------------------------------------ 행동
  async function act(action: Record<string, unknown>): Promise<GameEvent[] | null> {
    if (busy || !snap) return null;
    busy = true;
    const before = snap;
    try {
      const res = await api.act(mapId, action);
      if (disposed) return null;
      snap = res.snapshot;
      handleEvents(before, res.events);
      return res.events;
    } catch (e) {
      const err = e as ApiError;
      toast(err.message, 'error');
      if (err.status === 409) snap = await api.getMap(mapId).catch(() => snap); // 화면이 오래됐으면 새로 받는다
      return null;
    } finally {
      busy = false;
      if (!disposed) draw();
    }
  }

  function handleEvents(before: Snapshot, events: GameEvent[]) {
    wrongNotice = false;
    for (const ev of events) {
      if (ev.type === 'answer_judged' && ev.correct === false) {
        wrongNotice = true;
        choice = null;
      }
      const reveal = ev.reveal as Reveal | undefined;
      const kind = ev.type === 'answer_judged' ? 'correct' : ev.type === 'item_used' ? 'passed' : ev.type === 'question_excluded' ? 'excluded' : null;
      if (kind && reveal && before.battle?.current) {
        feedback = { kind, slot: before.battle.current.slot, question: before.battle.current.question, reveal, battle: snap?.battle ?? markDone(before.battle, kind) };
        choice = null;
      }
      if (ev.type === 'battle_lost') lostPopup();
      if (ev.type === 'map_ended') pendingEnd = true;
      if (ev.type === 'battle_started') { choice = null; feedback = null; }
      if (ev.type === 'item_used' && ev.item === 'recovery') toast(`회복 물약을 썼어요. HP +${ev.healed}`);
      if (ev.type === 'review_answer') {
        choice = null;
        if (ev.correct === false) wrongNotice = true;
        else if (before.review) {
          reviewFeedback = {
            question: before.review.current, reveal: ev.reveal as Reveal, firstTry: Boolean(ev.firstTry),
            index: before.review.index, total: before.review.total, last: !snap?.review,
          };
        }
      }
      if (ev.type === 'review_completed') reviewDone = { total: Number(ev.total), firstTry: Number(ev.firstTry) };
      if (ev.type === 'review_started' || ev.type === 'review_ended') { choice = null; reviewFeedback = null; }
    }
  }

  /** 마지막 몬스터를 처리해 전투가 끝났을 때, 해설 뒤 배경으로 쓸 전투 화면. */
  function markDone(battle: BattleView, kind: Feedback['kind']): BattleView {
    const status = kind === 'correct' ? 'defeated' : kind;
    return {
      ...battle, remaining: 0, currentSlot: null, current: null,
      enemies: battle.enemies.map((e) => (e.slot === battle.currentSlot ? { ...e, status } : e)),
    };
  }

  // ------------------------------------------------------------------ 그리기
  function draw() {
    if (!snap) return;
    miniResize?.disconnect();
    drawTop(snap);
    const inBattle = snap.session.phase === 'battle' || feedback !== null;
    if (snap.session.phase === 'review' || reviewFeedback) {
      stage.replaceChildren(reviewView(snap));
    } else if (inBattle) {
      stage.replaceChildren(battleView(snap));
    } else {
      stage.replaceChildren(mapView(snap));
      if (snap.session.phase === 'reward' && snap.reward && !popup) rewardPopup(snap);
      else if (pendingEnd && !popup) resultPopup();
    }
  }

  function drawTop(s: Snapshot) {
    const phase = s.session.phase === 'review' || reviewFeedback ? '복기 중'
      : s.session.phase === 'battle' || feedback ? '전투 중' : s.session.status === 'ended' ? '탐험 종료' : '탐험 중';
    const canHeal = s.inventory.recovery > 0 && s.player.hp < s.player.maxHp && s.session.status === 'active' && s.session.phase !== 'reward';
    top.replaceChildren(
      h('a', { class: 'back', href: '#/maps', title: '진행 상태는 행동마다 저장돼요' }, '← 나가기'),
      h('div', { class: 'play-title' },
        h('h1', null, s.title),
        h('p', { class: 'muted small' }, [s.meta.fileName, phase, `난이도 ${DIFFICULTY_LABEL[s.meta.difficulty]}`].filter(Boolean).join(' · ')),
      ),
      h('div', { class: 'play-progress' },
        h('div', { class: 'row between small' }, h('strong', null, '진행도'), h('span', { class: 'accent bold' }, `${s.progress.completed} / ${s.progress.total} · ${Math.round(s.progress.percent)}%`)),
        progressBar(s.progress.percent),
      ),
      h('div', { class: 'status-badge' },
        h('strong', null, 'HP'), hearts(s.player.hp, s.player.maxHp), h('span', { class: 'small muted' }, `${s.player.hp} / ${s.player.maxHp}`),
        h('span', { class: 'divider', 'aria-hidden': 'true' }),
        h('button', {
          type: 'button', class: 'item-count', disabled: !canHeal || busy,
          title: canHeal ? `회복 물약 쓰기 (HP +${s.rules.recoveryAmount})` : '회복 물약',
          'aria-label': `회복 물약 ${s.inventory.recovery}개${canHeal ? ', 눌러서 쓰기' : ''}`,
          onclick: () => act({ type: 'use_item', item: 'recovery' }),
        }, h('img', { src: asset('item-recovery.png'), alt: '', width: 18, height: 24 }), String(s.inventory.recovery)),
        h('span', { class: 'item-count', 'aria-label': `PASS ${s.inventory.pass}개` }, h('img', { src: asset('item-pass.png'), alt: '', width: 24, height: 17 }), String(s.inventory.pass)),
      ),
      s.session.status === 'active'
        ? h('button', { type: 'button', class: 'link end-btn', onclick: endExploration }, '탐험 종료')
        : h('button', { type: 'button', class: 'link end-btn', onclick: () => resultPopup() }, '결과 보기'),
    );
  }

  // ------------------------------------------------------------------ 지도 (04-1)
  function mapView(s: Snapshot): HTMLElement {
    const { width, height } = s.world;
    const nodes = new Map(s.nodes.map((n) => [n.id, n]));
    const reachable = new Set(s.session.reachable);
    const completed = new Set(s.session.completed);

    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    svg.setAttribute('class', 'edges');
    svg.setAttribute('width', String(width));
    svg.setAttribute('height', String(height));
    for (const e of s.edges) {
      const a = nodes.get(e.from), b = nodes.get(e.to);
      if (!a || !b) continue;
      const line = document.createElementNS('http://www.w3.org/2000/svg', 'line');
      line.setAttribute('x1', String(a.x)); line.setAttribute('y1', String(a.y));
      line.setAttribute('x2', String(b.x)); line.setAttribute('y2', String(b.y));
      line.setAttribute('class', completed.has(a.id) && completed.has(b.id) ? 'edge done' : 'edge');
      svg.append(line);
    }

    const world = h('div', { class: 'world', style: `width:${width}px;height:${height}px` });
    world.append(...fog(s, lastMapNodes), ...trees(s), svg);
    lastMapNodes = s.nodes;
    for (const area of s.areas) {
      const start = s.nodes.find((n) => n.kind === 'start');
      const first = area.nodeIds.map((id) => nodes.get(id)).find((n) => n && n.kind === 'battle');
      if (!start || !first) continue;
      // 자료 이름표: 출발점에서 그 자료 첫 노드 쪽으로 조금 나간 자리
      const lx = start.x + (first.x - start.x) * 0.55, ly = start.y + (first.y - start.y) * 0.55 - 46;
      world.append(h('span', { class: 'area-tag', style: `left:${lx}px;top:${ly}px;--dot:${area.dark || '#638b66'}` }, area.fileName || area.documentTitle));
    }
    for (const n of s.nodes) world.append(nodeButton(n, reachable));

    const viewport = h('div', { class: 'map-viewport', tabindex: 0, 'aria-label': '탐험 지도. 드래그로 움직이고 휠로 확대해요' }, world);
    const panel = nodePanel(s, selected ? nodes.get(selected) ?? null : null, reachable);
    const mini = svg.cloneNode(true) as SVGSVGElement;
    mini.setAttribute('class', 'minimap');
    mini.setAttribute('viewBox', `0 0 ${width} ${height}`);
    mini.setAttribute('aria-label', '미니맵. 누르거나 드래그해서 보이는 위치를 옮겨요');
    for (const n of s.nodes) {
      const dot = document.createElementNS('http://www.w3.org/2000/svg', 'circle');
      dot.setAttribute('cx', String(n.x)); dot.setAttribute('cy', String(n.y));
      dot.setAttribute('r', n.id === s.session.currentNodeId ? '28' : '18');
      dot.setAttribute('fill', n.id === s.session.currentNodeId ? '#a63f30' : n.cleared ? '#458261' : '#a88029');
      mini.append(dot);
    }
    const frame = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
    frame.setAttribute('class', 'minimap-frame');
    mini.append(frame);
    const root = h('div', { class: 'map-screen' },
      viewport,
      mini,
      panel,
      h('div', { class: 'legend' },
        h('span', null, h('img', { src: asset('node-cleared.png'), alt: '' }), '클리어'),
        h('span', null, h('img', { src: asset('node-available.png'), alt: '' }), '도전 가능'),
        h('span', null, h('img', { src: asset('cloud-white.png'), alt: '' }), '구름 속 (아직 못 간 곳)'),
      ),
      h('div', { class: 'map-hint' }, '✋ 드래그해서 지도를 움직여요 · 휠로 확대·축소'),
      h('div', { class: 'zoom-tools' },
        h('button', { type: 'button', 'aria-label': '확대', onclick: () => zoomBy(1.2) }, '+'),
        h('button', { type: 'button', 'aria-label': '축소', onclick: () => zoomBy(1 / 1.2) }, '−'),
        h('button', { type: 'button', 'aria-label': '현재 위치로', onclick: () => { centerOn(s.session.currentNodeId); } }, '◎'),
      ),
    );

    const apply = () => {
      world.style.transform = `translate(${camera.x}px, ${camera.y}px) scale(${camera.zoom})`;
      frame.setAttribute('x', String(-camera.x / camera.zoom));
      frame.setAttribute('y', String(-camera.y / camera.zoom));
      frame.setAttribute('width', String(viewport.clientWidth / camera.zoom));
      frame.setAttribute('height', String(viewport.clientHeight / camera.zoom));
    };
    const panMini = (e: PointerEvent) => {
      const transform = mini.getScreenCTM();
      if (!transform) return;
      const p = new DOMPoint(e.clientX, e.clientY).matrixTransform(transform.inverse());
      camera.x = viewport.clientWidth / 2 - Math.max(0, Math.min(width, p.x)) * camera.zoom;
      camera.y = viewport.clientHeight / 2 - Math.max(0, Math.min(height, p.y)) * camera.zoom;
      apply();
    };
    mini.onpointerdown = (e) => { mini.setPointerCapture(e.pointerId); panMini(e); };
    mini.onpointermove = (e) => { if (mini.hasPointerCapture(e.pointerId)) panMini(e); };
    miniResize = new ResizeObserver(apply);
    miniResize.observe(viewport);
    const centerOn = (id: string) => {
      const n = nodes.get(id);
      const rect = viewport.getBoundingClientRect();
      if (!n || !rect.width) return;
      const panelSpace = selected ? 360 : 0;
      camera.x = (rect.width - panelSpace) / 2 - n.x * camera.zoom;
      camera.y = rect.height / 2 - n.y * camera.zoom;
      apply();
    };
    const zoomBy = (factor: number, cx?: number, cy?: number) => {
      const rect = viewport.getBoundingClientRect();
      const px = cx ?? rect.width / 2, py = cy ?? rect.height / 2;
      const next = Math.min(1.6, Math.max(0.35, camera.zoom * factor));
      camera.x = px - ((px - camera.x) * next) / camera.zoom;
      camera.y = py - ((py - camera.y) * next) / camera.zoom;
      camera.zoom = next;
      apply();
    };
    viewport.addEventListener('wheel', (e) => {
      e.preventDefault();
      const rect = viewport.getBoundingClientRect();
      zoomBy(e.deltaY < 0 ? 1.1 : 1 / 1.1, e.clientX - rect.left, e.clientY - rect.top);
    }, { passive: false });
    let drag: { x: number; y: number; cx: number; cy: number; moved: boolean } | null = null;
    viewport.addEventListener('pointerdown', (e) => {
      if ((e.target as HTMLElement).closest('.node')) return;
      drag = { x: e.clientX, y: e.clientY, cx: camera.x, cy: camera.y, moved: false };
      viewport.setPointerCapture(e.pointerId);
    });
    viewport.addEventListener('pointermove', (e) => {
      if (!drag) return;
      camera.x = drag.cx + e.clientX - drag.x;
      camera.y = drag.cy + e.clientY - drag.y;
      drag.moved ||= Math.abs(e.clientX - drag.x) + Math.abs(e.clientY - drag.y) > 4;
      apply();
    });
    viewport.addEventListener('pointerup', () => { drag = null; });
    viewport.addEventListener('keydown', (e) => {
      const step = 60;
      const moves: Record<string, [number, number]> = { ArrowLeft: [step, 0], ArrowRight: [-step, 0], ArrowUp: [0, step], ArrowDown: [0, -step] };
      if (moves[e.key]) { camera.x += moves[e.key][0]; camera.y += moves[e.key][1]; apply(); e.preventDefault(); }
      if (e.key === '+' || e.key === '=') zoomBy(1.2);
      if (e.key === '-') zoomBy(1 / 1.2);
    });
    requestAnimationFrame(() => {
      if (!cameraReady) { cameraReady = true; centerOn(s.session.currentNodeId); } else apply();
    });
    return root;
  }

  function nodeButton(n: MapNode, reachable: Set<string>): HTMLElement {
    const isStart = n.kind === 'start';
    const image = n.status === 'current' && !isStart ? 'node-current.png'
      : n.cleared ? 'node-cleared.png'
        : n.status === 'available' || n.status === 'failed' ? 'node-available.png' : null;
    const label = isStart ? '출발' : n.title;
    const state = isStart ? '출발점' : n.cleared ? '클리어' : reachable.has(n.id) ? '도전 가능' : '잠김';
    return h('button', {
      type: 'button',
      class: `node ${n.kind} ${n.status}${selected === n.id ? ' selected' : ''}${n.id === snap?.session.currentNodeId ? ' here' : ''}`,
      style: `left:${n.x}px;top:${n.y}px`,
      'aria-label': `${label}, ${state}`,
      'aria-pressed': String(selected === n.id),
      onclick: () => { selected = selected === n.id ? null : n.id; draw(); },
    },
      image ? h('img', { src: asset(image), alt: '', draggable: 'false' }) : h('span', { class: `disc${isStart ? ' start' : ''}` }),
      n.id === snap?.session.currentNodeId ? h('span', { class: 'here-tag' }, isStart ? '출발' : '지금 위치') : h('span', { class: 'node-label' }, label),
    );
  }

  function nodePanel(s: Snapshot, n: MapNode | null, reachable: Set<string>): HTMLElement {
    if (!n) return h('div', { class: 'node-panel hidden', 'aria-hidden': 'true' });
    const close = h('button', { type: 'button', class: 'panel-x', 'aria-label': '닫기', onclick: () => { selected = null; draw(); } }, '×');
    const active = s.session.status === 'active';
    if (n.kind === 'start') {
      return h('aside', { class: 'node-panel' }, close, h('span', { class: 'tag' }, '출발점'), h('h2', { class: 'panel-title' }, '탐험의 시작'),
        h('p', { class: 'muted' }, '주변의 전투 노드를 클리어하면 구름이 걷히고 새 길이 열려요.'),
        active && reachable.has(n.id) && n.id !== s.session.currentNodeId ? primaryButton('여기로 이동 →', () => act({ type: 'move', node_id: n.id })) : '');
    }
    const pages = n.pages ? (n.pages[0] === n.pages[1] ? `${n.pages[0]}쪽` : `${n.pages[0]}–${n.pages[1]}쪽`) : '';
    let action: Node | string = '';
    let note = '';
    if (!active) note = '종료한 지도예요. 결과에서 문제와 해설을 다시 볼 수 있어요.';
    else if (n.cleared) {
      note = '클리어한 노드는 다시 싸우지 않고 지나갈 수 있어요.';
      if (reachable.has(n.id) && n.id !== s.session.currentNodeId) action = primaryButton('여기로 이동 →', () => act({ type: 'move', node_id: n.id }));
    } else if (reachable.has(n.id)) {
      action = primaryButton('전투 시작 →', async () => { selected = null; await act({ type: 'move', node_id: n.id }); });
      note = '몬스터를 모두 물리치거나 HP가 0이 될 때까지 싸워요.';
    } else note = '먼저 연결된 앞 노드를 클리어해 주세요.';
    // 클리어한 노드: 복기(다시 풀기, HP·보상 영향 없음)와 오답 노트. 종료한 지도에서도 쓸 수 있다.
    const study = n.cleared ? h('div', { class: 'row gap' },
      n.reviewable ? yellowButton('다시 풀기 (복기)', () => { selected = null; act({ type: 'start_review', node_id: n.id }); }, { disabled: busy }) : '',
      h('button', { type: 'button', class: 'btn-ghost small', onclick: () => wrongNotePopup(n.id, n.title) },
        `오답 노트${n.wrongNoteCount ? ` ${n.wrongNoteCount}` : ''}`),
    ) : '';
    return h('aside', { class: 'node-panel', 'aria-label': `${n.title} 정보` }, close,
      h('div', { class: 'row gap' }, h('span', { class: 'tag yellow' }, '전투 노드'), h('span', { class: 'tag' }, `${DIFFICULTY_LABEL[s.meta.difficulty]} 난이도`),
        n.failures ? h('span', { class: 'tag red' }, `실패 ${n.failures}회`) : ''),
      h('h2', { class: 'panel-title' }, n.cleared ? '클리어한 노드예요' : `몬스터 ${n.monsterCount}마리가 기다려요`),
      h('p', { class: 'muted small' }, [s.meta.fileName, n.title, pages].filter(Boolean).join(' · ')),
      h('div', { class: 'panel-monsters' }, ...Array.from({ length: n.monsterCount }, (_, i) => {
        const m = monster(n.enemyKinds?.[i] ?? '', i);
        return h('figure', null, h('img', { src: asset(m.image), alt: '' }), h('figcaption', null, m.name));
      })),
      h('dl', { class: 'panel-info' },
        h('dt', null, '문제'), h('dd', null, `${n.monsterCount}개 · 객관식`),
        h('dt', null, '보상'), h('dd', null, n.cleared ? '받음' : '클리어하면 1개 골라 받기'),
        h('dt', null, '내 HP'), h('dd', null, `${s.player.hp} / ${s.player.maxHp} · 지도 전체에서 이어져요`),
      ),
      action,
      study,
      h('p', { class: 'small muted' }, note),
    );
  }

  // ------------------------------------------------------------------ 복기 (기능 명세 6.3)
  function reviewView(s: Snapshot): HTMLElement {
    const review = s.review;
    const f = reviewFeedback;
    const index = f ? f.index : review?.index ?? 0;
    const total = f ? f.total : review?.total ?? 0;
    let card: HTMLElement;
    if (f) {
      const next = () => {
        reviewFeedback = null;
        wrongNotice = false;
        if (f.last && reviewDone) reviewDonePopup();
        draw();
      };
      card = h('section', { class: 'question-card reveal', 'aria-live': 'polite' },
        h('div', { class: 'row gap' }, h('span', { class: 'tag yellow' }, `복기 ${index + 1} / ${total}`),
          h('span', { class: 'tag green' }, f.firstTry ? '한 번에 정답' : '정답')),
        h('h2', { class: 'question accent' }, `정답! ${f.question.options[f.reveal.answerIndex]}`),
        h('p', null, f.question.question),
        h('div', { class: 'explain' }, h('strong', null, '해설'), h('p', null, f.reveal.explanation),
          h('p', { class: 'small' }, h('span', { class: 'page-chip' }, sourceLabel(s, f.reveal.sourcePage)), ` “${f.reveal.sourceExcerpt}”`)),
        h('div', { class: 'card-foot' },
          h('p', { class: 'small muted' }, '복기는 연습이라 HP·아이템·결과 기록이 바뀌지 않아요.'),
          primaryButton(f.last ? '복기 마치기 →' : '다음 문제 →', next, { autofocus: true }),
        ),
      );
    } else if (review) {
      const tried = new Set(review.current.triedChoices);
      const options = h('div', { class: 'options', role: 'radiogroup', 'aria-label': '보기' }, ...review.current.options.map((text, i) => h('button', {
        type: 'button', role: 'radio', 'aria-checked': String(choice === i),
        class: `option${choice === i ? ' chosen' : ''}${tried.has(i) ? ' tried' : ''}`,
        disabled: tried.has(i) || busy,
        onclick: () => { choice = i; draw(); },
      }, h('span', { class: 'opt-no' }, tried.has(i) ? '✕' : String(i + 1)), h('span', null, text))));
      card = h('section', { class: 'question-card', 'aria-live': 'polite' },
        h('div', { class: 'row between' },
          h('div', { class: 'row gap' }, h('span', { class: 'tag yellow' }, `복기 ${review.index + 1} / ${review.total}`), h('span', { class: 'tag' }, '객관식')),
          h('button', { type: 'button', class: 'link small', onclick: () => act({ type: 'end_review' }) }, '복기 그만하기'),
        ),
        wrongNotice ? h('p', { class: 'wrong-banner', role: 'alert' }, '오답이에요. 다른 보기를 골라 보세요. 복기에서는 HP가 줄지 않아요.') : '',
        h('h2', { class: 'question' }, review.current.question),
        options,
        h('div', { class: 'card-foot' },
          h('p', { class: 'small muted' }, '클리어한 노드의 문제를 처음부터 다시 풀어요. 틀린 보기는 오답 노트에 남아요.'),
          primaryButton('정답 제출', () => { if (choice !== null) act({ type: 'answer', choice_index: choice }); }, { disabled: choice === null || busy, class: 'small' }),
        ),
      );
    } else {
      card = h('section', { class: 'question-card' });
    }
    return h('div', { class: 'battle-screen review' },
      h('div', { class: 'battle-bg', 'aria-hidden': 'true' }),
      h('p', { class: 'battle-status' }, h('strong', null, `복기 ${Math.min(index + 1, total)} / ${total}`), ' · 연습 모드'),
      h('div', { class: 'review-art', 'aria-hidden': 'true' }, icon('book', 96)),
      h('div', { class: 'question-wrap' }, h('div', { class: 'paper-under', 'aria-hidden': 'true' }), card),
    );
  }

  function reviewDonePopup() {
    const done = reviewDone!;
    reviewDone = null;
    const handle = modal(h('div', { class: 'modal-body center' },
      icon('star', 56),
      h('h2', { class: 'modal-title' }, '복기를 마쳤어요'),
      h('p', { class: 'muted' }, `${done.total}문제 중 ${done.firstTry}문제를 한 번에 맞혔어요.`),
      h('p', { class: 'small muted' }, '복기에서 틀린 보기는 오답 노트에 남아요.'),
      primaryButton('지도로 돌아가기', () => handle.close(), { autofocus: true }),
    ), { label: '복기 완료' });
  }

  async function wrongNotePopup(nodeId: string, title: string) {
    let note;
    try {
      note = await api.wrongNote(mapId, nodeId);
    } catch (e) {
      toast((e as ApiError).message, 'error');
      return;
    }
    const entries = note.nodes.flatMap((n) => n.entries);
    const outcomeLabel = { first_try_correct: '한 번에 정답', retry_correct: '다시 풀어 정답', passed: 'PASS', excluded: '오류 제외', unresolved: '미해결' } as const;
    const list = h('ol', { class: 'again-list' }, ...entries.map((q, i) => {
      const wrong = [...new Set([...q.wrongChoices, ...q.reviewWrongChoices])].map((c) => q.options[c]);
      return h('li', null,
        h('div', { class: 'again-row' }, h('span', { class: 'accent bold' }, String(i + 1)), h('span', { class: 'grow' }, q.question),
          h('span', { class: 'tag' }, outcomeLabel[q.outcome])),
        h('div', { class: 'again-detail' },
          wrong.length ? h('p', { class: 'small' }, h('strong', null, '고른 오답 '), wrong.join(', ')) : '',
          h('p', null, h('strong', null, '정답 '), q.options[q.reveal.answerIndex]),
          h('p', { class: 'small' }, q.reveal.explanation),
          h('p', { class: 'small muted' }, `${snap ? sourceLabel(snap, q.reveal.sourcePage) : `${q.reveal.sourcePage}쪽`} · “${q.reveal.sourceExcerpt}”`),
        ),
      );
    }));
    modal(h('div', { class: 'modal-body center result' },
      icon('book', 56),
      h('h2', { class: 'modal-title' }, `오답 노트 · ${title}`),
      h('p', { class: 'muted small' }, '전투에서 틀렸거나 PASS한 문제, 복기에서 틀린 문제를 모았어요.'),
      h('div', { class: 'again' }, entries.length ? list : h('p', { class: 'small muted' }, '이 노드에는 틀린 문제가 없어요.')),
    ), { wide: true, label: '오답 노트' });
  }

  // 미발견 영역을 덮는 구름. 발견한 노드에서 멀리 떨어진 격자점마다 구름을 둔다.
  function fog(s: Snapshot, previous: MapNode[]): HTMLElement[] {
    const out: HTMLElement[] = [];
    const clouds = ['cloud-white.png', 'cloud-blue.png', 'cloud-purple.png'];
    const step = 210;
    for (let y = -60; y < s.world.height + 60; y += step * 0.7) {
      for (let x = -80 + ((y / step) % 2) * 100; x < s.world.width + 80; x += step) {
        const near = s.nodes.reduce((d, n) => Math.min(d, Math.hypot(n.x - x, n.y - y)), Infinity);
        const lifting = near < 250;
        if (lifting && (!previous.length || previous.some(n => Math.hypot(n.x - x, n.y - y) < 250))) continue;
        const k = Math.abs(Math.round(x * 7 + y * 13)) % 3;
        out.push(h('img', { class: lifting ? 'fog lifting' : 'fog', src: asset(clouds[k]), alt: '', style: `left:${x}px;top:${y}px;--s:${0.9 + (k * 0.15)}` }));
      }
    }
    return out;
  }

  // 공개된 지역 주변의 나무 장식. 노드와 길을 가리지 않는 자리에만 둔다.
  function trees(s: Snapshot): HTMLElement[] {
    const nodes = new Map(s.nodes.map((n) => [n.id, n]));
    const segs = s.edges.map((e) => [nodes.get(e.from), nodes.get(e.to)]).filter((p): p is [MapNode, MapNode] => !!p[0] && !!p[1]);
    const out: HTMLElement[] = [];
    const imgs = ['tree-felt.png', 'tree-felt-pine.png', 'tree-pine.png', 'tree-round.png'];
    for (let y = 0; y < s.world.height; y += 130) {
      for (let x = 0; x < s.world.width; x += 150) {
        const jx = x + ((x * 31 + y * 17) % 60), jy = y + ((x * 13 + y * 29) % 50);
        const near = s.nodes.reduce((d, n) => Math.min(d, Math.hypot(n.x - jx, n.y - jy)), Infinity);
        if (near < 110 || near > 240) continue;
        if (segs.some(([a, b]) => segDist(jx, jy, a, b) < 70)) continue;
        if ((jx + jy) % 3 !== 0) continue;
        out.push(h('img', { class: 'tree', src: asset(imgs[(jx + jy) % 4]), alt: '', style: `left:${jx}px;top:${jy}px` }));
      }
    }
    return out;
  }

  // ------------------------------------------------------------------ 전투 (04-3 ~ 04-5)
  function battleView(s: Snapshot): HTMLElement {
    const battle = feedback?.battle ?? s.battle;
    if (!battle) return h('div');
    const alive = battle.enemies.filter((e) => e.status === 'current' || e.status === 'waiting');
    const enemies = h('div', { class: 'enemies' }, ...battle.enemies.map((e) => {
      const m = monster(e.kind, e.slot);
      const isCurrent = !feedback && e.status === 'current';
      const canTarget = !feedback && e.status === 'waiting' && !busy;
      const stamp = e.status === 'defeated' ? '처치!' : e.status === 'passed' ? 'PASS' : e.status === 'excluded' ? '제외' : '';
      const justHit = feedback?.kind === 'correct' && e.slot === feedback.slot;
      const defeated = e.status === 'defeated';
      const pose = m.image.replace('.png', '-defeated.webp');
      return h('button', {
        type: 'button',
        class: `enemy ${e.status}${isCurrent ? ' targeted' : ''}${justHit ? ' hit' : ''}${wrongNotice && isCurrent ? ' strike' : ''}`,
        disabled: !canTarget,
        'aria-label': `문제 ${e.slot + 1} ${m.name}${isCurrent ? ', 지금 공격 중' : canTarget ? ', 눌러서 공격 대상으로' : stamp ? `, ${stamp}` : ''}`,
        onclick: () => { choice = null; wrongNotice = false; act({ type: 'select_target', enemy_slot: e.slot }); },
      },
        isCurrent ? h('span', { class: 'target-mark', 'aria-hidden': 'true' }, '▼') : '',
        h('span', { class: 'enemy-tag' }, h('strong', null, `문제 ${e.slot + 1}`), ` ${m.name}`),
        h('span', { class: 'enemy-pose' },
          h('img', { src: asset(defeated ? pose : m.image), alt: '' }),
          justHit ? h('img', { class: 'impact-pose', src: asset(m.image.replace('.png', '-hit.webp')), alt: '' }) : ''),
        justHit ? h('span', { class: 'paper-scraps', 'aria-hidden': 'true' }) : '',
        stamp ? h('span', { class: 'stamp' }, stamp) : '',
        wrongNotice && isCurrent ? h('span', { class: 'burst' }, `-${s.rules.wrongAnswerDamage}`) : '',
      );
    }));
    return h('div', { class: 'battle-screen' },
      h('div', { class: 'battle-bg', 'aria-hidden': 'true' }),
      h('p', { class: 'battle-status' }, h('strong', null, `남은 몬스터 ${alive.length} / ${battle.total}`),
        feedback ? '' : alive.length > 1 ? ' · 공격할 몬스터를 눌러 바꿀 수 있어요' : '',
        battle.attempt > 1 ? ` · ${battle.attempt}번째 도전` : ''),
      enemies,
      h('div', { class: 'question-wrap' }, h('div', { class: 'paper-under', 'aria-hidden': 'true' }), feedback ? revealCard(s, feedback) : questionCard(s, battle)),
    );
  }

  function questionCard(s: Snapshot, battle: BattleView): HTMLElement {
    const cur = battle.current;
    if (!cur) return h('div', { class: 'question-card' });
    const m = monster(cur.kind, cur.slot);
    const tried = new Set(cur.question.triedChoices);
    const options = h('div', { class: 'options', role: 'radiogroup', 'aria-label': '보기' }, ...cur.question.options.map((text, i) => h('button', {
      type: 'button', role: 'radio', 'aria-checked': String(choice === i),
      class: `option${choice === i ? ' chosen' : ''}${tried.has(i) ? ' tried' : ''}`,
      disabled: tried.has(i) || busy,
      onclick: () => { choice = i; draw(); },
    }, h('span', { class: 'opt-no' }, tried.has(i) ? '✕' : String(i + 1)), h('span', null, text))));
    const submit = () => { if (choice !== null) act({ type: 'answer', choice_index: choice, enemy_slot: cur.slot }); };
    return h('section', { class: 'question-card', 'aria-live': 'polite' },
      h('div', { class: 'row between' },
        h('div', { class: 'row gap' }, h('span', { class: 'tag yellow' }, `문제 ${cur.slot + 1} · ${m.name}`), h('span', { class: 'tag' }, '객관식')),
        h('button', { type: 'button', class: 'link small', onclick: () => reportPopup(cur.slot) }, '문제 오류 신고'),
      ),
      wrongNotice ? h('p', { class: 'wrong-banner', role: 'alert' }, `오답이에요. HP −${s.rules.wrongAnswerDamage} · 같은 문제에 다시 답해 보세요.`) : '',
      h('h2', { class: 'question' }, cur.question.question),
      options,
      h('div', { class: 'card-foot' },
        h('p', { class: 'small muted' }, '틀리면 같은 문제에 다시 답해요. 맞히면 해설과 근거 쪽수를 보여 줘요.'),
        h('div', { class: 'row gap' },
          yellowButton(`PASS 쓰기 (${s.inventory.pass}개)`, () => act({ type: 'use_item', item: 'pass', enemy_slot: cur.slot }), { disabled: s.inventory.pass < 1 || busy }),
          primaryButton('정답 제출', submit, { disabled: choice === null || busy, class: 'small' }),
        ),
      ),
    );
  }

  function revealCard(s: Snapshot, f: Feedback): HTMLElement {
    const m = monster(f.battle.enemies.find((e) => e.slot === f.slot)?.kind ?? '', f.slot);
    const answer = f.question.options[f.reveal.answerIndex];
    const heading = f.kind === 'correct' ? `정답! ${answer}` : f.kind === 'passed' ? `PASS · 정답은 ${answer}` : `오류로 제외 · 정답은 ${answer}`;
    const battleOver = s.session.phase !== 'battle';
    const next = () => { feedback = null; wrongNotice = false; draw(); };
    return h('section', { class: 'question-card reveal', 'aria-live': 'polite' },
      h('div', { class: 'row gap' }, h('span', { class: 'tag yellow' }, `문제 ${f.slot + 1} · ${m.name}`),
        h('span', { class: `tag ${f.kind === 'correct' ? 'green' : ''}` }, f.kind === 'correct' ? '정답' : f.kind === 'passed' ? 'PASS' : '오류 제외')),
      h('h2', { class: `question ${f.kind === 'correct' ? 'accent' : ''}` }, heading),
      h('p', null, f.question.question),
      h('div', { class: 'explain' },
        h('strong', null, '해설'),
        h('p', null, f.reveal.explanation),
        h('p', { class: 'small' }, h('span', { class: 'page-chip' }, sourceLabel(s, f.reveal.sourcePage)), ` “${f.reveal.sourceExcerpt}”`),
      ),
      h('div', { class: 'card-foot' },
        h('p', { class: 'small muted' }, f.kind === 'correct' ? '맞힌 문제는 결과 화면의 학습 기록에 남아요.' : '이 문제는 결과에 따로 기록돼요.'),
        primaryButton(battleOver ? '계속하기 →' : '다음 몬스터로 →', next, { autofocus: true }),
      ),
    );
  }

  // ------------------------------------------------------------------ 팝업
  function rewardPopup(s: Snapshot) {
    const reward = s.reward!;
    let pick = 0;
    const cards = h('div', { class: 'reward-options', role: 'radiogroup', 'aria-label': '보상' });
    const button = primaryButton('', async () => {
      button.disabled = true;
      const events = await act({ type: 'claim_reward', option_index: reward.options[pick].index });
      if (events) { popup?.close(); popup = null; draw(); } else button.disabled = false;
    });
    const drawCards = () => {
      cards.replaceChildren(...reward.options.map((o, i) => {
        const item = ITEM[o.item];
        return h('button', { type: 'button', role: 'radio', 'aria-checked': String(pick === i), class: `reward${pick === i ? ' on' : ''}`, onclick: () => { pick = i; drawCards(); } },
          h('span', { class: 'tag' }, `지금 ${s.inventory[o.item]}개`),
          pick === i ? h('span', { class: 'check', 'aria-hidden': 'true' }, '✓') : '',
          h('img', { src: asset(item.image), alt: '' }),
          h('strong', null, `${item.name} ${o.quantity}개`),
          h('span', { class: 'small muted' }, item.text(s.rules.recoveryAmount)),
        );
      }));
      const chosen = reward.options[pick];
      button.textContent = `${ITEM[chosen.item].name} 받고 지도로 돌아가기 →`;
    };
    drawCards();
    popup = modal(h('div', { class: 'modal-body center' },
      icon('trophy', 56),
      h('span', { class: 'stage-clear' }, 'STAGE CLEAR'),
      h('h2', { class: 'modal-title big' }, '노드 클리어!'),
      h('p', { class: 'muted' }, '몬스터를 모두 물리쳤어요 · 새로운 길이 열렸어요'),
      h('p', { class: 'bold' }, '보상을 하나 골라 가져가요'),
      h('p', { class: 'small muted' }, `지금 HP ${s.player.hp} / ${s.player.maxHp} · HP는 자동으로 회복되지 않아요`),
      cards, button,
    ), { dismissible: false, label: '노드 클리어' });
  }

  function lostPopup() {
    const handle = modal(h('div', { class: 'modal-body center' },
      h('div', { class: 'fail-mark', 'aria-hidden': 'true' }, '♥'),
      h('h2', { class: 'modal-title' }, 'HP가 모두 떨어졌어요'),
      h('p', { class: 'muted' }, '이 노드는 클리어하지 못했어요. 들어오기 전 위치로 돌아가 HP를 회복했어요.'),
      h('p', { class: 'small muted' }, '이미 맞힌 문제는 그대로 남고, 다시 들어가면 남은 몬스터만 나와요.'),
      primaryButton('지도로 돌아가기', () => handle.close(), { autofocus: true }),
    ), { label: 'HP 소진' });
    feedback = null;
  }

  function reportPopup(slot: number) {
    const reason = h('textarea', { class: 'field', rows: 3, maxlength: 500, placeholder: '예: 보기 2와 3이 모두 맞아요', 'aria-label': '오류 내용' });
    const handle = modal(h('div', { class: 'modal-body' },
      h('h2', { class: 'modal-title' }, '문제에 오류가 있나요?'),
      h('p', { class: 'muted small' }, '이 문제를 제외하면 몬스터가 전투에서 빠지고, 정답·해설을 보여 줘요. 결과에는 ‘오류 제외’로 따로 기록되고, 이미 받은 피해는 돌아오지 않아요.'),
      reason,
      h('div', { class: 'row gap end' },
        h('button', { type: 'button', class: 'btn-ghost', onclick: () => handle.close() }, '취소'),
        primaryButton('이 문제 제외하기', () => { handle.close(); act({ type: 'exclude_question', enemy_slot: slot, reason: reason.value }); }, { class: 'small' }),
      ),
    ), { label: '문제 오류 신고' });
  }

  async function endExploration() {
    const ok = await confirmModal({
      title: '탐험을 끝낼까요?',
      body: '지금까지의 결과를 확정하고 지도를 보관함으로 옮겨요. 끝낸 뒤에는 이어서 탐험할 수 없어요. 잠시 쉬려면 ‘나가기’를 눌러 주세요.',
      confirm: '탐험 종료',
    });
    if (!ok) return;
    feedback = null;
    await act({ type: 'end_exploration' });
  }

  async function resultPopup() {
    pendingEnd = false;
    let result: Result;
    try {
      result = await api.result(mapId);
    } catch (e) {
      toast((e as ApiError).message, 'error');
      return;
    }
    if (disposed) return;
    const o = result.outcomes;
    const solved = o.first_try_correct + o.retry_correct + o.passed + o.excluded + o.unresolved;
    const again = result.nodes.flatMap((n) => n.questions).filter((q) => q.reveal && (q.wrongChoices.length > 0 || q.outcome === 'passed'));
    const completed = result.endReason === 'completed';
    const list = h('ol', { class: 'again-list' }, ...again.map((q, i) => {
      const detail = h('div', { class: 'again-detail', hidden: true },
        h('p', null, h('strong', null, '정답 '), q.options[q.reveal!.answerIndex]),
        h('p', { class: 'small' }, q.reveal!.explanation),
        h('p', { class: 'small muted' }, `${sourceLabel(result, q.reveal!.sourcePage)} · “${q.reveal!.sourceExcerpt}”`),
      );
      return h('li', null,
        h('div', { class: 'again-row' },
          h('span', { class: 'accent bold' }, String(i + 1)), h('span', { class: 'grow' }, q.question),
          h('span', { class: 'small muted' }, `${q.reveal!.sourcePage}쪽`),
          h('button', { type: 'button', class: 'btn-mini', onclick: () => { detail.hidden = !detail.hidden; } }, '해설 보기'),
        ),
        detail,
      );
    }));
    popup?.close();
    popup = modal(h('div', { class: 'modal-body center result' },
      icon('trophy', 56),
      h('span', { class: 'stage-clear' }, completed ? 'STAGE CLEAR' : 'EXPLORATION END'),
      h('h2', { class: 'modal-title big' }, completed ? '탐험 완료!' : '탐험 종료'),
      h('p', { class: 'muted' }, `${result.title} · ${solved}문제 · 난이도 ${DIFFICULTY_LABEL[result.meta.difficulty]}`),
      h('div', { class: 'stat-row' },
        h('div', { class: 'stat yellow' }, icon('trophy', 40), h('div', null, h('strong', null, `${Math.round(result.progress.percent)}%`), h('span', null, '진행도'))),
        h('div', { class: 'stat green' }, icon('puzzle', 40), h('div', null, h('strong', null, `${o.first_try_correct} / ${solved}`), h('span', null, '첫 시도 정답'))),
        h('div', { class: 'stat purple' }, icon('compass', 40), h('div', null, h('strong', null, duration(result.meta.playSeconds ?? 0)), h('span', null, '소요 시간'))),
      ),
      h('p', { class: 'small muted' }, `재시도 후 정답 ${o.retry_correct} · PASS ${o.passed} · 오류 제외 ${o.excluded} · 미해결 ${o.unresolved} · 노드 실패 ${result.nodeFailures}회`),
      h('div', { class: 'again' },
        h('h3', null, '다시 볼 문제 ', h('span', { class: 'accent' }, `${again.length}개`)),
        again.length ? list : h('p', { class: 'small muted' }, '틀리거나 건너뛴 문제가 없어요.'),
      ),
      h('div', { class: 'row gap center' },
        textButton('지도 보기', () => { popup?.close(); popup = null; }),
        yellowButton('내 지도로', () => { location.hash = '#/maps'; }),
      ),
    ), { wide: true, label: '탐험 결과', onClose: () => { popup = null; } });
  }
}

function segDist(px: number, py: number, a: MapNode, b: MapNode): number {
  const dx = b.x - a.x, dy = b.y - a.y;
  const len = dx * dx + dy * dy || 1;
  const t = Math.max(0, Math.min(1, ((px - a.x) * dx + (py - a.y) * dy) / len));
  return Math.hypot(px - (a.x + t * dx), py - (a.y + t * dy));
}

function sourceLabel(s: Snapshot | Result, page: number): string {
  const file = s.meta.files?.find(f => page >= f.first_page && page < f.first_page + f.page_count);
  return file ? `${file.file_name} · ${page - file.first_page + 1}쪽` : `${s.meta.fileName || '자료'} · ${page}쪽`;
}

/** 플레이 시간 표시: 59초 → '1분 미만', 125초 → '2분', 3720초 → '1시간 2분'. */
export function duration(seconds: number): string {
  const minutes = Math.floor(seconds / 60);
  if (minutes < 1) return '1분 미만';
  if (minutes < 60) return `${minutes}분`;
  return `${Math.floor(minutes / 60)}시간${minutes % 60 ? ` ${minutes % 60}분` : ''}`;
}
