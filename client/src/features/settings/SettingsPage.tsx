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
import { Button } from '../../components/ui/button';
import { Input } from '../../components/ui/input';
import { Textarea } from '../../components/ui/textarea';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../../components/ui/card';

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

  // 决策 #37：前端直填 Key（worker Fernet 加密落库）
  const [directProtocolId, setDirectProtocolId] = useState('');
  const [directKey, setDirectKey] = useState('');
  const [directModel, setDirectModel] = useState('');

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
      setKeyValue('');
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

  async function handleSaveDirectKey() {
    if (!directProtocolId.trim() || !directKey.trim()) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const result = await api.saveApiKey(directProtocolId.trim(), directKey, directModel.trim());
      setDirectKey(''); // 明文只存在提交瞬间
      setNotice(
        `已加密保存 ${directProtocolId.trim()} 的 Key${result.persistent ? '' : '（未设 WORKER_MASTER_KEY，仅本机可解密）'}`
      );
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const rolePresets = presets.filter((p) => p.roles.includes(role));
  const current = configs.find((c) => c.role === role);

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

  const field = 'flex h-9 w-full rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring';

  return (
    <div className="mx-auto max-w-4xl space-y-6 p-6">
      <nav className="flex gap-4 text-sm">
        <Link to="/" className="text-primary hover:underline">← 返回工作台</Link>
        <Link to="/runs" className="text-primary hover:underline">运行记录</Link>
      </nav>

      <header className="space-y-2">
        <h1 className="text-2xl font-semibold tracking-tight">设置：自定义模式</h1>
        <p className="text-sm text-muted-foreground">
          理解 / 图像 / 视频三种能力独立接入。明文 Key 永不经过本页：这里只填写环境变量引用名（如 <code className="rounded bg-muted px-1">env:IMAGE_API_KEY</code>）。
        </p>
      </header>

      {/* 本机凭证 */}
      <Card>
        <CardHeader>
          <CardTitle>本机 API Key（加密保存）</CardTitle>
          <CardDescription>
            明文只经主进程 DPAPI 加密后落盘；下方选择 provider 时只填引用名。
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          {creds ? (
            <>
              <div className="flex flex-wrap items-center gap-2">
                <select value={keyName} onChange={(e) => setKeyName(e.target.value)} className={field}>
                  <option value="LLM_API_KEY">LLM_API_KEY</option>
                  <option value="IMAGE_API_KEY">IMAGE_API_KEY</option>
                  <option value="VIDEO_API_KEY">VIDEO_API_KEY</option>
                </select>
                <Input
                  type="password"
                  value={keyValue}
                  onChange={(e) => setKeyValue(e.target.value)}
                  placeholder="粘贴一次，不回显"
                  className="max-w-xs"
                />
                <Button onClick={() => void handleSaveKey()} disabled={busy || !keyValue.trim()}>
                  加密保存
                </Button>
              </div>
              {savedRefs.length > 0 && (
                <ul className="space-y-1 text-sm">
                  {savedRefs.map((r) => (
                    <li key={r.name} className="flex items-center gap-2">
                      <span className="font-mono text-xs">{r.apiKeyRef}</span>
                      <Button variant="ghost" size="sm" onClick={() => void handleRemoveKey(r.name)} disabled={busy}>
                        删除
                      </Button>
                    </li>
                  ))}
                </ul>
              )}
            </>
          ) : (
            <p className="text-sm text-warning">
              Web / 开发模式没有本机凭证库：请在<strong>启动 worker 的终端</strong>里先设置环境变量，再启动 worker；设置页只填引用名 <code className="rounded bg-muted px-1">env:LLM_API_KEY</code>。
            </p>
          )}

          {/* 决策 #37：直填 Key（worker Fernet 加密落库，重启后仍可用） */}
          <div className="border-t pt-3">
            <p className="mb-2 text-sm font-medium">直接填写 API Key（加密落库，重启不丢）</p>
            <div className="flex flex-wrap items-center gap-2">
              <Input
                value={directProtocolId}
                onChange={(e) => setDirectProtocolId(e.target.value)}
                placeholder="协议 ID（如 anthropic-compatible）"
                className="w-56"
              />
              <Input
                type="password"
                value={directKey}
                onChange={(e) => setDirectKey(e.target.value)}
                placeholder="API Key（粘贴一次，不回显）"
                className="w-64"
              />
              <Input
                value={directModel}
                onChange={(e) => setDirectModel(e.target.value)}
                placeholder="模型（可选）"
                className="w-40"
              />
              <Button onClick={() => void handleSaveDirectKey()} disabled={busy || !directProtocolId.trim() || !directKey.trim()}>
                加密保存
              </Button>
            </div>
            <p className="mt-2 text-xs text-muted-foreground">
              明文只经 worker 加密后落库，绝不明文存储、不回显。未设 <code className="rounded bg-muted px-1">WORKER_MASTER_KEY</code> 时密文仅本机可解密。
            </p>
          </div>
        </CardContent>
      </Card>

      {/* 能力分层配置 */}
      <Card>
        <CardHeader>
          <CardTitle>能力分层配置</CardTitle>
          <CardDescription>理解 / 图像 / 视频三种能力独立选择 provider</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b text-left">
                  <th className="h-10 px-2 font-medium text-muted-foreground">角色</th>
                  <th className="h-10 px-2 font-medium text-muted-foreground">当前 provider</th>
                  <th className="h-10 px-2 font-medium text-muted-foreground">模型</th>
                  <th className="h-10 px-2 font-medium text-muted-foreground">密钥引用</th>
                  <th className="h-10 px-2 font-medium text-muted-foreground">状态</th>
                </tr>
              </thead>
              <tbody>
                {configs.map((c) => (
                  <tr key={c.role} className="border-b">
                    <td className="p-2">{c.role}</td>
                    <td className="p-2">{c.provider}</td>
                    <td className="p-2">{c.modelName}</td>
                    <td className="p-2 font-mono text-xs">{c.apiKeyRef ?? '—'}</td>
                    <td className="p-2">{c.enabled ? '已启用' : 'mock 回退'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <select value={role} onChange={(e) => chooseRole(e.target.value)} className={field}>
              <option value="llm">理解（LLM）</option>
              <option value="image">图像</option>
              <option value="video">视频</option>
            </select>
            <select value={providerId} onChange={(e) => setProviderId(e.target.value)} className={field}>
              <option value="">（选择…）</option>
              {rolePresets.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
            <Input value={model} onChange={(e) => setModel(e.target.value)} placeholder="模型" className="w-40" />
            <Input value={baseUrl} onChange={(e) => setBaseUrl(e.target.value)} placeholder="Base URL" className="w-56" />
            <Input value={apiKeyRef} onChange={(e) => setApiKeyRef(e.target.value)} placeholder="env:IMAGE_API_KEY" className="w-48" />
            <Button onClick={() => void handleSelectProvider()} disabled={busy}>保存选择</Button>
            <Button variant="outline" onClick={() => void handleTestLlm()} disabled={busy}>测试 LLM Key</Button>
          </div>
          {llmTestResult && <pre className="whitespace-pre-wrap text-xs">{llmTestResult}</pre>}
          <p className="text-xs text-muted-foreground">
            当前角色能力：{current?.capabilities.join(', ') || '—'}
            {providerId && rolePresets.find((p) => p.id === providerId)?.note
              && ` · ${rolePresets.find((p) => p.id === providerId)?.note}`}
          </p>
        </CardContent>
      </Card>

      {/* 自定义协议 */}
      <Card>
        <CardHeader>
          <CardTitle>自定义协议</CardTitle>
          <CardDescription>
            可编辑模板：填写 Base URL、鉴权方式、请求/响应映射、能力声明与单价；注册后可「测试连接」。
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <label className="text-sm">协议 ID：<Input value={form.id} onChange={(e) => setForm({ ...form, id: e.target.value })} /></label>
            <label className="text-sm">名称：<Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
            <label className="text-sm">
              Base URL：<Input value={form.baseUrl} onChange={(e) => setForm({ ...form, baseUrl: e.target.value })} />
            </label>
            <label className="text-sm">
              鉴权：
              <select value={form.authScheme} onChange={(e) => setForm({ ...form, authScheme: e.target.value as AuthScheme })} className={field}>
                <option value="bearer">bearer</option>
                <option value="header">header</option>
                <option value="none">none</option>
              </select>
            </label>
            <label className="text-sm">
              备用协议链（逗号分隔）：<Input value={form.fallbackProtocolIds} onChange={(e) => setForm({ ...form, fallbackProtocolIds: e.target.value })} />
            </label>
            <div className="flex flex-wrap items-center gap-3 text-sm">
              <label className="flex items-center gap-1.5">
                <input type="checkbox" checked={form.supportsRefImages} onChange={(e) => setForm({ ...form, supportsRefImages: e.target.checked })} /> 参考图
              </label>
              <label className="flex items-center gap-1.5">
                <input type="checkbox" checked={form.supportsImageToVideo} onChange={(e) => setForm({ ...form, supportsImageToVideo: e.target.checked })} /> 图生视频
              </label>
              <label className="flex items-center gap-1.5">
                <input type="checkbox" checked={form.supportsInpainting} onChange={(e) => setForm({ ...form, supportsInpainting: e.target.checked })} /> 局部重绘
              </label>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
            <label className="text-sm">请求映射（JSON）：<Textarea rows={5} value={form.requestMapping} onChange={(e) => setForm({ ...form, requestMapping: e.target.value })} className="font-mono" /></label>
            <label className="text-sm">响应映射（JSON）：<Textarea rows={5} value={form.responseMapping} onChange={(e) => setForm({ ...form, responseMapping: e.target.value })} className="font-mono" /></label>
          </div>
          <Button onClick={() => void handleRegister()} disabled={busy}>注册协议</Button>

          <div>
            <h3 className="mb-2 text-sm font-medium">协议列表（{protocols.length}）</h3>
            {protocols.length === 0 ? (
              <p className="text-sm text-muted-foreground">暂无协议</p>
            ) : (
              <ul className="space-y-2">
                {protocols.map((p) => (
                  <li key={p.id} className="flex flex-wrap items-center gap-2 text-sm">
                    <strong className="font-medium">{p.name}</strong>
                    <span className="font-mono text-xs text-muted-foreground">({p.id}，{p.mode}，{p.authScheme})</span>
                    <span className="text-xs text-muted-foreground">{p.baseUrl}</span>
                    <Button variant="outline" size="sm" onClick={() => void handleTest(p.id)} disabled={busy}>测试连接</Button>
                    {p.mode === 'custom' && (
                      <Button variant="ghost" size="sm" onClick={() => void handleDelete(p.id)} disabled={busy}>删除</Button>
                    )}
                    {testResults[p.id] && <pre className="w-full whitespace-pre-wrap text-xs">{testResults[p.id]}</pre>}
                  </li>
                ))}
              </ul>
            )}
          </div>
        </CardContent>
      </Card>

      {notice && <p className="text-sm text-success">{notice}</p>}
      {error && <p className="text-sm text-destructive" role="alert">错误：{error}</p>}
    </div>
  );
}
