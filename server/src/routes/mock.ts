import type { FastifyInstance } from 'fastify';
import type { createWorkerProxy } from '../platform/worker-client.js';

type Proxy = ReturnType<typeof createWorkerProxy>;

/**
 * M0 冒烟端点全部代理到 Python worker：submit → poll 幂等由 worker 落库保证。
 * 契约校验在 worker 侧 Pydantic 完成，TS 侧 Zod 仅作镜像。
 */
export async function registerMockRoutes(app: FastifyInstance, proxy: Proxy): Promise<void> {
  app.post('/mock/image/submit', proxy);
  app.post('/mock/video/submit', proxy);
  app.post('/mock/tts/submit', proxy);
  app.post('/mock/layout/compose', proxy);
  app.get('/mock/jobs/:jobId', proxy);
}
