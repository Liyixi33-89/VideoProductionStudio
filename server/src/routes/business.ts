import type { FastifyInstance } from 'fastify';
import {
  BatchActionRequestSchema,
  BudgetUpdateRequestSchema,
  EpisodeCreateRequestSchema,
  PropCreateRequestSchema,
  ProviderSelectionRequestSchema,
  ProductionPlanRequestSchema,
  SeriesCreateRequestSchema,
} from '@vps/shared';
import type { createWorkerProxy } from '../platform/worker-client.js';
import { createValidatedProxy } from '../platform/worker-client.js';

type Proxy = ReturnType<typeof createWorkerProxy>;

/**
 * 业务路由代理：网关不含业务逻辑、不读写业务库（ADR-8）。
 * 所有请求原样转发给 Python worker；仅对已有 Zod 镜像契约的配置类请求
 * 在网关侧先做一道校验（tech-stack.md §3.2），权威校验仍在 worker。
 */
export async function registerBusinessRoutes(
  app: FastifyInstance,
  workerBaseUrl: string,
  proxy: Proxy,
): Promise<void> {
  // ---------- 本地生成资产（图片/PDF）经网关暴露给前端 ----------
  app.get('/assets/:name', proxy);

  // ---------- 能力分层配置 / 媒体引擎 ----------
  app.get('/config/providers', proxy);
  app.post('/config/providers/select', createValidatedProxy(workerBaseUrl, ProviderSelectionRequestSchema));
  app.post('/llm/test', proxy); // 最小请求验证 Key/端点/模型，密钥不回显
  app.get('/config/media', proxy);

  // ---------- M5 预算上限（限额写入先过 Zod 契约门） ----------
  app.get('/projects/:projectId/budget', proxy);
  app.put('/projects/:projectId/budget', createValidatedProxy(workerBaseUrl, BudgetUpdateRequestSchema));
  app.post('/production/plan', createValidatedProxy(workerBaseUrl, ProductionPlanRequestSchema));
  app.post('/media/stitch', proxy);
  app.post('/media/slideshow', proxy);

  // ---------- 凭证（协议测试连接在 protocols.ts） ----------
  app.get('/credentials', proxy);
  app.post('/credentials', proxy);
  // 决策 #37：前端直填 Key，worker 加密落库
  app.post('/credentials/key', proxy);

  // ---------- 规格 / 对话收敛 ----------
  app.post('/projects/:projectId/generate-spec', proxy);
  app.post('/projects/:projectId/specs', proxy);
  app.get('/projects/:projectId/specs', proxy);
  app.get('/specs/:id', proxy);
  app.post('/specs/:id/approve', proxy);
  app.post('/specs/:id/reject', proxy);

  // ---------- 短剧产线：关键帧 / 视频 / 合成 ----------
  app.post('/specs/:id/keyframes', proxy);
  app.post('/keyframes/:id/regenerate', proxy);
  app.post('/keyframes/:id/approve', proxy);
  app.post('/keyframes/:id/reject', proxy);
  app.post('/specs/:id/videos', proxy);
  app.get('/specs/:id/videos', proxy);
  app.post('/specs/:id/compose', proxy);

  // ---------- 动漫产线：画格 / 适配 / 排版 ----------
  app.post('/specs/:id/panels', proxy);
  app.post('/panels/:id/approve', proxy);
  app.post('/panels/:id/reject', proxy);
  app.post('/panels/:id/regenerate', proxy);
  app.post('/panels/:id/adapt', proxy);
  app.get('/panels/:id/adaptations', proxy);
  app.post('/specs/:id/compose-pages', proxy);

  // ---------- 角色资产 / 多语种译配 ----------
  app.post('/specs/:specId/characters/:characterId/reference-assets', proxy);
  app.get('/characters/:characterId/reference-assets', proxy);
  // 迭代一 FR-14/17：妆造分离 / 一致性检测
  app.post('/characters/:characterId/looks', proxy);
  app.get('/characters/:characterId/looks', proxy);
  app.post('/characters/:characterId/consistency', proxy);
  app.post('/specs/:id/translations', proxy);
  app.get('/specs/:id/translations', proxy);
  app.get('/specs/:id/translations/:language', proxy);

  // ---------- M6 系列化生产（写操作先过 Zod 契约门） ----------
  app.get('/series', proxy);
  app.post('/series', createValidatedProxy(workerBaseUrl, SeriesCreateRequestSchema));
  app.get('/series/:id', proxy);
  app.post('/series/:id/episodes', createValidatedProxy(workerBaseUrl, EpisodeCreateRequestSchema));
  app.post('/series/:id/props', createValidatedProxy(workerBaseUrl, PropCreateRequestSchema));
  app.get('/series/:id/reuse-context', proxy);
  app.get('/series/:id/consistency', proxy);
  app.post('/series/:id/batch', createValidatedProxy(workerBaseUrl, BatchActionRequestSchema));

  // ---------- 工作流运行 ----------
  app.post('/runs', proxy);
  app.get('/runs', proxy);
  app.get('/runs/:id', proxy);
  app.post('/runs/:id/events', proxy);
  app.get('/runs/:id/events', proxy);
  app.post('/runs/:id/resume', proxy);

  // ---------- 真实排版渲染 ----------
  app.post('/render/layout', proxy);
  app.get('/styles', proxy);

  // ---------- 迭代一 I2~I4：质检 / 分段导出 / 缓存 / 内容安全 ----------
  app.post('/quality/check', proxy);
  app.post('/render/layout/segments', proxy);
  app.post('/cache/lookup', proxy);
  app.post('/cache/put', proxy);
  app.delete('/cache/:cacheKey', proxy);
  app.post('/moderation/check', proxy);
}
