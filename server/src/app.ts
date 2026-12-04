import Fastify from 'fastify';
import cors from '@fastify/cors';
import type { FastifyInstance } from 'fastify';
import type { Config } from './config.js';
import { registerHealthRoutes } from './routes/health.js';
import { registerProtocolRoutes } from './routes/protocols.js';
import { registerMockRoutes } from './routes/mock.js';
import { registerBusinessRoutes } from './routes/business.js';
import { createWorkerProxy } from './platform/worker-client.js';

export async function createApp(config: Config): Promise<FastifyInstance> {
  const app = Fastify({ logger: { level: 'info' } });
  const proxy = createWorkerProxy(config.WORKER_BASE_URL);

  await app.register(cors, { origin: true });

  await registerHealthRoutes(app, createWorkerProxy(config.WORKER_BASE_URL, () => '/health'));
  await registerProtocolRoutes(app, proxy);
  await registerMockRoutes(app, config.WORKER_BASE_URL);
  await registerBusinessRoutes(app, config.WORKER_BASE_URL, proxy);

  return app;
}
