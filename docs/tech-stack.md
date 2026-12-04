# VideoProductionStudio 技术栈与 Windows 桌面交付方案

> 状态：规划草案 v4（待评审）
> 日期：2026-12-03
> 关联：`architecture.md`、`prd.md`
> 目标：一套开源代码，同时产出可自建的 Web 工作台与 Windows x64 exe（安装版 + 免安装版）
> 已确认决策：首发只做 x64；公开 Web 版源码；开源项目；不运营在线服务、不做托管部署
> 运行时架构（2026-12-03 定）：**TS 网关 + Python AI worker 混合**，Python 为唯一业务数据所有者

---

## 1. 技术栈总览

| 层 | 选型 | 理由 |
|----|------|------|
| TS 运行时 | TypeScript strict / Node ≥22 / pnpm ≥9 workspace | 桌面壳 + API 网关；M0 实测 Node 22.19 / pnpm 9.15 |
| Python 运行时 | Python 3.11 + uv | AI worker；LangGraph/Pydantic/provider SDK 原生生态 |
| 前端框架 | React 19 + Vite 7 | 生态成熟、HMR 快，Electron 可直接加载 dev server |
| 路由 | React Router 7 | 工作台多页面，桌面端同样可用 |
| 服务端状态 | TanStack Query 5 | 轮询/缓存/失效语义适合长作业进度 |
| UI 状态 | Zustand 5 | 轻量，管理当前镜头、审批抽屉等局部状态 |
| 样式 | Tailwind CSS 4 + 自建基础组件 | 不绑定重型 UI 库，避免默认视觉侵入 |
| 长列表 | TanStack Virtual | 逐镜网格可能有几十上百项，需虚拟滚动 |
| 后端框架（TS 网关） | Fastify 5 | 桌面壳同源，承担代理/协议配置/静态资源；不持有业务数据 |
| 后端框架（Python worker） | FastAPI + uvicorn | AI 编排、数据持久化、provider adapter |
| API 契约 | Python Pydantic v2 + OpenAPI 为源；TS Zod 镜像 | 桌面/前端仍用 Zod 校验；后续由 OpenAPI 生成客户端 |
| ORM | SQLAlchemy 2 + aiosqlite（桌面）/ asyncpg（服务端） | Python 为唯一业务数据所有者 |
| 工作流 | LangGraph Python `StateGraph` + checkpointer | 结构化状态机、人工门、可恢复 |
| 队列 | 桌面无外部依赖；服务端 Celery + Redis | 桌面版不引入 Redis |
| 媒体 | ffmpeg（随包二进制，Python worker 调用） | 无需用户安装 ffmpeg |
| 桌面壳 | Electron（最新稳定版）+ electron-builder | 成熟打包链，NSIS/portable 全覆盖 |
| 密钥存储 | Electron `safeStorage`（Windows DPAPI，TS 侧） | Key 加密落本地，worker 只见引用，不明文 |
| 测试 | Vitest（TS）+ pytest（Python）+ Playwright（Web E2E） | 桌面 UI 由用户验收 |
| CI | GitHub Actions | typecheck / pytest / 打包验证 |
| 分发 | 开源源码 + Docker Compose 自建 Web + Windows x64 exe | 不运营在线服务 |

### 1.1 必须依赖清单（M0 起）

总览表是架构选型，下表是可安装的包。**【TS】** = TS 运行时（网关/前端/桌面，pnpm lock）；**【Py】** = Python worker（uv lock，Python 3.11）。

