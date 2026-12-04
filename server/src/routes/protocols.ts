import type { FastifyInstance } from 'fastify';
import type { createWorkerProxy } from '../platform/worker-client.js';

type Proxy = ReturnType<typeof createWorkerProxy>;

/** 协议配置归 Python worker（业务数据所有者），网关只转发。 */
export async function registerProtocolRoutes(app: FastifyInstance, proxy: Proxy): Promise<void> {
  app.get('/protocols', proxy);
  app.post('/protocols', proxy);
  app.delete('/protocols/:id', proxy);
  app.post('/protocols/:id/test-connection', proxy);
}
