import assert from 'node:assert/strict';
import { afterEach, beforeEach, test } from 'node:test';
import type { FastifyInstance } from 'fastify';
import type { Config } from '../config.js';
import { createApp } from '../app.js';

const config: Config = {
  HOST: '127.0.0.1',
  PORT: 4100,
  WORKER_BASE_URL: 'http://worker.test:4101',
  NODE_ENV: 'test',
};

const originalFetch = globalThis.fetch;
let app: FastifyInstance;
let calls: Array<{ url: string; init?: RequestInit | undefined }> = [];
let respond: (url: string, init?: RequestInit) => Promise<Response>;

beforeEach(async () => {
  calls = [];
  respond = async () => new Response('{}', {
    status: 200,
    headers: { 'content-type': 'application/json' },
  });
  globalThis.fetch = (async (input: string | URL, init?: RequestInit) => {
    const url = String(input);
    calls.push({ url, init });
    return respond(url, init);
  }) as typeof fetch;
  app = await createApp(config);
});

afterEach(async () => {
  globalThis.fetch = originalFetch;
  await app.close();
});

test('GET /config/providers 原样代理并透传状态与正文', async () => {
  respond = async () => new Response('{"items":[]}', {
    status: 200,
    headers: { 'content-type': 'application/json' },
  });
  const res = await app.inject({ method: 'GET', url: '/config/providers' });
  assert.equal(res.statusCode, 200);
  assert.deepEqual(res.json(), { items: [] });
  assert.equal(calls[0]?.url, 'http://worker.test:4101/config/providers');
});

test('POST /config/providers/select 先 Zod 校验，再转发且拒绝明文 Key', async () => {
  const ok = await app.inject({
    method: 'POST',
    url: '/config/providers/select',
    payload: { role: 'image', providerId: 'gemini-compatible', apiKeyRef: 'env:IMAGE_API_KEY' },
  });
  assert.equal(ok.statusCode, 200);
  assert.equal(calls[0]?.url, 'http://worker.test:4101/config/providers/select');
  assert.equal(calls[0]?.init?.method, 'POST');

  const before = calls.length;
  const bad = await app.inject({
    method: 'POST',
    url: '/config/providers/select',
    payload: { role: 'bogus', providerId: 'x' },
  });
  assert.equal(bad.statusCode, 400);
  assert.equal(calls.length, before); // 校验失败不跨进程转发
});

test('M5 预算路由：GET 代理，PUT 先 Zod 校验再转发', async () => {
  respond = async () => new Response('{"projectId":"p1","limit":8,"spent":1,"currency":"USD","exceeded":false}', {
    status: 200,
    headers: { 'content-type': 'application/json' },
  });
  const ok = await app.inject({
    method: 'PUT',
    url: '/projects/p1/budget',
    payload: { limit: 8 },
  });
  assert.equal(ok.statusCode, 200);
  assert.equal(calls[0]?.url, 'http://worker.test:4101/projects/p1/budget');
  assert.equal(calls[0]?.init?.method, 'PUT');

  const cleared = await app.inject({
    method: 'PUT',
    url: '/projects/p1/budget',
    payload: { limit: null },
  });
  assert.equal(cleared.statusCode, 200);

  const before = calls.length;
  const bad = await app.inject({
    method: 'PUT',
    url: '/projects/p1/budget',
    payload: { limit: -3 },
  });
  assert.equal(bad.statusCode, 400);
  assert.equal(calls.length, before); // 校验失败不跨进程转发

  const get = await app.inject({ method: 'GET', url: '/projects/p1/budget' });
  assert.equal(get.statusCode, 200);
  assert.equal(calls.at(-1)?.url, 'http://worker.test:4101/projects/p1/budget');
});

test('GET 业务路径保留查询串', async () => {
  const res = await app.inject({ method: 'GET', url: '/projects/p1/specs?limit=2' });
  assert.equal(res.statusCode, 200);
  assert.equal(calls[0]?.url, 'http://worker.test:4101/projects/p1/specs?limit=2');
});

test('产线/审批/运行/动漫/适配/渲染等路由均已注册', async () => {
  const routes: Array<[string, string]> = [
    ['GET', '/config/media'],
    ['POST', '/llm/test'],
    ['GET', '/projects/p1/budget'],
    ['PUT', '/projects/p1/budget'],
    ['POST', '/production/plan'],
    ['POST', '/media/stitch'],
    ['POST', '/media/slideshow'],
    ['POST', '/protocols/gemini-compatible/test-connection'],
    ['GET', '/credentials'],
    ['POST', '/credentials'],
    ['POST', '/projects/p1/generate-spec'],
    ['POST', '/projects/p1/specs'],
    ['GET', '/specs/s1'],
    ['POST', '/specs/s1/approve'],
    ['POST', '/specs/s1/reject'],
    ['POST', '/specs/s1/keyframes'],
    ['POST', '/keyframes/k1/regenerate'],
    ['POST', '/keyframes/k1/approve'],
    ['POST', '/keyframes/k1/reject'],
    ['POST', '/specs/s1/videos'],
    ['GET', '/specs/s1/videos'],
    ['POST', '/specs/s1/compose'],
    ['POST', '/specs/s1/panels'],
    ['POST', '/panels/p1/approve'],
    ['POST', '/panels/p1/reject'],
    ['POST', '/panels/p1/regenerate'],
    ['POST', '/panels/p1/adapt'],
    ['GET', '/panels/p1/adaptations'],
    ['POST', '/specs/s1/compose-pages'],
    ['POST', '/specs/s1/characters/c1/reference-assets'],
    ['GET', '/characters/c1/reference-assets'],
    ['POST', '/specs/s1/translations'],
    ['GET', '/specs/s1/translations'],
    ['GET', '/specs/s1/translations/en'],
    ['POST', '/runs'],
    ['GET', '/runs'],
    ['GET', '/runs/r1'],
    ['POST', '/runs/r1/events'],
    ['GET', '/runs/r1/events'],
    ['POST', '/runs/r1/resume'],
    ['POST', '/render/layout'],
    ['GET', '/styles'],
    ['GET', '/series/s1/consistency'],
  ];
  for (const [method, url] of routes) {
    const res = await app.inject({ method: method as 'GET' | 'POST' | 'PUT', url });
    assert.notEqual(res.statusCode, 404, `${method} ${url} should be registered`);
    assert.equal(calls.at(-1)?.url, `http://worker.test:4101${url}`);
  }
});

test('M6 批量导出路由：aspectRatio 先过 Zod 契约门再转发', async () => {
  const ok = await app.inject({
    method: 'POST',
    url: '/series/s1/batch',
    payload: { action: 'export', aspectRatio: '9:16' },
  });
  assert.equal(ok.statusCode, 200);
  assert.equal(calls[0]?.url, 'http://worker.test:4101/series/s1/batch');
  assert.equal(JSON.parse(String(calls[0]?.init?.body)).aspectRatio, '9:16');

  const before = calls.length;
  const bad = await app.inject({
    method: 'POST',
    url: '/series/s1/batch',
    payload: { action: 'export', aspectRatio: '4:3' },
  });
  assert.equal(bad.statusCode, 400);
  assert.equal(calls.length, before);
});

test('worker 不可达时返回 502 WORKER_UNAVAILABLE', async () => {
  respond = async () => { throw new Error('connection refused'); };
  const res = await app.inject({ method: 'GET', url: '/runs' });
  assert.equal(res.statusCode, 502);
  assert.equal(res.json().error, 'WORKER_UNAVAILABLE');
});