| 归属 | 用途 | 包 | 说明 |
|------|------|-----|------|
| 【Py】 | 工作流编排 | `langgraph`、`langchain-core` | `StateGraph` / `interrupt()` / `Command(resume)` |
| 【Py】 | 检查点 | `langgraph-checkpoint-sqlite`、`langgraph-checkpoint-postgres` | 双模存储对应实现 |
| 【Py】 | API 契约源 | `pydantic` v2 + FastAPI | 契约源头，导出 OpenAPI |
| 【TS】 | API 契约镜像 | `zod` + `fastify-type-provider-zod` | 网关/前端校验；后续由 OpenAPI 生成 |
| 【Py】 | LLM / TTS 客户端 | **自建 `LLMPort` / `TTSPort`**（`httpx` + `requestMapping`） | 不绑定厂商 SDK，理由见 1.2；TTS 基础旁白为 P0 |
| 【Py】 | 结构化输出修复 | `jsonrepair` | JSON 解析失败时的修复手段之一 |
| 【Py】 | 图片处理 / 排版 | `Pillow` | 缩略图、尺寸/格式校验、参考图内联、气泡文字叠加 |
| 【Py】 | 媒体探测 / 合成 | `ffprobe` / `ffmpeg`（随包二进制） | 时长/分辨率/编码探测、拼接与字幕烧录 |
| 【Py】 | 字幕 | `srt` | SRT 生成与解析（短剧） |
| 【Py】 | PDF 导出 | `reportlab` | 动漫页面导出为 PDF |
| 【Py】 | 中文字体 | 随包字体文件 | 气泡文字渲染，避免系统字体差异 |
| 【Py】 | Prompt Registry | 本地模板目录 | 提示词版本化管理 |
| 【TS】 | 环境配置 | `dotenv` | `.env` / `.env.example` 加载 |
| 【TS】 | monorepo 构建 | `tsup` | `shared/` 包打包供各端引用 |
| 【TS】 | 并行脚本 | `concurrently` | `dev` 脚本并行启动 |
| 【TS】 | 日志 | `pino` | Fastify 已内置，显式声明 |
| 【TS】 | 图标 | `lucide-react` | 轻量，不引入整套 UI 库 |
| 【TS】 | SSE 流式 | `@microsoft/fetch-event-source` | 支持 POST 的流式读取（原生 EventSource 只支持 GET） |
| 【TS】 | SSE 转发 | Fastify 代理 | 网关转发 Python worker 的事件流 |

**自建 Web 版额外依赖**（桌面端不需要，均在 Python worker 侧）：

| 归属 | 用途 | 包 |
|------|------|-----|
| 【Py】 | 队列 | `celery`、`redis` |
| 【Py】 | 对象存储 | `boto3`（S3 兼容） |
| 【Py】 | 向量检索（M5+） | Postgres `pgvector` 扩展，非 PyPI 包 |

**桌面端 P1（TS）**：`electron-updater`（自动更新，配合 GitHub Releases）。

**CI 工具**：密钥扫描用 `gitleaks` action；开源项目还需依赖许可证检查（如 `pnpm licenses list`），避免引入传染性许可证。

### 1.2 明确不引入的依赖

| 不引入 | 原因 |
|--------|------|
| `langchain-openai` 等厂商 SDK | 产品支持自定义协议，`requestMapping` 需自己拼请求体；绑定厂商 SDK 反而限制自定义模式。LangGraph（Python）只负责编排，LLM 调用自建轻量 Port |
| tRPC | REST + Zod 已满足，桌面 IPC 也走 localhost HTTP |
| axios | Node ≥22 / 浏览器原生 `fetch`（TS 侧）与 `httpx`（Python 侧）足够 |
| Redux / MobX | Zustand 足够 |
| shadcn/ui / Radix / Ant Design | 项目原则：自建轻量组件、低边框视觉，不绑定重型 UI 库 |
| Redis（桌面端） | 明确不引入外部依赖，恢复靠 SQLite checkpointer |
| 向量库（MVP） | M5+ 再评估；桌面端用 `Shot` 结构化标签过滤即可 |
| PyTorch / 模型权重（本期） | 声音高级能力搁置，本期不内置权重；Python 运行时本身是架构必需（见 ADR-8），后续可走本地 sidecar 或云端 API |
| 独立迁移工具链（除 Alembic） | 双模存储由 SQLAlchemy ORM + Alembic 管理，避免多套体系 |

---

## 2. 前端技术栈

### 2.1 核心结构

```
client/
  src/app/          # 路由与布局
  src/features/
    chat/           # 对话改剧本、规格讨论
    spec/           # StoryBible / ShotList / PanelScript 预览与确认
    keyframe/       # 逐镜确认网格（核心交互）
    video/          # 片段预览、质检结果、驳回
    render/         # 成片与消耗报告
    protocols/      # 默认协议 / 自定义模式设置
    runs/           # 运行记录（只读）
  src/components/   # 自建基础组件
  src/lib/          # API client、SSE、类型
  src/stores/       # Zustand
```

### 2.2 关键交互实现

