// preload：contextBridge 暴露最小安全 API。
// 渲染进程通过 localhost HTTP 调网关，preload 只提供端口信息与少量本机能力。

import { contextBridge } from 'electron';

contextBridge.exposeInMainWorld('vps', {
  gatewayPort: 4100,
  workerPort: 4101,
  platform: process.platform,
  versions: {
    node: process.versions.node,
    electron: process.versions.electron,
    chrome: process.versions.chrome,
  },
});
