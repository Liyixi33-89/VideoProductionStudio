# Video Production Studio

独立的「对话改剧本 → 内容成片」双产线工作台：AI 生成剧本后，可选择生成**短剧**或**动漫**。开源项目，不运营在线服务、不提供模型套餐；用户自带模型 API Key，系统只做预估与记账。

> 状态：**M0 骨架**（规划草案）。架构与产品需求见 `docs/`。

## 双产线

- **短剧**：故事圣经 → 逐镜关键帧（**逐镜强制人工确认**）→ 图生视频 → 基础 TTS 旁白 → 合成 mp4。
- **动漫**：故事圣经 → 分格脚本 → 逐格图片 → 气泡与页面排版 → PNG / PDF。

两条产线共享上游（对话、故事圣经、角色/场景锚点、图片生成、协议与成本层），在分镜层分叉。

## 架构

混合运行时（ADR-8）：

| 运行时 | 技术 | 职责 |
|--------|------|------|
| TS（Node ≥22） | React + Fastify + Electron | 交互层、API 网关、协议配置、静态资源、SSE 转发；**不持有业务数据** |
| Python（3.11） | FastAPI + LangGraph + SQLAlchemy | AI worker；**唯一业务数据所有者**、工作流编排、provider adapter |

跨运行时只经 `localhost` HTTP 通信，Python 不反向调用 TS。契约源在 Python Pydantic v2，`shared/` 的 Zod 为 TS 侧镜像。

详细决策见 `docs/architecture.md`（ADR）、`docs/decisions.md`、`docs/tech-stack.md`。

## 当前进展（M0）

- [x] pnpm workspace 骨架 + TS 镜像契约（`shared/`）
- [x] Python worker：Pydantic 契约、SQLAlchemy SQLite 模型、协议注册表、Prompt Registry
- [x] mock 生成端口：`submit` 幂等落库、`poll` 状态机（`pending → running → done`），含 image/video/tts/inpaint/layout
- [x] TS 网关代理 worker + Zod 契约校验；Prisma 已移除
- [x] 系列/剧集层级（ADR-9）+ 智能分镜结构化字段 + Inpainting 端口（契约双端对齐）
- [x] 规格落库强校验（`modules/spec/service.py`）
- [x] `pytest` 11 项通过 + `pnpm typecheck` 通过 + 端到端冒烟通过
- [ ] M1：对话收敛 + 规格快照
- [ ] M2–M4：关键帧/逐格生成、视频编排、合成与排版导出
- [ ] desktop：Electron 壳拉起网关与 worker

## 快速开始

需要 Node ≥22、pnpm ≥9、Python 3.11、uv。

```bash
# 安装依赖（TS 侧）
pnpm install

# 安装依赖（Python worker 侧，uv 管理）
uv sync --project worker --extra dev

# 终端 1：Python worker（:4101）
pnpm dev:worker

# 终端 2：TS 网关（:4100）
pnpm dev

# 验证
curl http://127.0.0.1:4100/health
curl http://127.0.0.1:4100/health/worker
```

冒烟 submit → poll：

```bash
curl -X POST http://127.0.0.1:4100/mock/image/submit \
  -H 'Content-Type: application/json' \
  -d '{"prompt":"a cat","refImages":[],"aspectRatio":"16:9","idemKey":"demo-1"}'
# 返回 jobId，再：
curl http://127.0.0.1:4100/mock/jobs/mock:image:demo-1
```

测试：

```bash
pnpm test:all        # TS typecheck + worker pytest（uv 环境）
pnpm test:worker     # 仅 Python worker 测试（11 项）
```

## 仓库结构

```
shared/    TS：Zod 镜像契约、领域类型、事件契约
server/    TS：Fastify 网关（纯代理，不含业务模块）
worker/    Python：FastAPI + LangGraph + SQLAlchemy，业务数据与模块
docs/      架构、决策、技术栈、PRD、调研
client/ desktop/  规划中
```

## License

Apache-2.0