| 场景 | 实现 |
|------|------|
| 对话流式输出 | SSE（`EventSource`）接收 LLM token 与结构化产物草稿 |
| 长作业进度 | TanStack Query 轮询 `GET /runs/:id/progress`，后端只返回投影 |
| 逐镜确认网格 | 虚拟滚动 + 每镜独立「通过/重绘」按钮 + 状态标识 + 键盘快捷键 |
| 规格确认 | 结构化摘要页，展示镜头数、时长、预估消耗 |
| 协议设置 | 默认模式只露出协议选择 + Key + 模型 ID；自定义模式收在「高级设置」 |
| 运行记录 | 只读列表，操作按钮跳转到源页面，不在列表内改状态 |

### 2.3 前端约束

- UI 文案从用户视角写，不暴露「工作流」「checkpoint」「参考图」等实现术语。
- 逐镜强制确认不提供批量跳过，但用缩略图网格与快捷键降低操作成本。
- 前端不保存 API Key 明文；只通过 IPC/后端接口读取脱敏后的配置。

---

## 3. 后端技术栈

### 3.1 核心结构

```
server/                    # 【TS 网关】只做代理与配置，不持有业务数据
  src/app/          # 启动、路由挂载
  src/platform/     # config / protocol 配置 / 静态资源 / SSE 转发 / 密钥加密引用
worker/                    # 【Python AI worker】FastAPI + LangGraph + SQLAlchemy，唯一业务数据所有者
  app/
    main.py         # FastAPI 启动
    config.py / db.py / models.py
    prompting/      # Prompt Registry
    modules/
      spec/         # 对话收敛、StoryBible、ShotList / PanelScript、版本快照
      keyframe/     # 关键帧生成、QC、逐镜审批
      video/        # 视频编排、QC、片段审批
      render/       # ffmpeg 合成、字幕
      manga/        # 分格脚本、逐格生成、页面排版、导出
      protocols/    # ProtocolRegistry、默认预设、自定义模式
      cost/         # 预估、用户自设上限、账本
  pyproject.toml    # uv 管理依赖（见第 5 节双模存储）
```

### 3.2 运行时要点

- **TS 网关**：Fastify 5，Zod 做请求/响应校验（契约镜像，源自 Python Pydantic）；只转发，不读写业务库。
- **Python API 层**：FastAPI，Pydantic v2 为契约源，导出 OpenAPI；所有业务路由在 worker。
- **工作流层**：LangGraph Python `StateGraph`，节点分两类——LLM 结构化节点（有预算）与确定性节点（生成、QC、合成）。
- **审批门**：用 LangGraph 的 `interrupt()` + `Command(resume)` 表达逐镜/逐格确认；状态落 checkpointer（Python 侧）。
- **事件层**：状态写入与 `WorkflowEvent` 写入在同一事务提交（outbox 模式），Python 侧。
- **媒体层**：ffmpeg 随包二进制；Python worker 通过 `subprocess` 执行拼接与字幕烧录。

### 3.3 为什么不用 Redis（桌面版）

Celery + Redis 适合服务端多 worker 场景，但桌面 exe 不能要求用户安装 Redis。桌面版改为：

- 工作流并发由 LangGraph 节点内部的有限并行控制（如每镜分支，全局并发上限可配）。
- 失败重试与死信由 `WorkflowRun` 状态 + `WorkflowEvent` 表达，不需要 Redis 队列。
- 作业恢复依赖 checkpointer 持久化到 SQLite，进程重启后从最近检查点继续。

服务端版本可按需引入 Celery + Redis（Python worker 侧），Port 契约不变。

---

## 4. Windows 桌面 exe 方案

### 4.1 选型：Electron + electron-builder（推荐起步）

| 维度 | Electron | Tauri |
|------|----------|-------|
| 安装包体积 | 约 180–250 MB | 约 10–30 MB |
| 运行时内存 | 较高 | 较低 |
| 工具链 | Node 即可，团队零成本 | 需 Rust 工具链 |
| Node 生态复用 | 桌面壳/网关同源；AI 侧由 Python worker 承担（LangGraph/SQLAlchemy） | 需通过 sidecar 或插件桥接 |
| Windows 兼容 | Win10/11 全覆盖 | 依赖 WebView2（Win10/11 自带，旧系统需装） |
| 本地服务/子进程管理 | 主进程天然支持 | 需额外配置 sidecar |
| 结论 | **起步首选**：视频产线重本地文件与 ffmpeg，Node 同源最省事 | 后期若体积/内存成为主要痛点再评估迁移 |

