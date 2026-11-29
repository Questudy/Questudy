import assert from 'node:assert/strict';
import { afterEach, test } from 'node:test';
import { ApiError, api } from '../src/api.ts';

const realFetch = globalThis.fetch;
test('복수 PDF는 선택 순서대로 batch의 files 필드에 보낸다', async () => {
  const files = ['첫째.pdf', '둘째.pdf'].map(name => new File(['pdf'], name));
  globalThis.fetch = (async (url, init) => {
    assert.equal(url, '/api/materials/batch');
    assert.deepEqual((init!.body as FormData).getAll('files').map(f => (f as File).name), files.map(f => f.name));
    return new Response('{}');
  }) as typeof fetch;
  await api.uploadMaterial(files);
});
afterEach(() => { globalThis.fetch = realFetch; });

function reply(status: number, body: unknown) {
  globalThis.fetch = (async () => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })) as typeof fetch;
}

async function errorOf(promise: Promise<unknown>): Promise<ApiError> {
  try {
    await promise;
  } catch (e) {
    assert.ok(e instanceof ApiError);
    return e;
  }
  throw new Error('오류가 나야 합니다');
}

test('지도 API의 {detail: {code, message}} 오류를 그대로 보여 준다', async () => {
  reply(409, { detail: { code: 'not_reachable', message: '먼저 연결된 앞 노드를 클리어해 주세요.' } });
  const err = await errorOf(api.act('map-1', { type: 'move', node_id: 'a1-9' }));
  assert.equal(err.status, 409);
  assert.equal(err.code, 'not_reachable');
  assert.equal(err.message, '먼저 연결된 앞 노드를 클리어해 주세요.');
});

test('자료 API의 {code, message} 오류도 읽는다', async () => {
  reply(415, { code: 'unsupported_format', message: 'PDF 형식의 파일을 선택해 주세요.' });
  const err = await errorOf(api.listMaps());
  assert.equal(err.code, 'unsupported_format');
});

test('인증 API의 문자열 detail도 읽는다', async () => {
  reply(401, { detail: 'ChatGPT 로그인이 필요합니다.' });
  const err = await errorOf(api.authStatus());
  assert.equal(err.message, 'ChatGPT 로그인이 필요합니다.');
});

test('서버에 연결하지 못하면 network 오류', async () => {
  globalThis.fetch = (async () => { throw new TypeError('fetch failed'); }) as typeof fetch;
  const err = await errorOf(api.listMaps());
  assert.equal(err.code, 'network');
});

test('행동은 POST JSON으로 보낸다', async () => {
  let seen: { url: string; init?: RequestInit } | null = null;
  globalThis.fetch = (async (url: string, init?: RequestInit) => {
    seen = { url, init };
    return new Response(JSON.stringify({ snapshot: {}, events: [] }), { status: 200 });
  }) as typeof fetch;
  await api.act('map 1', { type: 'select_target', enemy_slot: 2 });
  assert.equal(seen!.url, '/api/maps/map%201/actions');
  assert.equal(seen!.init?.method, 'POST');
  assert.deepEqual(JSON.parse(String(seen!.init?.body)), { type: 'select_target', enemy_slot: 2 });
});
