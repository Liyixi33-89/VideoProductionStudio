// Electron 主进程：拉起 TS 网关 + Python worker 两个本地服务，管理窗口生命周期。
//
// 进程模型（对应 tech-stack.md §4.2）：
//   Electron 主进程 → spawn gateway（node server/dist/index.js，端口 4100）
//                   → spawn worker（uv run python -m uvicorn，端口 4101）
//   渲染进程只通过 localhost HTTP 调网关，不直连 worker。
//
// 仅监听 127.0.0.1，避免固定端口冲突；崩溃时按需重启。

import { app, BrowserWindow, ipcMain, safeStorage, type IpcMainInvokeEvent } from 'electron';
import { spawn, type ChildProcess } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createCredentialStore, type CredentialStore } from './credentials.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

// 端口约定（与 server/config.ts、worker/config.py 保持一致）
const GATEWAY_PORT = 4100;
const WORKER_PORT = 4101;

// 资源路径解析：dev 从源码树上溯；打包后从 process.resourcesPath 读取 extraResources。
function resolveResource(rel: string): string {
  if (app.isPackaged) {
    return path.join(process.resourcesPath, rel);
  }
  return path.resolve(__dirname, '../../', rel);
}

let gatewayProc: ChildProcess | null = null;
let workerProc: ChildProcess | null = null;
let mainWindow: BrowserWindow | null = null;
let credentials: CredentialStore | null = null;

/** IPC 只允许来自本应用窗口的调用（preload 是唯一桥梁）。 */
function assertOwnRenderer(event: IpcMainInvokeEvent): void {
  if (!mainWindow || event.sender !== mainWindow.webContents) {
    throw new Error('UNAUTHORIZED_RENDERER');
  }
}

/**
 * 凭证 IPC：渲染进程只在用户输入的瞬间拿到明文，主进程立即加密落盘；
 * 对外只返回 env:XXX 引用名。明文不会进数据库、网关或日志。
 */
function registerCredentialIpc(): void {
  ipcMain.handle('credentials:save', async (event, name: string, key: string) => {
    assertOwnRenderer(event);
    if (!credentials) throw new Error('CREDENTIAL_STORE_NOT_READY');
    return credentials.save(name, key); // 只返回 { name, apiKeyRef }
  });
  ipcMain.handle('credentials:list', async (event) => {
    assertOwnRenderer(event);
    return credentials ? credentials.list() : [];
  });
  ipcMain.handle('credentials:remove', async (event, name: string) => {
    assertOwnRenderer(event);
    if (!credentials) throw new Error('CREDENTIAL_STORE_NOT_READY');
    return credentials.remove(name);
  });
}

function spawnGateway(): ChildProcess {
  // dev：tsx 直接跑 server 源码（无需预编译）；prod：用 server/dist/index.js。
  const serverDir = resolveResource('server');
  const isDev = process.env.VITE_DEV_SERVER_URL != null;
  const cmd = process.execPath;
  const args = isDev
    ? [path.join(serverDir, 'node_modules', 'tsx', 'dist', 'cli.mjs'), 'src/index.ts']
    : [path.join(serverDir, 'dist', 'index.js')];
  const child = spawn(cmd, args, {
    cwd: serverDir,
    env: {
      ...process.env,
      HOST: '127.0.0.1',
      PORT: String(GATEWAY_PORT),
      WORKER_BASE_URL: `http://127.0.0.1:${WORKER_PORT}`,
      NODE_ENV: isDev ? 'development' : 'production',
    },
    stdio: 'inherit',
  });
  child.on('exit', (code) => {
    if (code !== 0 && gatewayProc === child) {
      console.error(`[desktop] gateway exited with code ${code}`);
    }
  });
  return child;
}

async function spawnWorker(): Promise<ChildProcess> {
  const workerDir = resolveResource('worker');
  // 桌面版 SQLite 落 Electron 用户数据目录，避免写入应用安装目录（只读/污染问题）。
  const userDataDir = app.getPath('userData');
  const dbPath = process.env.WORKER_DATABASE_URL
    ? process.env.WORKER_DATABASE_URL
    : `sqlite+aiosqlite:///${path.join(userDataDir, 'vps.db').replace(/\\/g, '/')}`;
  // 唯一解密点：主进程用 DPAPI 解出 Key，仅注入 worker 子进程环境。
  // 明文不经过网关、渲染进程、数据库或日志。
  const injectedKeys = credentials ? await credentials.exportEnv() : {};
  // uv run 管理 Python 环境；--directory 定位 pyproject.toml
  const child = spawn('uv', ['run', '--directory', workerDir, 'python', '-m', 'uvicorn', 'app.main:create_app', '--factory', '--port', String(WORKER_PORT)], {
    cwd: workerDir,
    env: {
      ...process.env,
      ...injectedKeys,
      WORKER_HOST: '127.0.0.1',
      WORKER_PORT: String(WORKER_PORT),
      WORKER_DATABASE_URL: dbPath,
    },
    stdio: 'inherit',
  });
  child.on('exit', (code) => {
    if (code !== 0 && workerProc === child) {
      console.error(`[desktop] worker exited with code ${code}`);
    }
  });
  return child;
}

async function startServices(): Promise<void> {
  gatewayProc = spawnGateway();
  workerProc = await spawnWorker();
}

function stopServices(): void {
  for (const proc of [gatewayProc, workerProc]) {
    if (proc && !proc.killed) {
      proc.kill();
    }
  }
  gatewayProc = null;
  workerProc = null;
}

function createWindow(): void {
  mainWindow = new BrowserWindow({
    width: 1280,
    height: 800,
    webPreferences: {
      preload: path.join(__dirname, 'preload.js'),
      contextIsolation: true,
      nodeIntegration: false,
    },
  });

  // 开发：加载 vite dev server；生产：加载 client 构建产物
  const devUrl = process.env.VITE_DEV_SERVER_URL;
  if (devUrl) {
    void mainWindow.loadURL(devUrl);
  } else {
    const clientIndex = path.join(resolveResource('client'), 'index.html');
    void mainWindow.loadFile(clientIndex);
  }

  mainWindow.on('closed', () => {
    mainWindow = null;
  });
}

app.whenReady().then(async () => {
  // safeStorage 必须在 app ready 之后使用（Windows DPAPI 绑定当前用户）。
  credentials = createCredentialStore({
    safeStorage,
    filePath: path.join(app.getPath('userData'), 'credentials.json'),
  });
  registerCredentialIpc();
  await startServices();
  createWindow();

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    stopServices();
    app.quit();
  }
});

app.on('before-quit', () => {
  stopServices();
});
