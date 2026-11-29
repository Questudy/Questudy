// Figma 08-1 설정 중 지금 동작하는 항목만 둔다.
// - AI 문제 만들기: ChatGPT 로그인 상태, 로그인·로그아웃, 문제를 만들 모델 (백엔드 /api/auth/*)
// - 화면: 움직임 줄이기, 전투: 문제 글자 크기 (이 브라우저에만 저장)
// 소리(음원 없음)·밤 테마(시안 없음)·'틀리면 해설 바로 보기'(기능 명세 F4: 정답은 맞힌 뒤 공개)는 넣지 않았다.
import { ApiError, api } from '../api.ts';
import { asset, h, header, primaryButton, toast } from '../ui.ts';

const PREFS_KEY = 'questudy.prefs';

export interface Prefs {
  reduceMotion: boolean;
  largeText: boolean;
}

export function loadPrefs(): Prefs {
  try {
    return { reduceMotion: false, largeText: false, ...JSON.parse(localStorage.getItem(PREFS_KEY) ?? '{}') };
  } catch {
    return { reduceMotion: false, largeText: false };
  }
}

/** 저장된 화면 설정을 문서에 적용한다. 앱을 열 때와 설정을 바꿀 때 부른다. */
export function applyPrefs(prefs: Prefs = loadPrefs()): void {
  document.documentElement.classList.toggle('reduce-motion', prefs.reduceMotion);
  document.documentElement.classList.toggle('large-text', prefs.largeText);
}

function savePrefs(prefs: Prefs): void {
  localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
  applyPrefs(prefs);
}

export function renderSettings(app: HTMLElement): void {
  const prefs = loadPrefs();
  const ai = h('div', { class: 'settings-rows' }, h('p', { class: 'muted small' }, '불러오는 중…'));

  const toggle = (on: boolean, label: string, change: (v: boolean) => void) => {
    const button = h('button', {
      type: 'button', role: 'switch', 'aria-checked': String(on), 'aria-label': label, class: `switch${on ? ' on' : ''}`,
      onclick: () => {
        const next = button.getAttribute('aria-checked') !== 'true';
        button.setAttribute('aria-checked', String(next));
        button.classList.toggle('on', next);
        change(next);
      },
    }, h('span', { class: 'knob' }));
    return button;
  };
  const pills = (options: [string, boolean][], change: (index: number) => void) => {
    const group = h('div', { class: 'pills', role: 'radiogroup' });
    const draw = (active: number) => group.replaceChildren(...options.map(([label], i) => h('button', {
      type: 'button', role: 'radio', 'aria-checked': String(i === active), class: `pill small${i === active ? ' on' : ''}`,
      onclick: () => { change(i); draw(i); },
    }, label)));
    draw(options.findIndex(([, on]) => on));
    return group;
  };
  const row = (title: string, desc: string, control: Node) =>
    h('div', { class: 'setting-row' }, h('div', null, h('strong', null, title), desc ? h('p', { class: 'muted small' }, desc) : ''), control);

  app.append(
    header('settings'),
    h('main', { class: 'page settings-page' },
      h('h1', { class: 'page-title' }, '설정'),
      h('p', { class: 'muted page-sub' }, 'AI 연결과 화면을 내게 맞게 바꿀 수 있어요.'),
      h('div', { class: 'paper-stack' },
        h('div', { class: 'paper-under', 'aria-hidden': 'true' }),
        h('img', { class: 'tape tl', src: asset('tape.svg'), alt: '', 'aria-hidden': 'true' }),
        h('section', { class: 'create-card settings-card' },
          h('h2', { class: 'setting-group' }, 'AI 문제 만들기'),
          ai,
          h('h2', { class: 'setting-group' }, '화면'),
          row('움직임 줄이기', '구름이 걷히는 효과, 몬스터 흔들림 같은 움직임을 멈춰요.',
            toggle(prefs.reduceMotion, '움직임 줄이기', (v) => { prefs.reduceMotion = v; savePrefs(prefs); })),
          h('h2', { class: 'setting-group' }, '전투'),
          row('문제 글자 크기', '', pills([['보통', !prefs.largeText], ['크게', prefs.largeText]], (i) => { prefs.largeText = i === 1; savePrefs(prefs); })),
          h('h2', { class: 'setting-group' }, '정보'),
          row('저장 위치', '지도·진행 기록·올린 PDF는 이 컴퓨터의 .local 폴더에만 저장돼요. 다른 기기와 동기화하지 않아요.', h('span', { class: 'muted small' }, 'Questudy 0.1.0')),
        ),
      ),
    ),
  );
  drawAi();

  async function drawAi() {
    let status: Awaited<ReturnType<typeof api.authStatus>>;
    try {
      status = await api.authStatus();
    } catch (e) {
      ai.replaceChildren(h('p', { class: 'field-error' }, (e as ApiError).message));
      return;
    }
    if (!status.authenticated) {
      const note = h('p', { class: 'muted small', role: 'status' });
      const login = primaryButton('ChatGPT로 로그인', async () => {
        login.disabled = true;
        note.textContent = '새로 열린 브라우저 창에서 로그인해 주세요… (최대 3분)';
        try {
          await api.login();
          toast('로그인했어요.');
          drawAi();
        } catch (e) {
          login.disabled = false;
          note.textContent = (e as ApiError).message;
        }
      }, { class: 'small' });
      ai.replaceChildren(row('ChatGPT 로그인', 'PDF로 문제를 만들 때 필요해요. 로그인하면 이 컴퓨터에 저장되어 서버를 다시 켜도 유지돼요.', login), note);
      return;
    }
    const select = h('select', { class: 'field select', 'aria-label': '문제를 만들 모델' },
      ...(status.models ?? []).map((m) => h('option', { value: m, selected: m === status.model }, m)));
    select.addEventListener('change', async () => {
      try {
        await api.chooseModel(select.value);
        toast(`이제 ${select.value} 모델로 문제를 만들어요.`);
      } catch (e) {
        toast((e as ApiError).message, 'error');
      }
    });
    ai.replaceChildren(
      row('ChatGPT 로그인', '로그인되어 있어요. PDF의 글자가 OpenAI로 보내져 문제를 만들어요.',
        h('button', { type: 'button', class: 'btn-ghost small', onclick: async () => { await api.logout(); toast('로그아웃했어요.'); drawAi(); } }, '로그아웃')),
      row('문제를 만들 모델', '빠른 모델일수록 지도가 빨리 만들어지지만 문제 품질은 모델마다 달라요.', select),
    );
  }
}
