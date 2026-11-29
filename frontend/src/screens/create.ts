// Figma 03 지도 만들기: 1 자료 올리기 → 2 지도 설정 → 3 생성 중(팝업) → 완성(팝업).
// 오류: 03-5 자료 미선택, 03-6 업로드 실패, 03-7 필수 항목 누락, 03-9 글자 없음, 03-10 생성 실패,
//       03-11 실패 후 입력 복귀(입력값 유지), 03-12 자료가 짧아 문제가 모자람.
// 고급 설정(03-8)은 기능 명세 F1 '초기 버전은 별도 고급 설정을 제공하지 않는다'에 따라 넣지 않았다.
import { ApiError, api } from '../api.ts';
import { forgetJob, pendingJob, rememberJob } from '../pending-job.ts';
import type { Difficulty, Job, Material } from '../types.ts';
import { DIFFICULTY_LABEL, asset, h, header, modal, primaryButton, textButton, toast, type ModalHandle } from '../ui.ts';

interface Uploaded {
  files: File[];
  label: string;
  material: Material;
}

export function renderCreate(app: HTMLElement): () => void {
  let step: 1 | 2 = 1;
  let uploaded: Uploaded | null = null;
  let uploading = false;
  let title = '';
  let difficulty: Difficulty = 'normal';
  let stopPolling = false;

  const steps = h('ol', { class: 'steps' });
  const card = h('div', { class: 'create-card' });
  app.append(
    header('create'),
    h('main', { class: 'page create-page' },
      h('h1', { class: 'page-title' }, '새 지도 만들기'),
      h('p', { class: 'muted page-sub' }, '자료를 올리고 몇 가지만 정하면 학습 지도가 만들어져요.'),
      steps,
      h('div', { class: 'paper-stack' },
        h('div', { class: 'paper-under', 'aria-hidden': 'true' }),
        h('img', { class: 'tape tl', src: asset('tape.svg'), alt: '', 'aria-hidden': 'true' }),
        h('img', { class: 'tape br', src: asset('tape.svg'), alt: '', 'aria-hidden': 'true' }),
        card,
      ),
    ),
  );
  draw();
  const waiting = pendingJob();
  if (waiting) {
    drawSteps(3);
    api.job(waiting).then(follow).catch(() => { forgetJob(); drawSteps(step); });
  }
  return () => { stopPolling = true; };

  function drawSteps(current: 1 | 2 | 3) {
    const item = (n: 1 | 2 | 3, label: string) => {
      const state = n < current ? 'done' : n === current ? 'now' : 'next';
      return h('li', { class: `step ${state}`, 'aria-current': n === current ? 'step' : false },
        h('span', { class: 'step-box' }, state === 'done' ? '✓' : String(n)), h('span', null, label));
    };
    steps.replaceChildren(item(1, '자료 올리기'), h('li', { class: `step-line${current > 1 ? ' on' : ''}`, 'aria-hidden': 'true' }),
      item(2, '지도 설정'), h('li', { class: `step-line${current > 2 ? ' on' : ''}`, 'aria-hidden': 'true' }), item(3, '지도 만들기'));
  }

  function draw() {
    drawSteps(step);
    card.replaceChildren(step === 1 ? uploadStep() : settingsStep());
  }

  // ------------------------------------------------------------------ 1. 자료 올리기
  function uploadStep(): HTMLElement {
    const error = h('p', { class: 'field-error', role: 'alert' });
    const input = h('input', { type: 'file', multiple: true, disabled: uploading, accept: 'application/pdf,.pdf', class: 'visually-hidden', id: 'pdf-input' });
    const drop = h('label', { class: `dropzone${uploading ? ' busy' : ''}`, for: 'pdf-input' },
      h('span', { class: 'scissors', 'aria-hidden': 'true' }, '✂'),
      h('img', { src: asset('icon-pdf.png'), alt: '', width: 56, height: 56 }),
      h('strong', { class: 'drop-title' }, uploading ? 'PDF를 올리는 중…' : 'PDF를 여기에 끌어다 놓으세요'),
      h('span', { class: 'accent bold' }, '또는 눌러서 파일 선택'),
      h('span', { class: 'muted small' }, '최대 5개 · 파일당 10 MiB, 100쪽 이하 · 선택한 순서로 한 자료에 묶어요'),
    );
    const pick = (selection?: FileList | null) => {
      if (!selection?.length || uploading) return;
      if (selection.length > 5) { error.textContent = 'PDF는 한 번에 5개까지 올릴 수 있어요.'; return; }
      void upload(Array.from(selection));
    };
    input.addEventListener('change', () => pick(input.files));
    drop.addEventListener('dragover', (e) => { e.preventDefault(); drop.classList.add('over'); });
    drop.addEventListener('dragleave', () => drop.classList.remove('over'));
    drop.addEventListener('drop', (e) => { e.preventDefault(); drop.classList.remove('over'); pick(e.dataTransfer?.files); });

    const side = h('aside', { class: 'upload-side' },
      h('h3', { class: 'label' }, '올린 자료'),
      uploaded
        ? h('div', { class: 'file-chip' },
          h('img', { src: asset('icon-pdf.png'), alt: '', width: 28, height: 28 }),
          h('div', null, ...uploaded.files.map((file) => h('strong', { class: 'block' }, file.name)), h('span', { class: 'muted small block' }, `총 ${uploaded.material.page_count}쪽`)),
          h('button', { type: 'button', class: 'chip-x', 'aria-label': '올린 자료 빼기', onclick: () => { uploaded = null; draw(); } }, '×'))
        : h('p', { class: 'muted small' }, '아직 올린 자료가 없어요.'),
      h('div', { class: 'hint-box' }, h('strong', null, '이런 자료가 좋아요'), h('p', { class: 'small muted' }, '글자를 선택할 수 있는 강의 자료, 교재 PDF가 문제 만들기에 좋아요.')),
    );
    return h('div', null,
      h('div', { class: 'upload-grid' }, h('div', null, drop, input, error), side),
      h('div', { class: 'card-foot' },
        textButton('취소', () => { location.hash = '#/maps'; }),
        primaryButton('지도 설정 →', () => {
          if (uploading) return;
          if (!uploaded) { error.textContent = '먼저 PDF 자료를 올려 주세요.'; drop.classList.add('invalid'); return; } // 03-5
          step = 2;
          draw();
        }),
      ),
      import.meta.env.DEV ? h('p', { class: 'dev-note' }, '개발용: ', h('button', { type: 'button', class: 'link', onclick: createSample }, '샘플 문제(운영체제 24문제)로 바로 만들기')) : '',
    );
  }

  async function upload(files: File[]) {
    uploading = true;
    draw();
    try {
      const material = await api.uploadMaterial(files);
      const label = files.length === 1 ? files[0].name : `${files[0].name.slice(0, 220)} 외 ${files.length - 1}개`;
      uploaded = { files, material, label };
      if (!title) title = label.replace(/\.pdf$/i, '').slice(0, 40);
      uploading = false;
      draw();
    } catch (e) {
      uploading = false;
      draw();
      // 03-6 업로드 실패: 백엔드가 준 사유(형식·용량·쪽수·손상)를 그대로 보여 준다
      const box = card.querySelector('.field-error');
      if (box) box.textContent = (e as ApiError).message;
      card.querySelector('.dropzone')?.classList.add('invalid');
    }
  }

  // ------------------------------------------------------------------ 2. 지도 설정
  function settingsStep(): HTMLElement {
    const u = uploaded!;
    const titleError = h('p', { class: 'field-error', role: 'alert' });
    const titleInput = h('input', {
      class: 'field', value: title, maxlength: 40, id: 'map-title', placeholder: '예: 데이터베이스 3장',
      oninput: (e: Event) => { title = (e.target as HTMLInputElement).value; titleInput.classList.remove('invalid'); titleError.textContent = ''; },
    });
    const pills = h('div', { class: 'pills', role: 'radiogroup', 'aria-label': '난이도' },
      ...(['easy', 'normal', 'hard'] as Difficulty[]).map((d) => h('button', {
        type: 'button', role: 'radio', 'aria-checked': String(d === difficulty), class: `pill${d === difficulty ? ' on' : ''}`,
        onclick: () => { difficulty = d; draw(); },
      }, DIFFICULTY_LABEL[d])),
    );
    return h('div', { class: 'settings' },
      h('div', { class: 'file-chip soft' },
        h('img', { src: asset('icon-pdf.png'), alt: '', width: 28, height: 28 }),
        h('strong', null, `${u.label} · ${u.material.page_count}쪽`),
        h('button', { type: 'button', class: 'link bold', onclick: () => { step = 1; draw(); } }, '바꾸기'),
      ),
      h('div', { class: 'field-group' }, h('label', { class: 'label', for: 'map-title' }, '지도 이름'), titleInput, titleError),
      h('div', { class: 'field-group' },
        h('span', { class: 'label' }, '난이도'), pills,
        h('p', { class: 'muted small' }, '모든 문제가 이 난이도로 만들어져요.'),
      ),
      h('div', { class: 'card-foot' },
        textButton('← 이전', () => { step = 1; draw(); }),
        primaryButton('지도 만들기 →', () => {
          if (!title.trim()) { // 03-7 필수 항목 누락
            titleInput.classList.add('invalid');
            titleError.textContent = '지도 이름을 입력해 주세요.';
            titleInput.focus();
            return;
          }
          generate();
        }),
      ),
    );
  }

  // ------------------------------------------------------------------ 3. 생성
  async function generate() {
    const u = uploaded!;
    drawSteps(3);
    let job: Job;
    try {
      job = await api.startGeneration({ material_id: u.material.material_id, title: title.trim(), difficulty, file_name: u.label });
    } catch (e) {
      drawSteps(2);
      const err = e as ApiError;
      if (err.code === 'auth_required') return loginPopup();
      if (err.code === 'no_text') return failurePopup('PDF에서 글자를 찾지 못했어요', '문제로 만들 글자가 없어요. 글자를 선택할 수 있는 PDF를 올려 주세요. 스캔한 PDF는 아직 지원하지 않아요.', '다른 PDF 올리기', () => { uploaded = null; step = 1; draw(); }); // 03-9
      return failurePopup('지도를 만들지 못했어요', err.message, '다시 시도', generate);
    }
    rememberJob(job.job_id);
    await follow(job);
  }

  /** 생성 작업을 끝날 때까지 지켜본다. 화면을 떠났다 돌아와도 저장된 작업 ID로 다시 부른다. */
  async function follow(job: Job) {
    const retry = uploaded ? generate : () => { step = 1; draw(); };
    const progress = progressPopup();
    progress.update(job);
    while (!stopPolling && job.status === 'running') {
      await new Promise((r) => setTimeout(r, 1200));
      if (stopPolling) return;
      try {
        job = await api.job(job.job_id);
      } catch (e) {
        progress.handle.close();
        forgetJob();
        drawSteps(2);
        return failurePopup('지도를 만들지 못했어요', (e as ApiError).message, '다시 시도', retry);
      }
      progress.update(job);
    }
    if (stopPolling) return;
    progress.handle.close();
    forgetJob();
    if (job.status === 'done') return donePopup(job.map_id!, job.title);
    drawSteps(2);
    if (job.error?.code === 'insufficient_material') { // 03-12
      return failurePopup('자료가 짧아 문제가 모자라요', `${job.error.message} 내용이 더 많은 PDF를 올려 주세요.`, 'PDF 바꾸기', () => { uploaded = null; step = 1; draw(); });
    }
    return failurePopup('지도를 만들지 못했어요', job.error?.message ?? '', uploaded ? '다시 시도' : 'PDF 다시 올리기', retry, job.error?.detail); // 03-10 → 03-11
  }

  function progressPopup(): { handle: ModalHandle; update(job: Job): void } {
    const rows = [
      { key: 'scope', label: '자료 읽기' },
      { key: 'questions', label: '문제 만들기' },
      { key: 'map', label: '지도 그리기' },
    ];
    const list = h('ul', { class: 'stage-list' });
    const order = ['reading', 'scope', 'questions', 'map', 'done'];
    const update = (job: Job) => {
      const at = order.indexOf(job.stage);
      list.replaceChildren(...rows.map((r) => {
        const idx = order.indexOf(r.key);
        const state = at > idx ? 'done' : at === idx ? 'now' : 'next';
        const extra = r.key === 'questions' && job.question_count
          ? (state === 'now' ? ` · ${job.questions_done ?? 0} / ${job.question_count}` : ` · ${job.question_count}문제`) : '';
        return h('li', { class: `stage ${state}` }, h('span', { class: 'dot', 'aria-hidden': 'true' }), `${r.label}${extra}`);
      }));
    };
    update({ stage: 'scope' } as Job);
    const handle = modal(h('div', { class: 'modal-body center' },
      h('div', { class: 'drawing-art', 'aria-hidden': 'true' }, h('span', { class: 'pencil-run' }, '✎')),
      h('h2', { class: 'modal-title' }, '지도를 그리고 있어요'),
      h('p', { class: 'muted' }, '완성되면 바로 탐험을 시작할 수 있어요. 자료 분량에 따라 몇 분 걸릴 수 있어요.'),
      list,
      h('p', { class: 'small muted' }, '다른 화면으로 가도 서버에서 계속 만들어요. 지도 만들기로 돌아오면 이어서 보여 줘요.'),
      textButton('기다리는 동안 내 지도 보기', () => { location.hash = '#/maps'; }),
    ), { dismissible: false, label: '지도를 그리고 있어요' });
    return { handle, update };
  }

  function donePopup(mapId: string, name = title.trim()) {
    const go = () => { location.hash = `#/play/${encodeURIComponent(mapId)}`; };
    modal(h('div', { class: 'modal-body center' },
      h('span', { class: 'stage-clear' }, 'MAP READY'),
      h('h2', { class: 'modal-title' }, '지도가 완성됐어요!'),
      h('p', { class: 'muted' }, `‘${name}’ 지도가 내 지도에 저장됐어요.`),
      primaryButton('탐험 시작 →', go, { autofocus: true }),
      textButton('내 지도로', () => { location.hash = '#/maps'; }),
    ), { dismissible: false, label: '지도가 완성됐어요' });
  }

  function failurePopup(heading: string, message: string, action: string, onAction: () => void, detail?: string) {
    const handle = modal(h('div', { class: 'modal-body center' },
      h('div', { class: 'fail-mark', 'aria-hidden': 'true' }, '!'),
      h('h2', { class: 'modal-title' }, heading),
      h('p', { class: 'muted' }, message),
      detail ? h('details', { class: 'fail-detail' }, h('summary', null, '자세한 원인'), h('code', null, detail)) : '',
      h('p', { class: 'small muted' }, '입력한 지도 이름과 난이도는 그대로 남아 있어요.'),
      h('div', { class: 'row gap center' },
        h('button', { type: 'button', class: 'btn-ghost', onclick: () => handle.close() }, '닫기'),
        primaryButton(action, () => { handle.close(); onAction(); }, { class: 'small' }),
      ),
    ), { label: heading });
  }

  function loginPopup() {
    const status = h('p', { class: 'small muted', role: 'status' });
    const button = primaryButton('ChatGPT로 로그인', async () => {
      button.disabled = true;
      status.textContent = '새로 열린 브라우저 창에서 로그인해 주세요… (최대 3분)';
      try {
        await api.login();
        handle.close();
        toast('로그인했어요. 지도를 만들게요.');
        generate();
      } catch (e) {
        button.disabled = false;
        status.textContent = (e as ApiError).message;
      }
    }, { class: 'small' });
    const handle = modal(h('div', { class: 'modal-body center' },
      h('h2', { class: 'modal-title' }, 'AI로 문제를 만들려면 로그인이 필요해요'),
      h('p', { class: 'muted' }, 'PDF에서 뽑은 글자가 OpenAI로 보내져 문제를 만들어요. 로그인은 이 컴퓨터의 .local/auth 폴더에 저장되어 서버를 다시 켜도 유지돼요.'),
      button, status,
    ), { label: '로그인 필요' });
  }

  async function createSample() {
    try {
      const { mapId } = await api.createSample({ title: title.trim() || '운영체제 샘플', difficulty });
      location.hash = `#/play/${encodeURIComponent(mapId)}`;
    } catch (e) {
      toast((e as ApiError).message, 'error');
    }
  }
}
