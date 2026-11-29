// 화면 공통 도구: DOM 만들기, 헤더, 팝업, 알림, 라벨.
import type { Difficulty } from './types.ts';

type Child = Node | string | number | false | null | undefined;
type Attrs = Record<string, unknown> & { class?: string; style?: string };

/** 작은 DOM 생성기. on으로 시작하는 속성은 이벤트, 나머지는 속성으로 넣는다. */
export function h<K extends keyof HTMLElementTagNameMap>(tag: K, attrs: Attrs | null = null, ...children: Child[]): HTMLElementTagNameMap[K] {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs ?? {})) {
    if (value === false || value === null || value === undefined) continue;
    if (key.startsWith('on') && typeof value === 'function') {
      el.addEventListener(key.slice(2).toLowerCase(), value as EventListener);
    } else if (key === 'dataset') {
      Object.assign(el.dataset, value);
    } else if (value === true) {
      el.setAttribute(key, '');
    } else {
      el.setAttribute(key, String(value));
    }
  }
  append(el, children);
  return el;
}

export function append(el: Element, children: Child[]): void {
  for (const child of children) {
    if (child === false || child === null || child === undefined) continue;
    el.append(child instanceof Node ? child : String(child));
  }
}

export const asset = (name: string) => `/assets/${name}`;

export const DIFFICULTY_LABEL: Record<Difficulty, string> = { easy: '쉬움', normal: '보통', hard: '어려움' };

/** 몬스터 그림. 엔진 content.py의 ENEMY_KINDS와 같은 키를 쓴다. 예전 지도의 다른 키는 순서대로 대체한다. */
export const MONSTERS: Record<string, { name: string; image: string }> = {
  book: { name: '책 괴물', image: 'monster-book.png' },
  pencil: { name: '연필 벌레', image: 'monster-pencil.png' },
  bat: { name: '종이 박쥐', image: 'monster-bat.png' },
};
export function monster(kind: string, slot = 0) {
  return MONSTERS[kind] ?? Object.values(MONSTERS)[slot % 3];
}

/** icon-sheet.png (4×2 칸)의 아이콘. */
const ICONS = ['book', 'star', 'compass', 'flag', 'puzzle', 'trophy', 'fire', 'heart'] as const;
export type IconName = (typeof ICONS)[number];
export function icon(name: IconName, size = 48, extra = ''): HTMLElement {
  const i = ICONS.indexOf(name);
  const el = h('span', { class: `sprite ${extra}`, 'aria-hidden': 'true' });
  el.style.setProperty('--size', `${size}px`);
  el.style.setProperty('--col', String(i % 4));
  el.style.setProperty('--row', String(Math.floor(i / 4)));
  return el;
}

/** Figma '컴포넌트 / 헤더'. 메뉴는 내 지도 · 지도 만들기. */
export function header(active: 'maps' | 'create' | 'settings' | null): HTMLElement {
  const link = (href: string, label: string, key: string) =>
    h('a', { href, class: `nav-link${active === key ? ' active' : ''}` }, label, h('span', { class: 'nav-tape' }));
  return h('header', { class: 'site-header' },
    h('a', { href: '#/', class: 'logo', 'aria-label': 'Questudy 메인' }, h('img', { src: asset('logo.svg'), alt: 'Questudy', width: 174, height: 40 })),
    h('nav', { class: 'nav' }, link('#/maps', '내 지도', 'maps'), link('#/create', '지도 만들기', 'create'), link('#/settings', '설정', 'settings')),
  );
}

/** 초록 종이 버튼 (Figma '색종이 / Button skin / primary'). */
export function primaryButton(label: string, onClick: () => void, attrs: Attrs = {}): HTMLButtonElement {
  const { class: extra = '', ...rest } = attrs;
  return h('button', { type: 'button', ...rest, class: `btn-paper ${extra}`, onclick: onClick }, label);
}

export function yellowButton(label: string, onClick: () => void, attrs: Attrs = {}): HTMLButtonElement {
  const { class: extra = '', ...rest } = attrs;
  return h('button', { type: 'button', ...rest, class: `btn-yellow ${extra}`, onclick: onClick }, label);
}