### 4.2 进程模型

```
Electron 主进程 (Node) ──【TS 运行时】
  ├─ 窗口管理 / 生命周期
  ├─ 拉起并监管 Python worker 子进程
  ├─ Fastify 网关（127.0.0.1:随机端口）：代理 / 协议配置 / 静态资源 / SSE 转发
  ├─ safeStorage 加解密 API Key（只把引用交给 worker，不明文）
  └─ IPC：向渲染进程传递服务端口与状态

Python worker 子进程 ──【Python 运行时 3.11】
  ├─ FastAPI（127.0.0.1:另一随机端口）
  ├─ 工作流引擎 + checkpointer（SQLite）
  ├─ ffmpeg 子进程管理
  ├─ provider adapter / 业务数据 / 事件 / 账本
  └─ 不反向调用 TS

preload（contextBridge）
  └─ 暴露最小安全 API：getServerPort / 打开目录 / 加密存储

渲染进程 (React)
  └─ 只通过 localhost HTTP 调 TS 网关，不直连数据库、不直连 worker
```

**要点**：
- TS 网关与 Python worker 各监听 `127.0.0.1` 随机端口，避免固定端口冲突；仅网关对渲染进程暴露。
- 前端通过 IPC 拿到网关端口后，全部业务请求走 HTTP；Web 版与桌面版共用同一套 API 契约（Pydantic/OpenAPI 为源，Zod 镜像）。
- Python worker 由 Electron 主进程拉起并监管（健康检查、崩溃重启）；checkpointer 保证重启后作业可恢复。
- 渲染进程开启 `contextIsolation` 与 `nodeIntegration: false`，只经 preload 暴露白名单能力。

### 4.3 数据与密钥落位

| 数据 | 位置 | 归属 | 说明 |
|------|------|------|------|
| SQLite 数据库 | `%APPDATA%/VideoProductionStudio/data.db` | 【Py】 | 项目、状态、事件、账本，worker 独占 |
| 关键帧/视频资产 | `%APPDATA%/VideoProductionStudio/assets/` | 【Py】 | 对象存储降级为本地目录 |
| API Key | Electron 主进程 `safeStorage` 加密落 `userData/credentials.json`（0600） | 【TS】持密文，【Py】只在 spawn 时收到环境变量 | Windows DPAPI；preload IPC 只返回 `env:XXX` 引用；主进程是唯一解密点，网关/数据库/日志无明文 |
| Python 运行时 | `resources/python/`（uv 管理的 3.11） | 【Py】 | 随包分发，桌面包不限制体积 |
| ffmpeg 二进制 | `resources/ffmpeg.exe` | 【Py】调用 | 随包分发，无需用户安装；开发期由根 `node_modules/ffmpeg-static` 提供，worker 自动探测 |
| 日志 | `%APPDATA%/VideoProductionStudio/logs/` | 【TS】+【Py】 | 网关与 worker 各自写入，脱敏后落盘 |

### 4.4 打包与分发

```js
// electron-builder 关键配置（示意）
{
  appId: 'com.videoproductionstudio.app',
  productName: 'Video Production Studio',
  win: {
    target: [
      { target: 'nsis', arch: ['x64'] },      // 安装版
      { target: 'portable', arch: ['x64'] }   // 免安装版
    ]
  },
  nsis: { oneClick: false, allowToChangeInstallationDirectory: true },
  extraResources: [
    { from: 'vendor/ffmpeg.exe', to: 'ffmpeg.exe' },
    { from: 'vendor/ffprobe.exe', to: 'ffprobe.exe' },
    { from: 'worker/.venv/', to: 'python/' }   // Python 3.11 运行时（uv 锁定）
  ]
}
```

