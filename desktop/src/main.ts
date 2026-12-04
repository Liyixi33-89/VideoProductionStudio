// Electron 主进程：拉起 TS 网关 + Python worker 两个本地服务，管理窗口生命周期。
//
// 进程模型（对应 tech-stack.md §4.2）：
//   Electron 主进程 → spawn gateway（node server/dist/index.js，端口 4100）
//                   → spawn worker（uv run python -m uvicorn，端口 4101）
//   渲染进程只通过 localhost HTTP 调网关，不直连 worker。
//
// 仅监听 127.0.0.1，避免固定端口冲突；崩溃时按需重启。

import { app, BrowserWindow } from 'electron';
import { spawn, type ChildProcess } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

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

function spawnWorker(): ChildProcess {
  const workerDir = resolveResource('worker');
  // 桌面版 SQLite 落 Electron 用户数据目录，避免写入应用安装目录（只读/污染问题）。
  const userDataDir = app.getPath('userData');
  const dbPath = process.env.WORKER_DATABASE_URL
    ? process.env.WORKER_DATABASE_URL
    : `sqlite+aiosqlite:///${path.join(userDataDir, 'vps.db').replace(/\\/g, '/')}`;
  // uv run 管理 Python 环境；--directory 定位 pyproject.toml
  const child = spawn('uv', ['run', '--directory', workerDir, 'python', '-m', 'uvicorn', 'app.main:create_app', '--factory', '--port', String(WORKER_PORT)], {
    cwd: workerDir,
    env: {
      ...process.env,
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

function startServices(): void {
  gatewayProc = spawnGateway();
  workerProc = spawnWorker();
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

app.whenReady().then(() => {
  startServices();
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
