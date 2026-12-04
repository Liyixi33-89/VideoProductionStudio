import assert from 'node:assert/strict';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { test } from 'node:test';
import {
  createCredentialStore,
  parseApiKeyRef,
  type SafeStorageLike,
} from './credentials.js';

const fakeSafeStorage: SafeStorageLike = {
  isEncryptionAvailable: () => true,
  encryptString: (value) => Buffer.from(`dpapi:${value}`, 'utf8'),
  decryptString: (value) => Buffer.from(value).toString('utf8').replace(/^dpapi:/, ''),
};

async function setup() {
  const dir = await mkdtemp(path.join(tmpdir(), 'vps-creds-'));
  const filePath = path.join(dir, 'credentials.json');
  const store = createCredentialStore({ safeStorage: fakeSafeStorage, filePath });
  return { dir, filePath, store };
}

test('save 加密落盘，list 只暴露 env:XXX 引用，exportEnv 才解出明文', async () => {
  const { dir, filePath, store } = await setup();
  try {
    const ref = await store.save('IMAGE_API_KEY', 'sk-real-secret-value');
    assert.deepEqual(ref, { name: 'IMAGE_API_KEY', apiKeyRef: 'env:IMAGE_API_KEY' });

    const onDisk = await readFile(filePath, 'utf8');
    assert.ok(!onDisk.includes('sk-real-secret-value'), '磁盘上不能有明文 Key');
    assert.ok(onDisk.includes('ZHBhcGk6'), '应存 DPAPI 密文的 base64');

    const listed = await store.list();
    assert.deepEqual(listed, [ref]);
    assert.ok(!JSON.stringify(listed).includes('sk-real-secret-value'));

    const env = await store.exportEnv();
    assert.deepEqual(env, { IMAGE_API_KEY: 'sk-real-secret-value' });
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});

test('只允许 *_API_KEY 环境变量名，拒绝覆盖 PATH 等进程变量', async () => {
  const { dir, store } = await setup();
  try {
    await assert.rejects(() => store.save('PATH', '/malicious'), /INVALID_KEY_NAME/);
    await assert.rejects(() => store.save('IMAGE_API_KEY;calc', 'x'), /INVALID_KEY_NAME/);
    assert.equal(parseApiKeyRef('env:VIDEO_API_KEY'), 'VIDEO_API_KEY');
    assert.equal(parseApiKeyRef('sk-plaintext'), null);
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});

test('remove 删除凭证；safeStorage 不可用时拒绝保存且不落盘', async () => {
  const { dir, filePath, store } = await setup();
  try {
    await store.save('LLM_API_KEY', 'k1');
    assert.equal(await store.remove('LLM_API_KEY'), true);
    assert.equal(await store.remove('LLM_API_KEY'), false);
    assert.deepEqual(await store.list(), []);

    const unavailable = createCredentialStore({
      safeStorage: { ...fakeSafeStorage, isEncryptionAvailable: () => false },
      filePath,
    });
    await assert.rejects(() => unavailable.save('IMAGE_API_KEY', 'k2'), /SAFE_STORAGE_UNAVAILABLE/);
    assert.ok(!(await readFile(filePath, 'utf8')).includes('k2'));
  } finally {
    await rm(dir, { recursive: true, force: true });
  }
});
