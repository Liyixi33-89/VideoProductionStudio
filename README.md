# Video Production Studio

独立的「对话改剧本 → 内容成片」双产线工作台：AI 生成剧本后，可选择生成**短剧**或**动漫**。开源项目，不运营在线服务、不提供模型套餐；用户自带模型 API Key，系统只做预估与记账。

> 状态：**M0–M6 主链路已实现**（M5 自定义/预算/恢复、M6 系列化生产已接通），mock 端口为默认回退；配置真实 provider 后图像/视频走真实 API，媒体引擎用随包 FFmpeg 真实合成。架构真源见 `docs/architecture.md`，实现核对见 `docs/static-manga-gap.md`。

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

## 当前进展（M0–M6 + P2 补充）

- [x] pnpm workspace 骨架 + TS Zod 镜像契约（`shared/`）；Pydantic 契约为源，双端字段对齐
- [x] Python worker：SQLAlchemy 业务模型、协议注册表、Prompt Registry、凭证引用管理
- [x] mock 生成端口：`submit` 幂等落库、`poll` 状态机（`pending → running → done`），含 image/video/tts/inpaint/layout
- [x] M1 对话收敛（LLM 结构化输出 + JSON 容错）与不可变规格快照、人工确认门
- [x] M2–M4：关键帧/逐格生成、逐镜/逐格强制审批、图生视频编排、SRT + TTS 旁白、气泡排版导出
- [x] 横切：系列/剧集层级、智能分镜结构化字段、消耗账本、WorkflowRun 状态机与显式恢复、画风预设、故障转移链
- [x] P2：ControlNet 草图/骨架/深度控制 + 排版视觉特效（集中线/速度线/拟声字贴纸）
- [x] §2 遗留：角色定妆照/三视图生成链路（`CharacterAsset`）+ 字幕条/旁白矩形框的排版区分
- [x] `pytest` 85 项通过（含真实 FFmpeg 合成）+ 全仓 `tsc --noEmit` 通过
- [x] 真实 provider：理解 / 图像 / 视频三层独立配置 + 密钥引用；ControlNet 可选降级
- [x] FFmpeg 合成：随包 `ffmpeg-static` 二进制 + 真实 MP4 输出；Pillow 排版已接入
- [x] TS 网关业务路由代理：配置/媒体/协议/凭证/规格/关键帧/视频/画格/适配/译配/运行/渲染全部透传 worker；配置类请求先做 Zod 契约门
- [x] 网关代理回归测试：`pnpm --filter @vps/server test`（6 项）
- [x] M5 自定义与恢复：设置页（provider 分层选择 + 自定义协议注册/连接测试/删除）、预算上限（worker GET/PUT + Zod 契约门 + 工作台面板）、只读运行记录 + 规格源页显式恢复（WAITING_RECOVERY）
- [x] M5 回归：worker pytest 81 项通过、全仓 `tsc --noEmit` 通过
- [x] M6 系列化生产（FR-12 / ADR-9）：系列 → 剧集 → VideoProject 三级管理、统一画风与角色/场景锚点跨集复用、资产库（Prop）、按集批量生成；规格挂靠系列时以系列级画风/锚点为准
- [x] M6 验收补齐：`GET /series/{id}/consistency` 跨集画风/角色锚点/身份板复用校验；批量导出按 `data/exports/<系列>/<16x9|9x16>/` 落真实文件（manifest + 逐集清单 + 复制产物），`9:16` 竖屏与 `16:9` 横屏可选；验收报告见 `docs/m6-acceptance.md`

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
pnpm test:worker     # 仅 Python worker 测试
```

## 真实模型 / 媒体引擎配置

三类能力独立选择，**不强制同一家供应商，也不强制绑定**（详见 `worker/.env.example`）：

| 角色 | 变量 | 可选 provider |
|------|------|------|
| 多模态理解 | `LLM_PROVIDER` / `LLM_API_KEY` / `LLM_MODEL` | `hy4-flash`（测试默认，腾讯 OpenAI 兼容）/ `anthropic-compatible` |
| 图像生成 / 编辑 / 参考图 / ControlNet | `IMAGE_PROVIDER` / `IMAGE_API_KEY` / `IMAGE_MODEL` | `openai-compatible`、`gemini-compatible`、`sd-webui-local`、`custom-*` |
| 图生视频 / 文生视频 | `VIDEO_PROVIDER` / `VIDEO_API_KEY` / `VIDEO_MODEL` | `openai-compatible`、`gemini-compatible`、`custom-*` |
| 媒体处理（无 Key） | `WORKER_FFMPEG_PATH`（留空自动探测） | `node_modules/ffmpeg-static` |

- 不填 provider 时对应端口回退到 mock，开发/测试无需 Key。
- 密钥只从环境变量注入；`/config/providers` 只显示 `apiKeyRef`（如 `env:IMAGE_API_KEY`），明文不落库、不进日志。
- 运行期可 `POST /config/providers/select`：`{"role":"image","providerId":"gemini-compatible","apiKeyRef":"env:IMAGE_API_KEY"}`。
- ControlNet 是可选条件控制：不支持的供应商会忽略控制图并在 `degradeReason` 说明；需要草图/骨架/深度精确控制时选 `sd-webui-local`。
- 测试默认 provider 是 `hy4-flash`（腾讯，OpenAI 兼容）：端点 `http://tokenmanns.woa.com/api/chat/completions`、模型 `hy4-flash` 已内置，只需在启动 worker 的进程环境里填 `LLM_API_KEY`（桌面端可在设置页加密保存同名变量），无需改 URL / 模型。设置页的「测试 LLM Key」会发一个 128-token 的最小请求验证 Key/端点/模型，密钥不回显；旧变量 `ANTHROPIC_*` 仅在使用 `anthropic-compatible` 时生效。
- 图片合成视频不需要视频模型：`POST /production/plan` 对 `slideshow` 返回 `requiresVideoModel=false`；`POST /media/slideshow` 真实执行 FFmpeg 产出 MP4。
- `POST /media/stitch` 仅做图片拼接长图，不调用任何 AI API。

