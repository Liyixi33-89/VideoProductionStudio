import type { FastifyInstance } from 'fastify';
import {
  ImageGenerationRequestSchema,
  VideoGenerationRequestSchema,
  TTSRequestSchema,
  LayoutRequestSchema,
  InpaintRequestSchema,
} from '@vps/shared';
import { createValidatedProxy, createWorkerProxy } from '../platform/worker-client.js';

/**
 * M0 冒烟端点全部代理到 Python worker：submit → poll 幂等由 worker 落库保证。
 * 网关侧用 Zod 镜像契约先做一层校验（tech-stack.md §3.2），失败不跨进程转发；
 * 权威校验仍在 worker 侧 Pydantic 完成。
 */
export async function registerMockRoutes(app: FastifyInstance, workerBaseUrl: string): Promise<void> {
  app.post('/mock/image/submit', createValidatedProxy(workerBaseUrl, ImageGenerationRequestSchema));
  app.post('/mock/video/submit', createValidatedProxy(workerBaseUrl, VideoGenerationRequestSchema));
  app.post('/mock/tts/submit', createValidatedProxy(workerBaseUrl, TTSRequestSchema));
  app.post('/mock/inpaint/submit', createValidatedProxy(workerBaseUrl, InpaintRequestSchema));
  app.post('/mock/layout/compose', createValidatedProxy(workerBaseUrl, LayoutRequestSchema));
  app.get('/mock/jobs/:jobId', createWorkerProxy(workerBaseUrl));
}
