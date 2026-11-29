export interface QuestionRecord {
  question: string;
  answer: string;
  explanation: string;
  wrongAttempts: number;
  solved: boolean;
}

const escapeText = (text: string) => text.replace(/[&<>"']/g, char => ({
  '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
}[char]!));

export function explorationResultMarkup(
  records: QuestionRecord[], elapsedMs: number, passed: number, preview: boolean,
) {
  const first = records.filter(record => record.solved && record.wrongAttempts === 0).length;
  const retried = records.filter(record => record.solved && record.wrongAttempts > 0).length;
  const unresolved = records.filter(record => !record.solved).length;
  const review = records.filter(record => record.wrongAttempts > 0);
  const seconds = Math.floor(elapsedMs / 1000);
  const duration = seconds < 60 ? `${seconds}초` : `${Math.floor(seconds / 60)}분`;
  return `
    <button type="button" class="exploration-result-close" aria-label="탐험 결과 닫기" data-close-result>×</button>
    <span class="clear-trophy" aria-hidden="true">🏆</span>
    <span class="clear-sticker">STAGE CLEAR</span>
    <h2 id="exploration-result-title">탐험 완료!</h2>
    <p class="exploration-result-subtitle">데이터베이스 3장 · 기록된 문제 ${records.length}개${preview ? ' · 디버그 미리보기' : ''}</p>
    <dl class="exploration-metrics">
      <div><span aria-hidden="true">🏆</span><dd>100%</dd><dt>진행도</dt></div>
      <div><span aria-hidden="true">🧩</span><dd>${records.length ? `${first} / ${records.length}` : '—'}</dd><dt>첫 시도 정답</dt></div>
      <div><span aria-hidden="true">◷</span><dd>${duration}</dd><dt>소요 시간</dt></div>
    </dl>
    <p class="exploration-tally">재시도 후 정답 ${retried} · PASS 노드 ${passed} · 미해결 ${unresolved}</p>
    <section class="exploration-review" aria-label="다시 볼 문제">
      <h3>다시 볼 문제 <b>${review.length}개</b></h3>
      <div class="exploration-review-list">
        ${review.length ? review.map((record, index) => `
          <details>
            <summary><span class="review-index">${index + 1}</span><span>${escapeText(record.question)}</span><b>해설 보기</b></summary>
            <p><strong>정답 · ${escapeText(record.answer)}</strong><br>${escapeText(record.explanation)}</p>
          </details>`).join('') : '<p>다시 볼 문제 기록이 없어요.</p>'}
      </div>
    </section>
    <footer class="exploration-result-actions">
      ${preview ? '' : '<button type="button" class="battle-button" id="restart-exploration">↻ 다시 탐험하기</button>'}
      <button type="button" class="battle-button" data-close-result>내 지도로</button>
    </footer>`;
}
