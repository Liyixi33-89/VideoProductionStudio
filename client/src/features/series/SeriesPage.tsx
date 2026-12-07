import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  api,
  type BatchResult,
  type ReuseContext,
  type SeriesConsistency,
  type SeriesDetail,
  type SeriesView,
  type VisualStyleView,
} from '../../lib/api';
import { Button } from '../../components/ui/button';
import { Input } from '../../components/ui/input';
import { Card, CardContent, CardHeader, CardTitle } from '../../components/ui/card';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '../../components/ui/table';

/**
 * 系列化生产（M6 / FR-12）：
 *  - 系列持有统一画风与资产库；剧集独立分镜但共享角色/场景锚点。
 *  - 按集批量生成（只为已 APPROVED 规格建 run）与批量导出（复制已有真实产物落盘，不重新生成）。
 *  - 导出附带跨集一致性校验报告（画风/角色锚点/身份板复用）。
 */
export function SeriesPage() {
  const [series, setSeries] = useState<SeriesView[]>([]);
  const [styles, setStyles] = useState<VisualStyleView[]>([]);
  const [selectedId, setSelectedId] = useState('');
  const [detail, setDetail] = useState<SeriesDetail | null>(null);
  const [reuse, setReuse] = useState<ReuseContext | null>(null);
  const [consistency, setConsistency] = useState<SeriesConsistency | null>(null);
  const [aspectRatio, setAspectRatio] = useState<'16:9' | '9:16'>('16:9');
  const [results, setResults] = useState<BatchResult[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [newSeries, setNewSeries] = useState({ title: '', genre: '', style: 'anime-clean' });
  const [episode, setEpisode] = useState({ index: '1', title: '', synopsis: '' });
  const [prop, setProp] = useState({
    kind: 'prop',
    name: '',
    description: '',
    referenceImageUrl: '',
    tags: '',
  });

  const refreshList = useCallback(async () => {
    try {
      const res = await api.listSeries();
      setSeries(res.items);
      setSelectedId((prev) => prev || res.items[0]?.id || '');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  const refreshDetail = useCallback(async (id: string) => {
    try {
      const [d, r, c] = await Promise.all([
        api.getSeries(id),
        api.getReuseContext(id),
        api.getSeriesConsistency(id),
      ]);
      setDetail(d);
      setReuse(r);
      setConsistency(c);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    void refreshList();
    api.listStyles()
      .then((res) => {
        setStyles(res.items);
        if (res.items[0]) setNewSeries((prev) => ({ ...prev, style: res.items[0]!.id }));
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [refreshList]);

  useEffect(() => {
    if (selectedId) void refreshDetail(selectedId);
  }, [selectedId, refreshDetail]);

  async function handleCreateSeries() {
    if (!newSeries.title.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const created = await api.createSeries({
        title: newSeries.title.trim(),
        genre: newSeries.genre.trim(),
        style: newSeries.style,
      });
      setNotice(`系列已创建：${created.title}`);
      await refreshList();
      setSelectedId(created.id);
      setNewSeries((prev) => ({ ...prev, title: '', genre: '' }));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function handleCreateEpisode() {
    if (!selectedId || !episode.title.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await api.createEpisode(selectedId, {
        index: Number(episode.index),
        title: episode.title.trim(),
        synopsis: episode.synopsis.trim(),
      });
      await refreshDetail(selectedId);
      setEpisode((prev) => ({ ...prev, index: String(Number(prev.index) + 1), title: '', synopsis: '' }));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function handleCreateProp() {
    if (!selectedId || !prop.name.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await api.createProp(selectedId, {
        kind: prop.kind,
        name: prop.name.trim(),
        description: prop.description.trim(),
        referenceImageUrl: prop.referenceImageUrl.trim() || null,
        tags: prop.tags.split(',').map((t) => t.trim()).filter(Boolean),
      });
      await refreshDetail(selectedId);
      setProp((prev) => ({ ...prev, name: '', description: '', referenceImageUrl: '', tags: '' }));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function handleBatch(action: 'generate' | 'export') {
    if (!selectedId) return;
    setBusy(true);
    setError(null);
    setResults(null);
    try {
      const res = await api.batchSeries(selectedId, action, aspectRatio);
      setResults(res.items);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const field = 'flex h-9 w-full rounded-md border border-input bg-transparent px-3 py-1 text-sm shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring';

  return (
    <div className="mx-auto max-w-5xl space-y-6 p-6">
      <nav className="flex gap-4 text-sm">
        <Link to="/" className="text-primary hover:underline">← 返回工作台</Link>
        <Link to="/settings" className="text-primary hover:underline">设置</Link>
        <Link to="/runs" className="text-primary hover:underline">运行记录</Link>
      </nav>

      <header className="space-y-2">
        <h1 className="text-2xl font-semibold tracking-tight">系列化生产</h1>
        <p className="text-sm text-muted-foreground">
          系列统一画风与资产库；剧集独立分镜但跨集复用角色/场景锚点。按集批量生成只处理已有已批准规格的剧集，逐镜审批门不变。
        </p>
      </header>

      {/* 创建系列 */}
      <Card>
        <CardHeader>
          <CardTitle>创建系列</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-wrap items-center gap-2">
          <Input value={newSeries.title} onChange={(e) => setNewSeries({ ...newSeries, title: e.target.value })} placeholder="标题" className="w-48" />
          <Input value={newSeries.genre} onChange={(e) => setNewSeries({ ...newSeries, genre: e.target.value })} placeholder="类型" className="w-40" />
          <select value={newSeries.style} onChange={(e) => setNewSeries({ ...newSeries, style: e.target.value })} className={field + ' w-56'}>
            {styles.map((s) => <option key={s.id} value={s.id}>{s.name}（{s.id}）</option>)}
          </select>
          <Button onClick={() => void handleCreateSeries()} disabled={busy || !newSeries.title.trim()}>创建</Button>
        </CardContent>
      </Card>

      {/* 系列列表 */}
      <Card>
        <CardHeader>
          <CardTitle>系列列表（{series.length}）</CardTitle>
        </CardHeader>
        <CardContent>
          <select value={selectedId} onChange={(e) => setSelectedId(e.target.value)} className={field + ' min-w-80'}>
            <option value="">（选择系列…）</option>
            {series.map((s) => (
              <option key={s.id} value={s.id}>{s.title} — {s.style}（{s.status}）</option>
            ))}
          </select>
        </CardContent>
      </Card>

      {detail && (
        <>
          {/* 剧集 */}
          <Card>
            <CardHeader>
              <CardTitle>剧集（{detail.episodes.length}）</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              {detail.episodes.length === 0 ? (
                <p className="text-sm text-muted-foreground">暂无剧集</p>
              ) : (
                <Table>
                  <TableHeader>
                    <TableRow>
                      <TableHead>集数</TableHead>
                      <TableHead>标题</TableHead>
                      <TableHead>关联项目</TableHead>
                      <TableHead>状态</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {detail.episodes.map((e) => (
                      <TableRow key={e.id}>
                        <TableCell>{e.index}</TableCell>
                        <TableCell>{e.title}</TableCell>
                        <TableCell className="font-mono text-xs">{e.projectId}</TableCell>
                        <TableCell>{e.status}</TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              )}
              <div className="flex flex-wrap items-center gap-2">
                <Input value={episode.index} onChange={(e) => setEpisode({ ...episode, index: e.target.value })} className="w-20" placeholder="集数" />
                <Input value={episode.title} onChange={(e) => setEpisode({ ...episode, title: e.target.value })} placeholder="标题" className="w-48" />
                <Input value={episode.synopsis} onChange={(e) => setEpisode({ ...episode, synopsis: e.target.value })} placeholder="梗概" className="w-72" />
                <Button variant="secondary" onClick={() => void handleCreateEpisode()} disabled={busy}>添加剧集</Button>
              </div>
            </CardContent>
          </Card>

          {/* 跨集复用上下文 */}
          <Card>
            <CardHeader>
              <CardTitle>跨集复用上下文</CardTitle>
            </CardHeader>
            <CardContent>
              {reuse ? (
                <div className="space-y-1 text-sm">
                  <p>画风：{reuse.style} · 锚点来源规格：{reuse.specId ?? '尚无已批准规格'}</p>
                  <p>角色：{reuse.characters.map((c) => String(c.name ?? c.id)).join('、') || '—'}</p>
                  <p>场景：{reuse.locations.map((l) => String(l.name ?? l.id)).join('、') || '—'}</p>
                  <p>角色资产：{reuse.characterAssets.map((a) => `${a.characterId}/${a.kind}`).join('、') || '—'}</p>
                  <p>提示词前缀：{reuse.promptPrefix ?? '—'}</p>
                </div>
              ) : <p className="text-sm text-muted-foreground">加载失败</p>}
            </CardContent>
          </Card>

          {/* 一致性校验 */}
          <Card>
            <CardHeader>
              <CardTitle>跨集一致性校验</CardTitle>
            </CardHeader>
            <CardContent>
              {consistency ? (
                <div className="space-y-2 text-sm">
                  <p>
                    结果：
                    <strong className={consistency.consistent ? 'text-success' : 'text-destructive'}>
                      {consistency.consistent ? '一致' : '存在漂移'}
                    </strong>
                    {' · '}已校验 {consistency.checkedEpisodes.length} 集
                    {consistency.verified ? '' : '（不足两集，跨集对比不充分）'}
                  </p>
                  {consistency.issues.map((issue) => (
                    <p key={issue.code} className="text-destructive">[{issue.code}] {issue.message}</p>
                  ))}
                  {consistency.warnings.map((warning) => (
                    <p key={warning.code} className="text-warning">[提醒] {warning.message}</p>
                  ))}
                  {consistency.issues.length === 0 && consistency.warnings.length === 0 && (
                    <p className="text-success">画风、角色形象锚点与资产复用均未发现漂移。</p>
                  )}
                </div>
              ) : <p className="text-sm text-muted-foreground">加载失败</p>}
            </CardContent>
          </Card>

          {/* 资产库 */}
          <Card>
            <CardHeader>
              <CardTitle>资产库（{detail.props.length}）</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              {detail.props.length === 0 ? (
                <p className="text-sm text-muted-foreground">暂无资产</p>
              ) : (
                <ul className="space-y-1 text-sm">
                  {detail.props.map((p) => (
                    <li key={p.id}>[{p.kind}] {p.name} — {p.description} {p.referenceImageUrl ? `· ${p.referenceImageUrl}` : ''}</li>
                  ))}
                </ul>
              )}
              <div className="flex flex-wrap items-center gap-2">
                <select value={prop.kind} onChange={(e) => setProp({ ...prop, kind: e.target.value })} className={field + ' w-32'}>
                  {['prop', 'costume', 'scene', 'vehicle', 'other'].map((k) => <option key={k} value={k}>{k}</option>)}
                </select>
                <Input value={prop.name} onChange={(e) => setProp({ ...prop, name: e.target.value })} placeholder="名称" className="w-40" />
                <Input value={prop.description} onChange={(e) => setProp({ ...prop, description: e.target.value })} placeholder="描述" className="w-64" />
                <Input value={prop.referenceImageUrl} onChange={(e) => setProp({ ...prop, referenceImageUrl: e.target.value })} placeholder="参考图 URL" className="w-64" />
                <Input value={prop.tags} onChange={(e) => setProp({ ...prop, tags: e.target.value })} placeholder="标签（逗号分隔）" className="w-44" />
                <Button variant="secondary" onClick={() => void handleCreateProp()} disabled={busy}>添加资产</Button>
              </div>
            </CardContent>
          </Card>

          {/* 按集批量 */}
          <Card>
            <CardHeader>
              <CardTitle>按集批量</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              <div className="flex flex-wrap items-center gap-2">
                <select value={aspectRatio} onChange={(e) => setAspectRatio(e.target.value as '16:9' | '9:16')} className={field + ' w-40'}>
                  <option value="16:9">16:9 横屏</option>
                  <option value="9:16">9:16 竖屏</option>
                </select>
                <Button onClick={() => void handleBatch('generate')} disabled={busy}>批量生成（已批准规格）</Button>
                <Button variant="outline" onClick={() => void handleBatch('export')} disabled={busy}>批量导出（真实产物落盘）</Button>
              </div>
              {results && (
                <ul className="space-y-2 text-sm">
                  {results.map((r) => (
                    <li key={r.id}>
                      第 {r.index} 集 {r.title}：{r.action ?? r.status}
                      {r.runId && ` · run=${r.runId}`}
                      {r.reason && ` · ${r.reason}`}
                      {r.artifacts
                        ? ` · 落盘 ${r.exportedCount ?? 0}/${r.artifacts.length}`
                        : r.outputs && ` · 产物 ${r.outputs.length} 个`}
                      {r.totalCost !== undefined && ` · 消耗 ${r.totalCost.toFixed(4)}`}
                      {r.exportPath && (
                        <div className="font-mono text-xs text-muted-foreground">
                          {r.exportPath}
                          {r.artifacts?.map((a) => (
                            <div key={a.renderJobId}>
                              {a.exportStatus === 'exported' ? a.relativePath : `${a.exportStatus}: ${a.reason}`}
                            </div>
                          ))}
                        </div>
                      )}
                    </li>
                  ))}
                </ul>
              )}
            </CardContent>
          </Card>
        </>
      )}

      {notice && <p className="text-sm text-success">{notice}</p>}
      {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
    </div>
  );
}
