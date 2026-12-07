import { useEffect, useState } from 'react';
import { useParams, Link } from 'react-router-dom';
import { api, type ComposePagesResultView, type MangaPanelView, type SpecVersionView } from '../../lib/api';
import { Button } from '../../components/ui/button';
import { Input } from '../../components/ui/input';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../../components/ui/card';
import { Badge } from '../../components/ui/badge';

/**
 * 动漫产线页：画格生成 → 逐格确认/重绘/适配 → 气泡排版导出。
 * 对应 M4 动漫产线（architecture.md §6.4 / FR-10A）。
 */
export function MangaPipelinePage() {
  const { projectId, specId } = useParams<{ projectId: string; specId: string }>();
  const [spec, setSpec] = useState<SpecVersionView | null>(null);
  const [panels, setPanels] = useState<MangaPanelView[]>([]);
  const [compose, setCompose] = useState<ComposePagesResultView | null>(null);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    if (!specId) return;
    api.getSpec(specId)
      .then(setSpec)
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [specId]);

  async function handleGeneratePanels() {
    if (!specId) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await api.generatePanels(specId);
      setPanels(res.items);
      setNotice(`已生成 ${res.items.length} 个画格`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function handleApprove(panelId: string) {
    setError(null);
    try {
      const updated = await api.approvePanel(panelId);
      setPanels((prev) => prev.map((p) => (p.id === panelId ? updated : p)));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function handleReject(panelId: string) {
    if (!reason.trim()) return;
    setError(null);
    try {
      const updated = await api.rejectPanel(panelId, reason);
      setPanels((prev) => prev.map((p) => (p.id === panelId ? updated : p)));
      setReason('');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function handleRegenerate(panelId: string) {
    setError(null);
    try {
      const updated = await api.regeneratePanel(panelId);
      setPanels((prev) => [...prev.filter((p) => p.id !== panelId), updated]);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function handleAdapt(panelId: string) {
    setError(null);
    try {
      await api.adaptPanel(panelId);
      setNotice(`画格 ${panelId} 已提交适配`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function handleCompose(format: 'pdf' | 'png') {
    if (!specId) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.composePages(specId, format);
      setCompose(res);
      setNotice(`排版完成（${res.panelCount} 格）`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const approvedCount = panels.filter((p) => p.approvedAt).length;

  return (
    <div className="mx-auto max-w-4xl space-y-6 p-6">
      <nav className="flex gap-4 text-sm">
        <Link to="/" className="text-primary hover:underline">← 返回工作台</Link>
        {projectId && specId && (
          <Link to={`/projects/${projectId}/specs/${specId}`} className="text-primary hover:underline">规格确认</Link>
        )}
      </nav>

      <header className="space-y-2">
        <h1 className="text-2xl font-semibold tracking-tight">动漫产线</h1>
        <p className="text-sm text-muted-foreground">
          画格生成（逐格确认）→ 适配/重绘 → 气泡排版导出
          {spec && <Badge className="ml-2">{spec.status}</Badge>}
        </p>
      </header>

      {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
      {notice && <p className="text-sm text-success" role="status">{notice}</p>}

      {/* 画格阶段 */}
      <Card>
        <CardHeader>
          <CardTitle>画格（{approvedCount}/{panels.length} 已确认）</CardTitle>
          <CardDescription>仅 APPROVED 规格可生成；逐格强制确认</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <Button onClick={() => void handleGeneratePanels()} disabled={busy}>
            生成画格
          </Button>

          {panels.length > 0 && (
            <ul className="space-y-3">
              {panels.map((p) => (
                <li key={p.id} className="rounded-md border p-3 text-sm">
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-xs">格 {p.order} · {p.shape}</span>
                    {p.approvedAt ? (
                      <Badge className="text-success border-success/30 bg-success/10">已确认</Badge>
                    ) : (
                      <Badge className="text-warning border-warning/30 bg-warning/10">待确认</Badge>
                    )}
                  </div>
                  <p className="mt-1 line-clamp-2 text-muted-foreground">{p.visualPrompt}</p>
                  {p.bubbleText && p.bubbleText.length > 0 && (
                    <p className="mt-1 text-xs text-muted-foreground">气泡：{p.bubbleText.join(' / ')}</p>
                  )}
                  {p.imageUrl && (
                    <img src={p.imageUrl} alt={p.id} className="mt-2 h-32 w-auto rounded-md object-cover" />
                  )}
                  {!p.approvedAt && (
                    <div className="mt-2 flex flex-wrap items-center gap-2">
                      <Button size="sm" onClick={() => void handleApprove(p.id)}>通过</Button>
                      <Input
                        value={reason}
                        onChange={(e) => setReason(e.target.value)}
                        placeholder="驳回原因"
                        className="h-8 w-48"
                      />
                      <Button size="sm" variant="outline" onClick={() => void handleReject(p.id)} disabled={!reason.trim()}>
                        驳回
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => void handleRegenerate(p.id)}>
                        重绘
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => void handleAdapt(p.id)}>
                        适配
                      </Button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      {/* 排版阶段 */}
      <Card>
        <CardHeader>
          <CardTitle>气泡排版导出</CardTitle>
          <CardDescription>仅排版已确认画格；气泡不切断（FR-18）</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="flex gap-2">
            <Button onClick={() => void handleCompose('pdf')} disabled={busy || approvedCount === 0}>
              导出 PDF
            </Button>
            <Button variant="outline" onClick={() => void handleCompose('png')} disabled={busy || approvedCount === 0}>
              导出 PNG
            </Button>
          </div>
          {compose && (
            <div className="space-y-1 text-sm">
              <p>产出：<a href={compose.outputUrl} target="_blank" rel="noreferrer" className="text-primary hover:underline">{compose.outputUrl}</a></p>
              <p className="text-muted-foreground">
                {compose.panelCount} 格 · 特效 {compose.effectsApplied.length} · 文本框 {compose.textBoxesApplied.length}
              </p>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