- **首发架构**：仅 x64（覆盖绝大多数 Windows 设备）；arm64 暂不排期。
- **NSIS 安装版**：支持自定义安装目录、开始菜单、卸载——作为主分发方式。
- **portable 免安装版**：解压即用，适合试用。
- **自动更新**（P1）：`electron-updater` + GitHub Releases。
- **代码签名**：开源项目不采购签名证书；安装包经 GitHub Releases 分发，下载页说明 SmartScreen 警告的处理方式（更多信息 → 仍要运行），不伪装成已签名产品。
- **体积预期**：约 180–250 MB + Python 运行时（uv 锁定的 3.11 与依赖 wheel，桌面包不限制体积）。在文档与下载页如实说明，避免用户预期落差。

### 4.5 桌面与 Web 共用的边界

- 业务代码只在 `worker/app/modules/`（Python）中实现一次；TS 网关与 `client/` 不含业务逻辑。
- 差异只在 worker 的适配层：存储方言（SQLite/Postgres）、资产存储（本地目录/对象存储）。
- 密钥存储差异在 TS 侧：桌面 `safeStorage` / 自建 Web 环境变量；worker 只见引用。
- 桌面端与 Web 端共用同一份 Pydantic 契约与 OpenAPI；TS 侧 Zod 为镜像；API 路由一致。

---

## 5. 双模存储设计（重要修正）

架构草案原定「Postgres + BullMQ」。为支持桌面 exe，调整为双模；业务数据与 checkpoint 全部在 Python worker 侧（ADR-8）。

> Web 版以开源源码形式公开，提供 `docker-compose.yml` 供用户自建；产品不运营在线服务、不提供托管。

| 能力 | 桌面 exe（默认） | 自建 Web 版 | 归属 |
|------|------------------|--------------|------|
| 数据库 | SQLite（SQLAlchemy + aiosqlite） | Postgres（asyncpg） | 【Py】 |
| 工作流 checkpoint | `langgraph-checkpoint-sqlite` | `langgraph-checkpoint-postgres` | 【Py】 |
| 队列 | 无外部依赖，LangGraph 内部并发控制 | Celery + Redis | 【Py】 |
| 资产 | 本地目录 | 对象存储（S3 兼容，boto3） | 【Py】 |
| 密钥 | TS `safeStorage` 加密，worker 只持引用 | 环境变量 / 密钥管理服务 | 【TS】/【Py】 |

**SQLAlchemy 双方言的处理**：用一套 SQLAlchemy ORM 模型，通过数据库 URL 切换方言（`sqlite+aiosqlite` / `postgresql+asyncpg`）；字段差异用 SQLAlchemy 类型抽象消化，Alembic 管理版本迁移。TS 侧 `shared/` 的 Zod 镜像契约与 provider 无关，可安全共享。

**影响范围**：`architecture.md` 的技术选型、数据契约说明、目录结构已按本方案同步修正。

---

## 6. 工程化

### 6.1 仓库结构

```
VideoProductionStudio/
  package.json               # scripts: dev / build / dist:win / typecheck / test
  pnpm-workspace.yaml
  tsconfig.base.json
  shared/                    # 【TS】Zod schema、领域类型、事件契约（Pydantic 契约的镜像）
  server/                    # 【TS】Fastify 网关；不含业务模块
  worker/                    # 【Python】FastAPI + LangGraph + SQLAlchemy；业务模块全在此
                              # modules/: spec / keyframe / video / manga / render / protocols / cost
  client/                    # 【TS】React + Vite
  desktop/                   # 【TS】Electron 主进程、preload、打包；拉起 gateway + worker
  docs/                      # architecture / prd / tech-stack / 后续 wiki
  scripts/                   # 构建、打包、校验
```

### 6.2 关键 scripts

| 脚本 | 作用 |
|------|------|
| `dev` | 并行启动 shared / server / client / worker（uv run uvicorn） |
| `dev:desktop` | 启动桌面壳并连接本地 dev server 与 worker |
| `build` | 构建 shared / server / client；worker 由 uv 管理 |
| `dist:win` | 打 Windows NSIS + portable 安装包（含 Python 运行时） |
| `typecheck` | TS 全仓类型检查 |
| `test` | Vitest（TS） + pytest（Python worker） |

### 6.3 质量策略

- 类型检查与单测进 CI；桌面 UI 交互由用户验收，不默认跑截图/Playwright 桌面自动化。
- 契约变更以 Python Pydantic 为源，同步更新 TS 侧 `shared/` Zod 镜像与事件类型，并跑全仓 typecheck + pytest。
- 打包验证只在发版或明确要求时执行，避免重复耗时。

