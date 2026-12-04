// Electron 主进程凭证库：用 safeStorage（Windows DPAPI）加密 API Key 落盘。
// 明文只存在于「用户输入的瞬间」和「spawn worker 时的环境变量」；
// 渲染进程、TS 网关、数据库、日志、事件里都只能看到 env:XXX 引用名。
//
// 与 worker/app/modules/protocols/resolver.py 对齐：
//   POST /config/providers/select { apiKeyRef: "env:IMAGE_API_KEY" }
//   → resolver 从进程环境变量里取真实值。

import { promises as fs } from 'node:fs';
import path from 'node:path';

/** Electron safeStorage 的最小接口，便于单测注入。 */
export interface SafeStorageLike {
  isEncryptionAvailable(): boolean;
  encryptString(value: string): Uint8Array;
  decryptString(value: Uint8Array): string;
}

export interface CredentialRef {
  name: string;
  apiKeyRef: string;
}

export interface CredentialStore {
  save(name: string, plaintext: string): Promise<CredentialRef>;
  list(): Promise<CredentialRef[]>;
  remove(name: string): Promise<boolean>;
  has(name: string): Promise<boolean>;
  /** 仅主进程 spawn worker 时调用；返回明文 Map，绝不外发/落日志。 */
  exportEnv(): Promise<Record<string, string>>;
}

export interface CredentialStoreOptions {
  safeStorage: SafeStorageLike;
  filePath: string;
}

// 只允许注入 API Key 类变量，避免通过 IPC 覆盖 PATH / NODE_OPTIONS 等进程变量。
const KEY_NAME_RE = /^[A-Z][A-Z0-9_]*_API_KEY$/;
const ENV_REF_RE = /^env:([A-Z][A-Z0-9_]*_API_KEY)$/;

export function assertKeyEnvName(name: string): string {
  const value = name.trim();
  if (!KEY_NAME_RE.test(value)) {
    throw new Error('INVALID_KEY_NAME: use an uppercase *_API_KEY env name');
  }
  return value;
}

export function parseApiKeyRef(ref: string): string | null {
  const match = ENV_REF_RE.exec(ref.trim());
  return match ? match[1] : null;
}

function toRef(name: string): CredentialRef {
  return { name, apiKeyRef: `env:${name}` };
}

export function createCredentialStore(options: CredentialStoreOptions): CredentialStore {
  const { safeStorage, filePath } = options;

  async function readAll(): Promise<Record<string, string>> {
    try {
      const raw = await fs.readFile(filePath, 'utf8');
      const parsed: unknown = JSON.parse(raw);
      if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) return {};
      const result: Record<string, string> = {};
      for (const [key, value] of Object.entries(parsed as Record<string, unknown>)) {
        if (typeof value === 'string' && KEY_NAME_RE.test(key)) result[key] = value;
      }
      return result;
    } catch (error) {
      if ((error as NodeJS.ErrnoException).code === 'ENOENT') return {};
      throw new Error('CREDENTIAL_FILE_UNREADABLE');
    }
  }

  async function writeAll(values: Record<string, string>): Promise<void> {
    await fs.mkdir(path.dirname(filePath), { recursive: true });
    const temp = `${filePath}.${process.pid}.tmp`;
    await fs.writeFile(temp, JSON.stringify(values), { mode: 0o600, encoding: 'utf8' });
    await fs.rename(temp, filePath);
    try {
      await fs.chmod(filePath, 0o600);
    } catch {
      // Windows 上 chmod 权限语义有限；真正的保护是 DPAPI 加密。
    }
  }

  function encrypt(plaintext: string): string {
    if (!safeStorage.isEncryptionAvailable()) {
      throw new Error('SAFE_STORAGE_UNAVAILABLE');
    }
    return Buffer.from(safeStorage.encryptString(plaintext)).toString('base64');
  }

  function decrypt(stored: string): string {
    return safeStorage.decryptString(Buffer.from(stored, 'base64'));
  }

  return {
    async save(name, plaintext) {
      const key = assertKeyEnvName(name);
      if (!plaintext || !plaintext.trim()) throw new Error('EMPTY_API_KEY');
      const values = await readAll();
      values[key] = encrypt(plaintext.trim());
      await writeAll(values);
      return toRef(key);
    },

    async list() {
      return Object.keys(await readAll()).map(toRef);
    },

    async has(name) {
      return Object.prototype.hasOwnProperty.call(await readAll(), assertKeyEnvName(name));
    },

    async remove(name) {
      const key = assertKeyEnvName(name);
      const values = await readAll();
      if (!Object.prototype.hasOwnProperty.call(values, key)) return false;
      delete values[key];
      await writeAll(values);
      return true;
    },

    async exportEnv() {
      const values = await readAll();
      const env: Record<string, string> = {};
      for (const [name, stored] of Object.entries(values)) {
        env[name] = decrypt(stored);
      }
      return env;
    },
  };
}
