import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  api,
  desktopCredentials,
  type AuthScheme,
  type ProtocolDescriptorView,
  type ProviderConfigView,
  type ProviderPresetView,
} from '../../lib/api';

/**
 * 设置页（M5 自定义模式）：
 *  - 理解 / 图像 / 视频三种能力独立选择 provider；只填密钥引用（env:XXX），不收明文。
 *  - 自定义协议：注册 / 测试连接 / 删除；表单来自协议描述符契约，不是硬编码白名单。
 */
export function SettingsPage() {
  const creds = desktopCredentials();
  const [keyName, setKeyName] = useState('LLM_API_KEY');
  const [keyValue, setKeyValue] = useState('');
  const [savedRefs, setSavedRefs] = useState<Array<{ name: string; apiKeyRef: string }>>([]);
  const [configs, setConfigs] = useState<ProviderConfigView[]>([]);
  const [presets, setPresets] = useState<ProviderPresetView[]>([]);
  const [protocols, setProtocols] = useState<ProtocolDescriptorView[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [llmTestResult, setLlmTestResult] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [testResults, setTestResults] = useState<Record<string, string>>({});

  const [role, setRole] = useState('llm');
  const [providerId, setProviderId] = useState('');
  const [model, setModel] = useState('');
  const [baseUrl, setBaseUrl] = useState('');
  const [apiKeyRef, setApiKeyRef] = useState('');

  const [form, setForm] = useState({
    id: '',
    name: '',
    baseUrl: '',
    authScheme: 'bearer' as AuthScheme,
    requestMapping: '{}',
    responseMapping: '{}',
    supportsRefImages: true,
    supportsImageToVideo: false,
    supportsInpainting: false,
    fallbackProtocolIds: '',
  });

  const refresh = useCallback(async () => {
    try {
      const [providerRes, protocolRes] = await Promise.all([
        api.listProviderConfigs(),
        api.listProtocols(),
      ]);
      setConfigs(providerRes.items);
      setPresets(providerRes.presets);
      setProtocols(protocolRes.items);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    void refresh();
    if (creds) void creds.list().then(setSavedRefs).catch((e) => setError(String(e)));
  }, [refresh, creds]);

  async function handleSaveKey() {
    if (!creds || !keyValue.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const ref = await creds.save(keyName, keyValue);
      setKeyValue(''); // 明文只在提交的瞬间存在，不留在组件状态里
      setSavedRefs(await creds.list());
      setNotice(`已加密保存 ${ref.apiKeyRef}；重启应用后 worker 才会拿到该环境变量`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function handleRemoveKey(name: string) {
    if (!creds) return;
    await creds.remove(name);
    setSavedRefs(await creds.list());
  }

  const rolePresets = presets.filter((p) => p.roles.includes(role));
  const current = configs.find((c) => c.role === role);

  // 切换角色时把表单预填为该角色当前配置 / 首个预设
  function chooseRole(next: string) {
    setRole(next);
    const cfg = configs.find((c) => c.role === next);
    const first = presets.find((p) => p.roles.includes(next));
    setProviderId(cfg?.provider ?? first?.id ?? '');
    setModel(cfg && cfg.modelName !== 'unconfigured' ? cfg.modelName : (first?.defaultModels[next] ?? ''));
    setBaseUrl(cfg?.baseUrl ?? '');
    setApiKeyRef(cfg?.apiKeyRef ?? '');
  }

  async function handleSelectProvider() {
    if (!providerId.trim()) {
      setError('请选择 provider');
      return;
    }
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const result = await api.selectProvider({
        role,
        providerId,
        model: model.trim() || undefined,
        baseUrl: baseUrl.trim() || undefined,
        apiKeyRef: apiKeyRef.trim() || undefined,
      });
      setNotice(`${role} → ${result.providerId}（${result.model}），密钥引用：${result.apiKeyRef ?? '未使用'}`);
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function handleTestLlm() {
    setBusy(true);
    setError(null);
    setLlmTestResult(null);
    try {
      const result = await api.testLlm();
      setLlmTestResult(`OK · HTTP ${result.statusCode} · ${result.apiKind}/${result.model} · 回复：${result.reply}`);
    } catch (e) {
      setLlmTestResult(`失败：${e instanceof Error ? e.message : String(e)}`);
    } finally {
      setBusy(false);
    }
  }

  function parseMapping(raw: string, label: string): Record<string, unknown> | null {
    try {
      const value = JSON.parse(raw || '{}') as unknown;
      if (value === null || typeof value !== 'object' || Array.isArray(value)) {
        throw new Error('必须是 JSON 对象');
      }
      return value as Record<string, unknown>;
    } catch (e) {
      setError(`${label} 不是合法 JSON 对象：${e instanceof Error ? e.message : String(e)}`);
      return null;
    }
  }

  async function handleRegister() {
    setError(null);
    setNotice(null);
    const requestMapping = parseMapping(form.requestMapping, '请求映射');
    const responseMapping = parseMapping(form.responseMapping, '响应映射');
    if (!requestMapping || !responseMapping) return;
    if (!form.id.trim() || !form.name.trim() || !form.baseUrl.trim()) {
      setError('协议 ID / 名称 / Base URL 均为必填');
      return;
    }
    setBusy(true);
    try {
      await api.registerProtocol({
        id: form.id.trim(),
        name: form.name.trim(),
        mode: 'custom',
        baseUrl: form.baseUrl.trim(),
        authScheme: form.authScheme,
        requestMapping,
        responseMapping,
        capabilities: {
          supportsRefImages: form.supportsRefImages,
          supportsImageToVideo: form.supportsImageToVideo,
          supportsInpainting: form.supportsInpainting,
        },
        fallbackProtocolIds: form.fallbackProtocolIds
          .split(',')
          .map((s) => s.trim())
          .filter(Boolean),
      });
      setNotice(`自定义协议 ${form.id.trim()} 已注册，可在协议列表中测试连接`);
      setForm((prev) => ({ ...prev, id: '', name: '' }));
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function handleTest(id: string) {
    setBusy(true);
    setError(null);
    try {
      const result = await api.testConnection(id);
      setTestResults((prev) => ({ ...prev, [id]: JSON.stringify(result) }));
    } catch (e) {
      setTestResults((prev) => ({ ...prev, [id]: `失败：${e instanceof Error ? e.message : String(e)}` }));
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete(id: string) {
    setBusy(true);
    setError(null);
    try {
      await api.unregisterProtocol(id);
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div style={{ maxWidth: 880, margin: '0 auto', padding: 24 }}>
      <p><Link to="/">← 返回工作台</Link> · <Link to="/runs">运行记录</Link></p>
      <h1>设置：自定义模式</h1>
      <p style={{ color: '#666' }}>
        理解 / 图像 / 视频三种能力独立接入。明文 Key 永不经过本页：这里只填写环境变量引用名（如 <code>env:IMAGE_API_KEY</code>）。
      </p>

      {creds ? (
        <section style={{ marginBottom: 24, padding: 12, border: '1px solid #ddd', borderRadius: 4 }}>
          <h2>本机 API Key（加密保存）</h2>
          <p style={{ color: '#666', fontSize: 12 }}>
            明文只经主进程 DPAPI 加密后落盘；下方选择 provider 时只填引用名。保存后需重启应用，worker 才会拿到新环境变量。
          </p>
          <label>
            变量名：
            <select value={keyName} onChange={(e) => setKeyName(e.target.value)}>
              <option value="LLM_API_KEY">LLM_API_KEY</option>
              <option value="IMAGE_API_KEY">IMAGE_API_KEY</option>
              <option value="VIDEO_API_KEY">VIDEO_API_KEY</option>
            </select>
          </label>{' '}
          <label>
            Key：
            <input type="password" value={keyValue} onChange={(e) => setKeyValue(e.target.value)} size={40} placeholder="粘贴一次，不回显" />
          </label>{' '}
          <button onClick={() => void handleSaveKey()} disabled={busy || !keyValue.trim()}>加密保存</button>
          {savedRefs.length > 0 && (
            <ul style={{ marginTop: 8 }}>
              {savedRefs.map((r) => (
                <li key={r.name}>
                  {r.apiKeyRef}{' '}
                  <button onClick={() => void handleRemoveKey(r.name)} disabled={busy}>删除</button>
                </li>
              ))}
            </ul>
          )}
        </section>
      ) : (
        <p style={{ color: '#666', background: '#fffbe6', padding: 12 }}>
          Web / 开发模式没有本机凭证库：请在<strong>启动 worker 的终端</strong>里先设置环境变量（如 <code>$env:LLM_API_KEY='...'</code>），再启动 worker；设置页只填引用名 <code>env:LLM_API_KEY</code>。
        </p>
      )}

      <section style={{ marginBottom: 32 }}>
        <h2>能力分层配置</h2>
        <table style={{ width: '100%', borderCollapse: 'collapse', marginBottom: 12 }}>
          <thead>
            <tr style={{ textAlign: 'left' }}>
              <th>角色</th><th>当前 provider</th><th>模型</th><th>密钥引用</th><th>状态</th>
            </tr>
          </thead>
          <tbody>
            {configs.map((c) => (
              <tr key={c.role}>
                <td>{c.role}</td><td>{c.provider}</td><td>{c.modelName}</td>
                <td>{c.apiKeyRef ?? '—'}</td><td>{c.enabled ? '已启用' : 'mock 回退'}</td>
              </tr>
            ))}
          </tbody>
        </table>

        <div style={{ background: '#f7f7f7', padding: 12, borderRadius: 4 }}>
          <label>
            角色：
            <select value={role} onChange={(e) => chooseRole(e.target.value)}>
              <option value="llm">理解（LLM）</option>
              <option value="image">图像</option>
              <option value="video">视频</option>
            </select>
          </label>{' '}
          <label>
            provider：
            <select value={providerId} onChange={(e) => setProviderId(e.target.value)}>
              <option value="">（选择…）</option>
              {rolePresets.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </label>{' '}
          <label>模型：<input value={model} onChange={(e) => setModel(e.target.value)} size={20} /></label>{' '}
          <label>Base URL：<input value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} size={24} /></label>{' '}
          <label>密钥引用：<input value={apiKeyRef} onChange={(e) => setApiKeyRef(e.target.value)} placeholder="env:IMAGE_API_KEY" size={22} /></label>{' '}
          <button onClick={() => void handleSelectProvider()} disabled={busy}>保存选择</button>{' '}
          <button onClick={() => void handleTestLlm()} disabled={busy}>测试 LLM Key</button>
          {llmTestResult && <pre style={{ whiteSpace: 'pre-wrap', fontSize: 12 }}>{llmTestResult}</pre>}
          <p style={{ color: '#999', fontSize: 12 }}>
            当前角色能力：{current?.capabilities.join(', ') || '—'}
            {providerId && rolePresets.find((p) => p.id === providerId)?.note
              && ` · ${rolePresets.find((p) => p.id === providerId)?.note}`}
          </p>
        </div>
      </section>

      <section>
        <h2>自定义协议</h2>
        <p style={{ color: '#666' }}>
          可编辑模板：填写 Base URL、鉴权方式、请求/响应映射、能力声明与单价；注册后可「测试连接」。
        </p>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8, marginBottom: 12 }}>
          <label>协议 ID：<input value={form.id} onChange={(e) => setForm({ ...form, id: e.target.value })} /></label>
          <label>名称：<input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
          <label>
            Base URL：<input value={form.baseUrl} onChange={(e) => setForm({ ...form, baseUrl: e.target.value })} />
          </label>
          <label>
            鉴权：
            <select value={form.authScheme} onChange={(e) => setForm({ ...form, authScheme: e.target.value as AuthScheme })}>
              <option value="bearer">bearer</option>
              <option value="header">header</option>
              <option value="none">none</option>
            </select>
          </label>
          <label>备用协议链（逗号分隔）：
            <input value={form.fallbackProtocolIds} onChange={(e) => setForm({ ...form, fallbackProtocolIds: e.target.value })} />
          </label>
          <div>
            <label><input type="checkbox" checked={form.supportsRefImages} onChange={(e) => setForm({ ...form, supportsRefImages: e.target.checked })} /> 支持参考图</label>{' '}
            <label><input type="checkbox" checked={form.supportsImageToVideo} onChange={(e) => setForm({ ...form, supportsImageToVideo: e.target.checked })} /> 图生视频</label>{' '}
            <label><input type="checkbox" checked={form.supportsInpainting} onChange={(e) => setForm({ ...form, supportsInpainting: e.target.checked })} /> 局部重绘</label>
          </div>
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 8 }}>
          <label>请求映射（JSON）：
            <textarea rows={5} value={form.requestMapping} onChange={(e) => setForm({ ...form, requestMapping: e.target.value })} style={{ width: '100%', fontFamily: 'monospace' }} />
          </label>
          <label>响应映射（JSON）：
            <textarea rows={5} value={form.responseMapping} onChange={(e) => setForm({ ...form, responseMapping: e.target.value })} style={{ width: '100%', fontFamily: 'monospace' }} />
          </label>
        </div>
        <button onClick={() => void handleRegister()} disabled={busy} style={{ marginTop: 8 }}>注册协议</button>

        <h3>协议列表（{protocols.length}）</h3>
        {protocols.length === 0 ? (
          <p style={{ color: '#999' }}>暂无协议</p>
        ) : (
          <ul>
            {protocols.map((p) => (
              <li key={p.id} style={{ marginBottom: 8 }}>
                <strong>{p.name}</strong>（{p.id}，{p.mode}，{p.authScheme}）— {p.baseUrl}
                {' '}
                <button onClick={() => void handleTest(p.id)} disabled={busy}>测试连接</button>
                {p.mode === 'custom' && (
                  <button onClick={() => void handleDelete(p.id)} disabled={busy} style={{ marginLeft: 6 }}>删除</button>
                )}
                {testResults[p.id] && <pre style={{ whiteSpace: 'pre-wrap', fontSize: 12 }}>{testResults[p.id]}</pre>}
              </li>
            ))}
          </ul>
        )}
      </section>

      {notice && <p style={{ color: '#070' }}>{notice}</p>}
      {error && <p style={{ color: '#c00' }}>错误：{error}</p>}
    </div>
  );
}
