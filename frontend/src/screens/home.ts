// Figma 01-A 메인. 이어서 탐험 · 새로운 지도 만들기 · 내 지도 목록.
import { api } from '../api.ts';
import { asset, h } from '../ui.ts';

export function renderHome(app: HTMLElement): void {
  const continueSlot = h('div', { class: 'home-continue-slot' });
  const page = h('main', { class: 'home' },
    h('div', { class: 'home-bg', 'aria-hidden': 'true' }),
    h('img', { class: 'home-boss', src: asset('monster-boss.png'), alt: '', 'aria-hidden': 'true' }),
    h('img', { class: 'home-pencil', src: asset('monster-pencil.png'), alt: '', 'aria-hidden': 'true' }),
    h('img', { class: 'home-cloud c1', src: asset('cloud-purple.png'), alt: '', 'aria-hidden': 'true' }),
    h('img', { class: 'home-cloud c2', src: asset('cloud-blue.png'), alt: '', 'aria-hidden': 'true' }),
    h('section', { class: 'home-menu' },
      h('h1', { class: 'home-logo' }, h('img', { src: asset('logo.svg'), alt: 'Questudy' })),
      continueSlot,
      h('a', { class: 'home-link', href: '#/create' }, '새로운 지도 만들기'),
      h('a', { class: 'home-link', href: '#/maps' }, '내 지도 목록'),
    ),
  );
  app.append(page);

  api.listMaps().then((maps) => {
    const last = maps.find((m) => m.status === 'active');
    if (!last) return;
    continueSlot.append(
      h('a', { class: 'home-continue', href: `#/play/${encodeURIComponent(last.mapId)}` },
        h('strong', null, '이어서 탐험'),
        h('small', null, `${last.title} · ${last.progress.completed} / ${last.progress.total} 노드`),
      ),
    );
  }).catch(() => { /* 서버가 꺼져 있으면 이어서 탐험만 숨긴다 */ });
}