### read_image / generate_image：让 hy4-flash 看图与生图（OpenAI tool_calls）

- hy4-flash 端点 `http://tokenmanns.woa.com/api` 只有 `/chat/completions`（实测 `/images/generations` 返回 404），所以"看图/生图"由两个内置工具完成，模型在 `tool_calls` 里调用，worker 执行后把图片以 `image_url` data URL 回灌：
  - `read_image`：读取本地已有图片（路径必须在允许目录内）。
  - `generate_image`：按 prompt 调 `hy-image-v3.0` 在 `https://tokenhub.tencentmaas.com/v1/images/generations` 生成新图片，落到媒体目录后回灌。默认复用 `LLM_API_KEY`（与 hy4-flash 同密钥），可用 `IMAGE_API_KEY` / `IMAGE_BASE_URL` / `IMAGE_MODEL` 覆盖。
- 启用：`POST /projects/{projectId}/generate-spec` 带 `{"kind":"drama","idea":"...","imagePaths":["./data/media/ref.png"],"enableImageGeneration":true}`。`imagePaths` 注册 `read_image`，`enableImageGeneration` 注册 `generate_image`；仅 `api_kind=openai`（hy4-flash）生效，其它 provider 行为不变，两个参数都不传时完全走原流程。
- 解读/生图约束（注入 system）：`read_image` 要求按**角色外观、场景环境、构图与镜头、氛围与画风**四维解读，并落到 `character.appearance` / `location.description` / `shot.visualPrompt` 等既有契约字段，不新增字段；`generate_image` 要求 prompt 包含主体动作、画风（与 `storyBible.style` 一致）、构图景别、光线色调，且不与已确认的角色/场景设定冲突。
- 安全边界：`read_image` 只读媒体/渲染/导出三个产物目录内的图片，可用 `WORKER_READ_IMAGE_ALLOWED_DIRS`（分号/逗号分隔）追加；拒绝目录穿越、符号链接逃逸、非图片后缀和超过 8 MiB 的文件；大图自动缩放到长边 1536 px。`generate_image` 校验 prompt（≤1000 字符）与尺寸白名单，不落明文密钥到日志。工具异常以 `{"error": ...}` 回灌给模型自行纠正，最多 4 轮，防止死循环。

### 真实 API Key 的最安全接入方式

原则：**明文只进进程环境变量，不进仓库/数据库/网关/事件/日志；配置层只持有 `env:XXX` 引用。**

1. **桌面端（推荐）**：在设置里保存 Key（`window.vps.credentials.save('IMAGE_API_KEY', 'sk-...')`）。Electron 主进程用 `safeStorage`（Windows DPAPI）加密后写入 `%APPDATA%/VideoProductionStudio/credentials.json`（0600），接口只返回 `{ name, apiKeyRef: 'env:IMAGE_API_KEY' }`。启动 worker 时主进程是**唯一解密点**，把 Key 注入 worker 子进程环境变量；渲染进程、TS 网关、SQLite 都拿不到明文。可调用 `window.vps.credentials.list()` 查看引用名、`remove(name)` 删除。
2. **自建 Web / 开发**：把 Key 放进 worker 进程的环境（systemd `Environment=`、Docker secrets、`$env:IMAGE_API_KEY=...` 后启动），**不要**写进任何被 git 跟踪的文件。启动脚本示例：
   ```powershell
   $env:IMAGE_API_KEY = '<你的 Key>'   # 仅当前 shell 会话
   pnpm dev:worker
   ```
3. **选择 provider**：调用 `POST /config/providers/select`，只传引用名，例如
   `{"role":"image","providerId":"gemini-compatible","apiKeyRef":"env:IMAGE_API_KEY"}`。
   接口会拒绝 `sk-...` 这类明文；`/config/providers` 也只显示 `apiKeyRef`。
4. **轮换与最小权限**：各角色用独立 Key（`LLM_API_KEY` / `IMAGE_API_KEY` / `VIDEO_API_KEY`），按供应商后台设预算与过期时间；桌面端改 Key 后需重启应用（环境变量在 spawn 时注入）。凭证文件名只允许 `*_API_KEY`，防止覆盖 `PATH` 等进程变量。
5. **当前边界**：LLM（剧本收敛）、图像、视频调用已走真实 provider；翻译、视觉识别、TTS 仍是确定性 mock，尚未消费 Key，替换对应 mock 函数即可，契约不变。

## 仓库结构

```
shared/    TS：Zod 镜像契约、领域类型、事件契约
server/    TS：Fastify 网关（业务路由全量代理 + Zod 契约门，不含业务模块）
worker/    Python：FastAPI + LangGraph + SQLAlchemy，业务数据与模块
docs/      架构、决策、技术栈、PRD、调研
client/ desktop/  规划中
```

## License

Apache-2.0