### 6.4 开源仓库规范

- **License**：已定 **Apache-2.0**（专利授权明确、对商用友好）。仓库根目录放 `LICENSE`。
- **必备文档**：`README.md`（功能、截图、桌面安装与 Docker Compose 自建两种快速开始）、`CONTRIBUTING.md`、`SECURITY.md`（含 API Key 泄露上报渠道）、`CODE_OF_CONDUCT.md`。
- **模板**：`.github/ISSUE_TEMPLATE/`、`.github/PULL_REQUEST_TEMPLATE.md`。
- **密钥 hygiene**：只提交 `.env.example`（占位符）；真实 Key 通过环境变量或桌面 `safeStorage` 提供；CI 加密钥扫描，发现疑似 Key 直接失败。
- **自建入口**：根目录 `docker-compose.yml` 一条命令启动 Web 版（TS 网关 + Python worker + Postgres + Redis）；README 明确「不提供官方在线服务」。
- **CI**：typecheck / test / build 必跑；Windows 打包验证在 release 时执行。产物上传到 GitHub Releases 供用户下载。
- **社区职责**：维护者只做代码与文档维护，不代用户管理 Key、不运营实例、不处理用户数据。

---

## 7. 里程碑与桌面交付

| 里程碑 | 技术交付 | 验证 |
|--------|----------|------|
| M0 | workspace 骨架、Pydantic 契约 + Zod 镜像、SQLAlchemy SQLite schema、TS 网关 + Python worker 启动 | ✅ typecheck + pytest 通过；✅ mock 跑通 submit→poll 与幂等重提交 |
| M1 | React 工作台 + 对话/规格页（worker 侧对话收敛） | Web 端可完成规格确认 |
| M2 | 逐镜/逐格确认网格 + Electron 壳同时拉起网关与 worker | exe 可启动；逐镜与逐格门均生效 |
| M3 | 视频编排 + 动漫逐格生成 + SQLite checkpointer 恢复 | 重启后作业继续；单镜/单格重跑不影响其他 |
| M4 | ffmpeg 合成/字幕 + 动漫排版导出 + Win 安装包（含 Python 运行时） | 产出 mp4 与 PDF；NSIS/portable 可安装运行 |
| M5 | 自定义协议 + 预算 + 自动更新预留 | 自定义接入成功；打包体积与签名策略确认 |

---

## 8. 风险与开放问题

| 风险 | 影响 | 缓解 |
|------|------|------|
| Electron 包体积大 | 下载转化下降 | 如实标注体积；后期评估 Tauri |
| 无代码签名 | SmartScreen 警告 | 开源项目不采购证书；下载页说明处理方式，不伪装成已签名产品 |
| 本地 SQLite 迁移 | 版本升级数据兼容 | Alembic 版本化 + 迁移前备份 |
| 随机端口被防火墙拦截 | 桌面 UI 无法连本地服务 | 网关与 worker 均仅监听 127.0.0.1；失败时提示端口检测 |
| ffmpeg 二进制被杀软误报 | 用户安装受阻 | 使用官方静态构建并在文档说明 |
| Python worker 子进程崩溃 | 产线中断 | Electron 主进程监管并重启；checkpointer 保证从最近检查点恢复 |
| lip-sync / 声音高级能力 | 开源模型需 PyTorch + 权重 | 本期整体搁置；桌面包不限制体积，后续可选本地 Python sidecar 或云端 API |
| Python 原生依赖打包 | wheel 与平台 ABI 兼容 | uv 锁定 3.11 与 wheel；Pillow/ffmpeg 用预编译包，CI 验证安装包 |
| Tauri 迁移成本 | 后期重构 | 业务代码集中在 Python worker；TS 网关/桌面壳可替换 |

**已决策**：首发只做 x64；公开 Web 版源码；开源项目；不运营在线服务、不做托管部署。

**已决策**：License 采用 Apache-2.0；默认协议预设一次内置多家；基础 TTS 为 P0、声音高级能力搁置；桌面包不做体积/功能限制。详见 `decisions.md`。

**剩余待决策（P2）**：官方 Docker 镜像、文档站是否单独部署、是否扩展 macOS/Linux、原生音轨默认模式。
