// Figma 02 내 지도: 이어서 탐험 카드, 검색, 필터(전체·진행 중·보관함·즐겨찾기), 카드 목록,
// 즐겨찾기 별, ••• 메뉴(이름 바꾸기·삭제), 빈 상태(02-3·02-4·02-5), 삭제 확인(02-6), 이름 누락(02-7).
import { ApiError, api } from '../api.ts';
import { pendingJob } from '../pending-job.ts';
import type { MapSummary } from '../types.ts';
import {
  DIFFICULTY_LABEL, type IconName, confirmModal, h, header, hearts, icon, modal, primaryButton,
  progressBar, relativeTime, toast,
} from '../ui.ts';

type Filter = 'all' | 'active' | 'archived' | 'favorite';
const CARD_COLORS = ['#cfe3ef', '#e2d6f0', '#f8e7b8', '#f3dfe3', '#dcebd5'];
const CARD_ICONS: IconName[] = ['book', 'compass', 'flag', 'puzzle', 'star'];

export function renderMaps(app: HTMLElement): () => void {
  let maps: MapSummary[] = [];
  let filter: Filter = 'all';
  let query = '';

  const body = h('div', { class: 'maps-body' });
  const making = h('div', { class: 'making-slot' });
  const count = h('p', { class: 'muted page-sub' }, '불러오는 중…');
  const search = h('input', {
    class: 'search-input', type: 'search', placeholder: '지도 이름으로 찾기', 'aria-label': '지도 이름으로 찾기',
    oninput: (e: Event) => { query = (e.target as HTMLInputElement).value.trim(); draw(); },
  });

  app.append(
    header('maps'),
    h('main', { class: 'page maps-page' },
      h('div', { class: 'page-head' },
        h('div', null, h('h1', { class: 'page-title' }, '내 지도'), count),
        h('div', { class: 'row gap' },
          h('label', { class: 'search' }, h('span', { 'aria-hidden': 'true' }, '⌕'), search),
          primaryButton('+ 새 지도', () => { location.hash = '#/create'; }, { class: 'small' }),
        ),
      ),
      making,
      body,
    ),
  );
  showMaking();

  const closeMenus = () => body.querySelectorAll<HTMLElement>('.card-menu').forEach((el) => { el.hidden = true; });
  document.addEventListener('click', closeMenus);

  const load = () => api.listMaps().then((rows) => { maps = rows; draw(); }).catch((e: ApiError) => {
    count.textContent = '';
    body.replaceChildren(h('div', { class: 'empty' }, h('p', null, e.message), primaryButton('다시 불러오기', load)));
  });
  load();

  return () => document.removeEventListener('click', closeMenus);

  /** 만들고 있는 지도가 있으면 맨 위에 알린다. 지도 만들기 화면에서 이어서 볼 수 있다. */
  function showMaking() {
    const id = pendingJob();
    if (!id) return;
    api.job(id).then((job) => {
      const progress = job.question_count ? ` · 문제 ${job.questions_done ?? 0} / ${job.question_count}` : '';
      const text = job.status === 'running' ? `‘${job.title ?? '새 지도'}’ 지도를 만들고 있어요${progress}`
        : job.status === 'done' ? `‘${job.title ?? '새 지도'}’ 지도가 완성됐어요` : `‘${job.title ?? '새 지도'}’ 지도를 만들지 못했어요`;
      making.replaceChildren(h('a', { class: `making ${job.status}`, href: '#/create' }, h('span', { class: 'dot', 'aria-hidden': 'true' }), text, h('strong', null, '보기 →')));
    }).catch(() => { /* 작업을 찾지 못하면 알리지 않는다 */ });
  }

  function draw(): void {
    count.textContent = `지금까지 만든 학습 지도 ${maps.length}개`;
    if (!maps.length) {
      // 02-3 첫 지도 없음
      body.replaceChildren(emptyState('book', '아직 만든 지도가 없어요', 'PDF 자료 하나로 첫 학습 지도를 만들어 보세요.',
        primaryButton('첫 지도 만들기 →', () => { location.hash = '#/create'; })));
      return;
    }
    const counts = {
      all: maps.length,
      active: maps.filter((m) => m.status === 'active').length,
      archived: maps.filter((m) => m.status !== 'active').length,
      favorite: maps.filter((m) => m.favorite).length,
    };
    const chip = (key: Filter, label: string) => h('button', {
      type: 'button', class: `chip${filter === key ? ' on' : ''}`, 'aria-pressed': String(filter === key),
      onclick: () => { filter = key; draw(); },
    }, `${label} ${counts[key]}`);

    const visible = maps.filter((m) =>
      (filter === 'all' || (filter === 'active' && m.status === 'active') || (filter === 'archived' && m.status !== 'active') || (filter === 'favorite' && m.favorite))
      && (!query || m.title.toLowerCase().includes(query.toLowerCase())));

    const featured = maps.find((m) => m.status === 'active');
    let list: HTMLElement;
    if (visible.length) {
      list = h('div', { class: 'card-grid' }, ...visible.map((m) => card(m, maps.indexOf(m))));
    } else if (query) {
      list = emptyState('compass', `‘${query}’ 지도를 찾지 못했어요`, '다른 이름으로 찾아보세요.', null); // 02-5
    } else if (filter === 'favorite') {
      list = emptyState('star', '즐겨찾기한 지도가 없어요', '카드의 별을 눌러 자주 여는 지도를 모아 두세요.', null); // 02-4
    } else {
      list = emptyState('flag', '이 목록에 지도가 없어요', '', null);
    }
    body.replaceChildren(
      featured && !query ? featuredCard(featured) : '',
      h('div', { class: 'list-head' },
        h('div', { class: 'row gap' },
          h('h2', { class: 'section-title' }, '모든 지도'),
          chip('all', '전체'), chip('active', '진행 중'), chip('archived', '보관함'), chip('favorite', '즐겨찾기'),
        ),
        h('span', { class: 'muted small' }, '최근 탐험순'),
      ),
      list,
    );
  }

  function featuredCard(m: MapSummary): HTMLElement {
    return h('section', { class: 'featured' },
      h('div', { class: 'featured-art' }, icon('book', 72)),
      h('div', { class: 'featured-main' },
        h('span', { class: 'tag' }, `이어서 탐험 · ${relativeTime(m.updatedAt)}`),
        h('h2', { class: 'featured-title' }, m.title),
        h('p', { class: 'muted' }, [m.fileName, `난이도 ${DIFFICULTY_LABEL[m.difficulty]}`].filter(Boolean).join(' · ')),
        h('div', { class: 'row between small' }, h('span', null, '진행도'), h('span', { class: 'accent' }, `${m.progress.completed} / ${m.progress.total} 노드 · ${m.progress.percent}%`)),
        progressBar(m.progress.percent),
      ),
      h('div', { class: 'featured-side' },
        h('p', { class: 'small muted' }, '내 상태'),
        h('p', null, hearts(m.player.hp, m.player.maxHp), ` ${m.player.hp} / ${m.player.maxHp}`),
        primaryButton('이어서 탐험 →', () => { location.hash = `#/play/${encodeURIComponent(m.mapId)}`; }, { class: 'small' }),
      ),
    );
  }

  function card(m: MapSummary, index: number): HTMLElement {
    const ended = m.status !== 'active';
    const statusText = m.status === 'completed' ? '완료' : m.status === 'ended' ? '탐험 종료' : '진행 중';
    const open = () => { location.hash = `#/play/${encodeURIComponent(m.mapId)}`; };
    const menu = h('div', { class: 'card-menu', hidden: true },
      h('button', { type: 'button', onclick: () => rename(m) }, '이름 바꾸기'),
      h('button', { type: 'button', class: 'danger', onclick: () => remove(m) }, '삭제'),
    );
    const el = h('article', {
      class: `map-card${ended ? ' ended' : ''}`,
      style: `--card:${CARD_COLORS[index % CARD_COLORS.length]};--tilt:${((index * 37) % 5) - 2}deg`,
    },
      h('div', { class: 'card-top' },
        h('button', {
          type: 'button', class: `star${m.favorite ? ' on' : ''}`, 'aria-pressed': String(m.favorite),
          'aria-label': m.favorite ? '즐겨찾기 해제' : '즐겨찾기', onclick: () => toggleFavorite(m),
        }, m.favorite ? '★' : '☆'),
        h('button', {
          type: 'button', class: 'dots', 'aria-label': `${m.title} 메뉴`, 'aria-haspopup': 'true',
          onclick: (e: Event) => { e.stopPropagation(); menu.hidden = !menu.hidden; },
        }, '•••'),
        menu,
      ),
      h('div', { class: 'card-icon' }, icon(m.status === 'completed' ? 'trophy' : CARD_ICONS[index % CARD_ICONS.length], 64)),
      h('h3', { class: 'card-title' }, m.title),
      h('div', { class: 'row between small' }, h('span', { class: 'muted' }, statusText), h('span', { class: 'accent' }, `${m.progress.percent}%`)),
      progressBar(m.progress.percent),
      h('button', { type: 'button', class: 'card-go', onclick: open }, ended ? '결과 보기 →' : '이어하기 →'),
    );
    return el;
  }

  async function toggleFavorite(m: MapSummary) {
    try {
      const updated = await api.updateMap(m.mapId, { favorite: !m.favorite });
      Object.assign(m, updated);
      draw();
    } catch (e) {
      toast((e as ApiError).message, 'error');
    }
  }

  function rename(m: MapSummary) {
    const input = h('input', { class: 'field', value: m.title, maxlength: 40, 'aria-label': '지도 이름', autofocus: true });
    const error = h('p', { class: 'field-error', role: 'alert' });
    const save = async () => {
      try {
        Object.assign(m, await api.updateMap(m.mapId, { title: input.value }));
        handle.close();
        draw();
        toast('이름을 바꿨어요.');
      } catch (e) {
        input.classList.add('invalid'); // 02-7 이름 누락
        error.textContent = (e as ApiError).message;
      }
    };
    input.addEventListener('keydown', (e) => { if (e.key === 'Enter') save(); });
    const handle = modal(h('div', { class: 'modal-body' },
      h('h2', { class: 'modal-title' }, '지도 이름 바꾸기'),
      h('label', { class: 'label' }, '지도 이름'), input, error,
      h('div', { class: 'row gap end' }, h('button', { type: 'button', class: 'btn-ghost', onclick: () => handle.close() }, '취소'), primaryButton('저장', save, { class: 'small' })),
    ), { label: '지도 이름 바꾸기' });
  }

  async function remove(m: MapSummary) {
    const ok = await confirmModal({
      title: `‘${m.title}’ 지도를 삭제할까요?`,
      body: '진행 기록과 만든 문제가 모두 지워지고 되돌릴 수 없어요. 다른 지도에서 쓰지 않는 PDF도 함께 지워요.',
      confirm: '삭제', danger: true,
    });
    if (!ok) return;
    try {
      await api.deleteMap(m.mapId);
      maps = maps.filter((x) => x.mapId !== m.mapId);
      draw();
      toast('지도를 삭제했어요.');
    } catch (e) {
      toast((e as ApiError).message, 'error');
    }
  }
}

function emptyState(art: IconName, title: string, text: string, action: HTMLElement | null): HTMLElement {
  return h('div', { class: 'empty' }, icon(art, 88), h('h2', { class: 'empty-title' }, title), text ? h('p', { class: 'muted' }, text) : '', action ?? '');
}