export function textButton(label: string, onClick: () => void, attrs: Attrs = {}): HTMLButtonElement {
  const { class: extra = '', ...rest } = attrs;
  return h('button', { type: 'button', ...rest, class: `btn-text ${extra}`, onclick: onClick }, label);
}

export interface ModalHandle {
  close(): void;
  root: HTMLElement;
}

/** 종이 팝업. 배경을 누르거나 Esc를 누르면 닫는다(dismissible일 때). */
export function modal(content: Node, opts: { dismissible?: boolean; wide?: boolean; label?: string; onClose?: () => void } = {}): ModalHandle {
  const { dismissible = true } = opts;
  const card = h('div', { class: `modal-card${opts.wide ? ' wide' : ''}`, role: 'dialog', 'aria-modal': 'true', 'aria-label': opts.label ?? '' },
    h('span', { class: 'tape-top', 'aria-hidden': 'true' }),
    content,
  );
  const root = h('div', { class: 'modal-backdrop' }, h('div', { class: 'modal-wrap' }, h('div', { class: 'modal-under', 'aria-hidden': 'true' }), card));
  const close = () => {
    root.remove();
    document.removeEventListener('keydown', onKey);
    opts.onClose?.();
  };
  const onKey = (e: KeyboardEvent) => {
    if (e.key === 'Escape' && dismissible) close();
  };
  if (dismissible) {
    root.addEventListener('click', (e) => {
      if (e.target === root) close();
    });
    card.prepend(h('button', { type: 'button', class: 'modal-x', 'aria-label': '닫기', onclick: close }, '×'));
  }
  document.addEventListener('keydown', onKey);
  document.body.append(root);
  queueMicrotask(() => card.querySelector<HTMLElement>('[autofocus], button:not(.modal-x), input')?.focus());
  return { close, root };
}

export function confirmModal(opts: { title: string; body: string; confirm: string; danger?: boolean }): Promise<boolean> {
  return new Promise((resolve) => {
    let answered = false;
    const done = (value: boolean) => {
      answered = true;
      handle.close();
      resolve(value);
    };
    const handle = modal(
      h('div', { class: 'modal-body center' },
        h('h2', { class: 'modal-title' }, opts.title),
        h('p', { class: 'muted' }, opts.body),
        h('div', { class: 'row gap center' },
          h('button', { type: 'button', class: 'btn-ghost', onclick: () => done(false) }, '취소'),
          h('button', { type: 'button', class: opts.danger ? 'btn-danger' : 'btn-paper', onclick: () => done(true) }, opts.confirm),
        ),
      ),
      { onClose: () => !answered && resolve(false), label: opts.title },
    );
  });
}

let toastTimer = 0;
export function toast(message: string, kind: 'info' | 'error' = 'info'): void {
  document.querySelector('.toast')?.remove();
  const el = h('div', { class: `toast ${kind}`, role: kind === 'error' ? 'alert' : 'status' }, message);
  document.body.append(el);
  clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => el.remove(), 3200);
}

export function relativeTime(seconds: number): string {
  const diff = Math.max(0, Date.now() / 1000 - seconds);
  if (diff < 60) return '방금 전';
  if (diff < 3600) return `${Math.floor(diff / 60)}분 전`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}시간 전`;
  return `${Math.floor(diff / 86400)}일 전`;
}

export function hearts(hp: number, maxHp: number): HTMLElement {
  const row = h('span', { class: 'hearts', 'aria-label': `HP ${hp} / ${maxHp}` });
  for (let i = 0; i < maxHp; i++) row.append(h('span', { class: `heart${i < hp ? '' : ' off'}`, 'aria-hidden': 'true' }, '♥'));
  return row;
}

export function progressBar(percent: number): HTMLElement {
  const bar = h('div', { class: 'progress', role: 'progressbar', 'aria-valuemin': 0, 'aria-valuemax': 100, 'aria-valuenow': Math.round(percent) });
  bar.append(h('div', { class: 'progress-fill', style: `width:${Math.min(100, Math.max(0, percent))}%` }));
  return bar;
}
