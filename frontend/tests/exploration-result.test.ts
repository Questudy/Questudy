import test from 'node:test';
import assert from 'node:assert/strict';
import { explorationResultMarkup, type QuestionRecord } from '../src/exploration-result.ts';

test('exploration results count first answers, retries and unresolved questions separately', () => {
  const base: QuestionRecord = {
    question: '키의 역할', answer: '유일 식별', explanation: '각 행을 구별해요.',
    wrongAttempts: 0, solved: true,
  };
  const result = explorationResultMarkup([
    base,
    { ...base, wrongAttempts: 2 },
    { ...base, question: 'A < B', wrongAttempts: 1, solved: false },
  ], 120_000, 1, false);
  assert.match(result, /1 \/ 3/);
  assert.match(result, /재시도 후 정답 1 · PASS 노드 1 · 미해결 1/);
  assert.match(result, /다시 볼 문제 <b>2개/);
  assert.match(result, /A &lt; B/);
  assert.match(result, /2분/);
});

test('the debug preview has no restart action or invented question results', () => {
  const result = explorationResultMarkup([], 0, 0, true);
  assert.match(result, /디버그 미리보기/);
  assert.match(result, /다시 볼 문제 기록이 없어요/);
  assert.doesNotMatch(result, /restart-exploration/);
});
