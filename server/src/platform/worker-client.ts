import type { FastifyReply, FastifyRequest } from 'fastify';

/**
 * TS 网关 → Python worker 的 HTTP 代理（ADR-8）。
 * 网关不读写业务库；所有业务请求原样转发给 worker。
 */
export function createWorkerProxy(
  baseUrl: string,
  rewritePath?: (url: string) => string,
) {
  const target = baseUrl.replace(/\/+$/, '');

  return async function proxyToWorker(request: FastifyRequest, reply: FastifyReply): Promise<void> {
    const method = request.method.toUpperCase();
    const hasBody = !['GET', 'HEAD'].includes(method);
    const headers: Record<string, string> = {};
    const contentType = request.headers['content-type'];
    if (contentType) headers['content-type'] = contentType;

    let response: Response;
    try {
      const path = rewritePath ? rewritePath(request.url) : request.url;
      response = await fetch(`${target}${path}`, {
        method,
        headers,
        ...(hasBody ? { body: JSON.stringify(request.body ?? {}) } : {}),
      });
    } catch (error) {
      reply.code(502).send({
        error: 'WORKER_UNAVAILABLE',
        message: error instanceof Error ? error.message : String(error),
      });
      return;
    }

    const text = await response.text();
    reply.code(response.status);
    const responseType = response.headers.get('content-type');
    if (responseType) reply.header('content-type', responseType);
    reply.send(text.length > 0 ? text : undefined);
  };
}
