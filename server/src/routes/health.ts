import type { FastifyInstance } from 'fastify';
import type { createWorkerProxy } from '../platform/worker-client.js';

type Proxy = ReturnType<typeof createWorkerProxy>;

export async function registerHealthRoutes(app: FastifyInstance, proxy: Proxy): Promise<void> {
  // 网关自身存活（不依赖 worker）
  app.get('/health', async () => ({ ok: true, service: 'vps-gateway' }));
  // worker 存活检查（代理到 Python）
  app.get('/health/worker', proxy);
}
