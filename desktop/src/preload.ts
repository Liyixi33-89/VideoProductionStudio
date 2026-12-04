// preload：contextBridge 暴露最小安全 API。
// 渲染进程通过 localhost HTTP 调网关，preload 只提供端口信息与少量本机能力。

import { contextBridge, ipcRenderer } from 'electron';

/**
 * 只暴露凭证引用操作：渲染进程可以提交一次明文让主进程加密，
 * 但永远读不到已保存的 Key（list 只返回 env:XXX 引用名）。
 */
contextBridge.exposeInMainWorld('vps', {
  gatewayPort: 4100,
  workerPort: 4101,
  platform: process.platform,
  versions: {
    node: process.versions.node,
    electron: process.versions.electron,
    chrome: process.versions.chrome,
  },
  credentials: {
    save: (name: string, key: string) =>
      ipcRenderer.invoke('credentials:save', name, key) as Promise<{ name: string; apiKeyRef: string }>,
    list: () => ipcRenderer.invoke('credentials:list') as Promise<Array<{ name: string; apiKeyRef: string }>>,
    remove: (name: string) => ipcRenderer.invoke('credentials:remove', name) as Promise<boolean>,
  },
});
