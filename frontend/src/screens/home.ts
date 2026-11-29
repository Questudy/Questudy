// Figma 01-A 메인 · 아침. 1440×1024 장면을 창 크기에 맞춰 늘리고 줄인다.
// 창이 더 넓으면 가로에 맞추고 아래(언덕)를 자르며, 더 좁으면 세로에 맞추고 오른쪽을 자른다(메뉴는 왼쪽이라 항상 보인다).
// 메뉴 항목에 마우스를 올리거나 방향키·Tab으로 고르면 노란 종이 테이프가 뒤에 붙는다(컴포넌트 / 타이틀 메뉴 항목).
import { api } from '../api.ts';
import { asset, h } from '../ui.ts';

const SCENE_W = 1440;
const SCENE_H = 1024;

export function renderHome(app: HTMLElement): () => void {
  const menu = h('nav', { class: 'title-menu', 'aria-label': '메인 메뉴' });
  const item = (label: string, href: string, meta?: string) =>
    h('a', { class: 'title-item', href },
      h('img', { class: 'title-tape', src: asset('home/menu-tape.svg'), alt: '', 'aria-hidden': 'true' }),
      h('span', { class: 'title-label' }, label),
      meta ? h('span', { class: 'title-meta' }, meta) : '',
    );
  const drawMenu = (continueItem?: HTMLElement) => {
    menu.replaceChildren(
      ...(continueItem ? [continueItem] : []),
      item('새로운 지도 만들기', '#/create'),
      item('내 지도 목록', '#/maps'),
      item('설정', '#/settings'),
    );
    select(menu.querySelector('.title-item'));
  };
  const select = (el: Element | null) => {
    menu.querySelectorAll('.title-item').forEach((x) => x.classList.toggle('selected', x === el));
  };
  menu.addEventListener('mouseover', (e) => select((e.target as Element).closest('.title-item')));
  menu.addEventListener('focusin', (e) => select((e.target as Element).closest('.title-item')));
  menu.addEventListener('keydown', (e) => {
    const items = [...menu.querySelectorAll<HTMLElement>('.title-item')];
    const at = items.indexOf(document.activeElement as HTMLElement);
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const next = items[(Math.max(at, 0) + (e.key === 'ArrowDown' ? 1 : items.length - 1)) % items.length];
      next.focus();
    }
  });
  drawMenu();

  const scene = h('div', { class: 'title-scene' },
    h('div', { class: 'scene-sky', 'aria-hidden': 'true' }),
    h('img', { class: 'scene-hills', src: asset('home/hills.svg'), alt: '', 'aria-hidden': 'true' }),
    h('img', { class: 'scene-cloud-purple', src: asset('cloud-purple.png'), alt: '', 'aria-hidden': 'true' }),
    h('div', { class: 'scene-paper', 'aria-hidden': 'true' }),
    h('h1', { class: 'scene-logo' }, h('img', { src: asset('home/logo-title.svg'), alt: 'Questudy' })),
    h('img', { class: 'scene-cloud-big', src: asset('cloud-blue.png'), alt: '', 'aria-hidden': 'true' }),
    h('img', { class: 'scene-cloud-small', src: asset('cloud-small.png'), alt: '', 'aria-hidden': 'true' }),
    h('img', { class: 'scene-boss', src: asset('monster-boss.png'), alt: '', 'aria-hidden': 'true' }),
    collage('scene-books', BOOKS),
    h('img', { class: 'scene-pencil', src: asset('monster-pencil.png'), alt: '', 'aria-hidden': 'true' }),
    collage('scene-signpost', SIGNPOST),
    menu,
  );
  const page = h('main', { class: 'title-screen' }, scene);
  app.append(page);

  const fit = () => {
    const scale = Math.max(page.clientWidth / SCENE_W, page.clientHeight / SCENE_H);
    scene.style.transform = `scale(${scale})`;
  };
  const observer = new ResizeObserver(fit);
  observer.observe(page);
  fit();

  api.listMaps().then((maps) => {
    const last = maps.find((m) => m.status === 'active');
    if (!last) return;
    drawMenu(item('이어서 탐험', `#/play/${encodeURIComponent(last.mapId)}`,
      `${last.title} · ${last.progress.completed} / ${last.progress.total} 지역`));
  }).catch(() => { /* 서버가 꺼져 있으면 이어서 탐험만 숨긴다 */ });

  return () => observer.disconnect();
}

/**
 * 종이 조각 그림: Figma 컴포넌트의 조각을 같은 자리(inset %: 위 오른쪽 아래 왼쪽)에 겹쳐 놓는다.
 * pad는 그림자·종이 결이 상자 밖으로 나오는 만큼(inset %), rotate는 조각을 돌린 각도다.
 */
interface Piece { src: string; box: [number, number, number, number]; pad?: [number, number, number, number]; rotate?: number }

