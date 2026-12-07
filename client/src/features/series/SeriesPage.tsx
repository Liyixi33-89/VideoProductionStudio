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

  return (
    <div style={{ maxWidth: 960, margin: '0 auto', padding: 24 }}>
      <p><Link to="/">← 返回工作台</Link> · <Link to="/settings">设置</Link> · <Link to="/runs">运行记录</Link></p>
      <h1>系列化生产</h1>
      <p style={{ color: '#666' }}>
        系列统一画风与资产库；剧集独立分镜但跨集复用角色/场景锚点。按集批量生成只处理已有已批准规格的剧集，逐镜审批门不变。
      </p>

      <section style={{ marginBottom: 24 }}>
        <h2>创建系列</h2>
        <label>标题：<input value={newSeries.title} onChange={(e) => setNewSeries({ ...newSeries, title: e.target.value })} /></label>{' '}
        <label>类型：<input value={newSeries.genre} onChange={(e) => setNewSeries({ ...newSeries, genre: e.target.value })} /></label>{' '}
        <label>
          画风：
          <select value={newSeries.style} onChange={(e) => setNewSeries({ ...newSeries, style: e.target.value })}>
            {styles.map((s) => <option key={s.id} value={s.id}>{s.name}（{s.id}）</option>)}
          </select>
        </label>{' '}
        <button onClick={() => void handleCreateSeries()} disabled={busy || !newSeries.title.trim()}>创建</button>
      </section>

      <section>
        <h2>系列列表（{series.length}）</h2>
        <select value={selectedId} onChange={(e) => setSelectedId(e.target.value)} style={{ minWidth: 320 }}>
          <option value="">（选择系列…）</option>
          {series.map((s) => (
            <option key={s.id} value={s.id}>{s.title} — {s.style}（{s.status}）</option>
          ))}
        </select>
      </section>

      {detail && (
        <>
          <section style={{ marginTop: 20 }}>
            <h2>剧集（{detail.episodes.length}）</h2>
            {detail.episodes.length === 0 ? (
              <p style={{ color: '#999' }}>暂无剧集</p>
            ) : (
              <table style={{ width: '100%', borderCollapse: 'collapse' }}>
                <thead>
                  <tr style={{ textAlign: 'left' }}>
                    <th>集数</th><th>标题</th><th>关联项目</th><th>状态</th>
                  </tr>
                </thead>
                <tbody>
                  {detail.episodes.map((e) => (
                    <tr key={e.id} style={{ borderTop: '1px solid #eee' }}>
                      <td>{e.index}</td><td>{e.title}</td>
                      <td style={{ fontFamily: 'monospace', fontSize: 12 }}>{e.projectId}</td>
                      <td>{e.status}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            <div style={{ marginTop: 8, background: '#f7f7f7', padding: 12, borderRadius: 4 }}>
              <label>集数：<input value={episode.index} onChange={(e) => setEpisode({ ...episode, index: e.target.value })} size={4} /></label>{' '}
              <label>标题：<input value={episode.title} onChange={(e) => setEpisode({ ...episode, title: e.target.value })} /></label>{' '}
              <label>梗概：<input value={episode.synopsis} onChange={(e) => setEpisode({ ...episode, synopsis: e.target.value })} size={40} /></label>{' '}
              <button onClick={() => void handleCreateEpisode()} disabled={busy}>添加剧集</button>
            </div>
          </section>

          <section style={{ marginTop: 20 }}>
            <h2>跨集复用上下文</h2>
            {reuse ? (
              <div style={{ background: '#f7f7f7', padding: 12, borderRadius: 4, fontSize: 13 }}>
                <p>画风：{reuse.style} · 锚点来源规格：{reuse.specId ?? '尚无已批准规格'}</p>
                <p>角色：{reuse.characters.map((c) => String(c.name ?? c.id)).join('、') || '—'}</p>
                <p>场景：{reuse.locations.map((l) => String(l.name ?? l.id)).join('、') || '—'}</p>
                <p>角色资产：{reuse.characterAssets.map((a) => `${a.characterId}/${a.kind}`).join('、') || '—'}</p>
                <p>提示词前缀：{reuse.promptPrefix ?? '—'}</p>
              </div>
            ) : <p style={{ color: '#999' }}>加载失败</p>}
          </section>

          <section style={{ marginTop: 20 }}>
            <h2>跨集一致性校验</h2>
            {consistency ? (
              <div style={{ background: '#f7f7f7', padding: 12, borderRadius: 4, fontSize: 13 }}>
                <p>
                  结果：<strong style={{ color: consistency.consistent ? '#070' : '#c00' }}>
                    {consistency.consistent ? '一致' : '存在漂移'}
                  </strong>
                  {' · '}已校验 {consistency.checkedEpisodes.length} 集
                  {consistency.verified ? '' : '（不足两集，跨集对比不充分）'}
                </p>
                {consistency.issues.map((issue) => (
                  <p key={issue.code} style={{ color: '#c00' }}>
                    [{issue.code}] {issue.message}
                  </p>
                ))}
                {consistency.warnings.map((warning) => (
                  <p key={warning.code} style={{ color: '#a60' }}>
                    [提醒] {warning.message}
                  </p>
                ))}
                {consistency.issues.length === 0 && consistency.warnings.length === 0 && (
                  <p style={{ color: '#070' }}>画风、角色形象锚点与资产复用均未发现漂移。</p>
                )}
              </div>
            ) : <p style={{ color: '#999' }}>加载失败</p>}
          </section>

          <section style={{ marginTop: 20 }}>
            <h2>资产库（{detail.props.length}）</h2>
            {detail.props.length === 0 ? (
              <p style={{ color: '#999' }}>暂无资产</p>
            ) : (
              <ul>
                {detail.props.map((p) => (
                  <li key={p.id}>[{p.kind}] {p.name} — {p.description} {p.referenceImageUrl ? `· ${p.referenceImageUrl}` : ''}</li>
                ))}
              </ul>
            )}
            <div style={{ background: '#f7f7f7', padding: 12, borderRadius: 4 }}>
              <label>
                类型：
                <select value={prop.kind} onChange={(e) => setProp({ ...prop, kind: e.target.value })}>
                  {['prop', 'costume', 'scene', 'vehicle', 'other'].map((k) => <option key={k} value={k}>{k}</option>)}
                </select>
              </label>{' '}
              <label>名称：<input value={prop.name} onChange={(e) => setProp({ ...prop, name: e.target.value })} /></label>{' '}
              <label>描述：<input value={prop.description} onChange={(e) => setProp({ ...prop, description: e.target.value })} size={30} /></label>{' '}
              <label>参考图 URL：<input value={prop.referenceImageUrl} onChange={(e) => setProp({ ...prop, referenceImageUrl: e.target.value })} size={30} /></label>{' '}
              <label>标签（逗号分隔）：<input value={prop.tags} onChange={(e) => setProp({ ...prop, tags: e.target.value })} size={20} /></label>{' '}
              <button onClick={() => void handleCreateProp()} disabled={busy}>添加资产</button>
            </div>
          </section>

          <section style={{ marginTop: 20, padding: 12, border: '1px solid #ddd', borderRadius: 4 }}>
            <h2>按集批量</h2>
            <label>
              输出比例：
              <select value={aspectRatio} onChange={(e) => setAspectRatio(e.target.value as '16:9' | '9:16')}>
                <option value="16:9">16:9 横屏</option>
                <option value="9:16">9:16 竖屏</option>
              </select>
            </label>{' '}
            <button onClick={() => void handleBatch('generate')} disabled={busy}>批量生成（已批准规格）</button>{' '}
            <button onClick={() => void handleBatch('export')} disabled={busy}>批量导出（真实产物落盘）</button>
            {results && (
              <ul style={{ fontSize: 13 }}>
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
                      <div style={{ fontFamily: 'monospace', fontSize: 11, color: '#555' }}>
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
          </section>
        </>
      )}

      {notice && <p style={{ color: '#070' }}>{notice}</p>}
      {error && <p style={{ color: '#c00' }}>错误：{error}</p>}
    </div>
  );
}