function collage(className: string, pieces: Piece[]): HTMLElement {
  const root = h('div', { class: `collage ${className}`, 'aria-hidden': 'true' });
  for (const piece of pieces) {
    const [t, r, b, l] = piece.box;
    const img = h('img', { src: asset(`home/parts/${piece.src}`), alt: '' });
    if (piece.pad) {
      const [pt, pr, pb, pl] = piece.pad;
      img.style.inset = `${pt}% ${pr}% ${pb}% ${pl}%`;
    }
    const slot = h('span', { class: 'piece', style: `inset:${t}% ${r}% ${b}% ${l}%${piece.rotate ? `;rotate:${piece.rotate}deg` : ''}` }, img);
    root.append(slot);
  }
  return root;
}

// 컴포넌트 '장면 / 표지판' (150×140): 위 판은 정상(대장) 방향, 아래 판은 출발 방향
const SIGNPOST: Piece[] = [
  { src: 'sign-post-shade.png', box: [4.29, 45.33, 5.71, 48.67] },
  { src: 'sign-post-light.png', box: [4.29, 51.33, 5.71, 43.33] },
  { src: 'sign-top-edge.png', box: [11.43, 8, 64.29, 6.67] },
  { src: 'sign-top.png', box: [8.57, 9.33, 67.14, 5.33], pad: [-2.94, -3.13, -14.71, -1.56] },
  { src: 'sign-top-grain.svg', box: [15, 25.33, 72.86, 12], pad: [-3.82, -0.69, -3.82, -0.69] },
  { src: 'sign-bottom-edge.png', box: [45.71, 4.67, 31.43, 9.33] },
  { src: 'sign-bottom.png', box: [42.86, 6, 34.29, 8], pad: [-3.13, -3.1, -15.63, -1.55] },
  { src: 'sign-bottom-grain.svg', box: [48.57, 12, 39.29, 26.67], pad: [-3.82, -0.71, -3.82, -0.71] },
  { src: 'sign-nail-top.svg', box: [19.14, 49.2, 77.71, 47.87] },
  { src: 'sign-nail-bottom.svg', box: [53.43, 47.87, 43.43, 49.2] },
  { src: 'sign-grass-back.svg', box: [74.29, 34.67, 4.29, 33.33] },
  { src: 'sign-grass-front.svg', box: [83.57, 42.67, 4.29, 41.33] },
];

// 컴포넌트 '장면 / 쌓아둔 책' (110×97): 크기·색이 다른 책 다섯 권을 엇갈려 쌓음
const BOOKS: Piece[] = [
  { src: 'books-shadow.svg', box: [91.33, 2.35, 0.67, 3.53] },
  { src: 'book1-cover.png', box: [74.67, 4.71, 5.33, 5.88] },
  { src: 'book1-shade.svg', box: [91.33, 4.71, 5.33, 5.88] },
  { src: 'book1-band.svg', box: [74.67, 11.76, 5.33, 12.94] },
  { src: 'book-label.svg', box: [81.33, 36.47, 12, 37.65] },
  { src: 'book2-cover.png', box: [56.22, 11.58, 24.22, 12.75], rotate: -1.5 },
  { src: 'book2-paper.png', box: [58.85, 10.46, 26.99, 16.34], rotate: -1.5 },
  { src: 'book2-grain.svg', box: [62.32, 12.89, 30.42, 17.6], rotate: -1.5, pad: [-7.69, -0.51, -7.69, -0.51] },
  { src: 'bookmark.svg', box: [69.33, 20, 16, 75.29] },
  { src: 'book3-cover.png', box: [35.99, 13.63, 39.99, 17.16], rotate: -4 },
  { src: 'book3-shade.svg', box: [51.29, 13.63, 39.99, 18.1], rotate: -4 },
  { src: 'book3-band.svg', box: [36.55, 20.67, 40.55, 24.2], rotate: -4 },
  { src: 'book-label.svg', box: [43.65, 35.12, 47.65, 38.65], rotate: -4 },
  { src: 'book4-cover.png', box: [22.44, 20.87, 59.77, 25.58], rotate: 3 },
  { src: 'book4-paper.png', box: [25.31, 19.82, 62.37, 29.23], rotate: 3 },
  { src: 'book4-grain.svg', box: [27.85, 22.29, 64.97, 30.52], rotate: 3, pad: [-9.09, -0.75, -9.09, -0.75] },
  { src: 'book5-cover.png', box: [9.93, 28.04, 75.26, 33.92], rotate: -2 },
  { src: 'book5-shade.svg', box: [19.92, 28.04, 75.26, 34.23], rotate: -2 },
  { src: 'book5-band.svg', box: [10.21, 35.1, 75.54, 40.98], rotate: -2 },
  { src: 'book-label.svg', box: [13.49, 34.02, 78.82, 39.91], rotate: -2 },
];
