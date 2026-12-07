import { useEffect, useState } from 'react';
import { useParams, Link } from 'react-router-dom';
import { api, type RunListView, type SpecVersionView } from '../../lib/api';
import { Button } from '../../components/ui/button';
import { Input } from '../../components/ui/input';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../../components/ui/card';
import { Badge } from '../../components/ui/badge';

/**
 * 规格确认页：预览 StoryBible + 分镜，支持通过 / 驳回。
 * M5 恢复语义：本页是 run 的「来源页」，WAITING_RECOVERY 时只有这里能显式恢复。
 */
export function SpecPage() {
  const { projectId, specId } = useParams<{ projectId: string; specId: string }>();
  const [spec, setSpec] = useState<SpecVersionView | null>(null);
  const [reason, setReason] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const [run, setRun] = useState<RunListView | null>(null);
  const [resumeReason, setResumeReason] = useState('');
  const [resuming, setResuming] = useState(false);

  useEffect(() => {
    if (!specId) return;
    api.getSpec(specId)
      .then(setSpec)
      .catch((e) => setError(e instanceof Error ? e.message : String(e)))
      .finally(() => setLoading(false));

    if (projectId) {
      api.listRuns(projectId)
        .then((res) => setRun(res.items.find((r) => r.specVersionId === specId) ?? null))
        .catch((e) => setError(e instanceof Error ? e.message : String(e)));
    }
  }, [specId, projectId]);

  async function handleApprove() {
    if (!specId) return;
    setError(null);
    try {
      const updated = await api.approveSpec(specId);
      setSpec(updated);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function handleReject() {
    if (!specId || !reason.trim()) return;
    setError(null);
    try {
      const updated = await api.rejectSpec(specId, reason);
      setSpec(updated);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function handleResume() {
    if (!run || !resumeReason.trim()) return;
    setResuming(true);
    setError(null);
    try {
      const updated = await api.resumeRun(run.id, resumeReason);
      setRun((prev) => (prev ? { ...prev, ...updated } : prev));
      setResumeReason('');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setResuming(false);
    }
  }

  if (loading) return <p className="p-6 text-sm text-muted-foreground">加载中…</p>;
  if (!spec) return <p className="p-6 text-sm text-destructive">规格不存在或加载失败：{error}</p>;

  const bible = spec.storyBible as Record<string, unknown>;
  const shots = (spec.shotList as { shots?: Array<Record<string, unknown>> } | null)?.shots ?? [];

  const statusVariant = (status: string) => {
    if (status === 'APPROVED') return 'text-success border-success/30 bg-success/10';
    if (status === 'SUPERSEDED') return 'text-muted-foreground border-border bg-muted';
    return 'text-warning border-warning/30 bg-warning/10';
  };

  return (
    <div className="mx-auto max-w-3xl space-y-6 p-6">
      <nav className="flex gap-4 text-sm">
        <Link to="/" className="text-primary hover:underline">← 返回工作台</Link>
        <Link to="/runs" className="text-primary hover:underline">运行记录</Link>
      </nav>

      <header className="space-y-2">
        <div className="flex items-center gap-3">
          <h1 className="text-2xl font-semibold tracking-tight">规格确认（v{spec.version}）</h1>
          <Badge className={statusVariant(spec.status)}>{spec.status}</Badge>
        </div>
        <p className="text-sm text-muted-foreground">
          {spec.approvedAt && `通过于 ${spec.approvedAt}`}
          {spec.rejectReason && ` · 驳回原因：${spec.rejectReason}`}
        </p>
      </header>

      <Card>
        <CardHeader>
          <CardTitle>故事圣经</CardTitle>
        </CardHeader>
        <CardContent className="space-y-1 text-sm">
          <p><strong className="font-medium">logline：</strong>{String(bible.logline ?? '')}</p>
          <p><strong className="font-medium">类型：</strong>{String(bible.genre ?? '')}</p>
          <p><strong className="font-medium">画风：</strong>{String(bible.style ?? '')}</p>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>分镜（{shots.length} 镜）</CardTitle>
        </CardHeader>
        <CardContent>
          {shots.length === 0 ? (
            <p className="text-sm text-muted-foreground">无分镜</p>
          ) : (
            <ul className="space-y-2">
              {shots.map((shot, i) => (
                <li key={String(shot.id ?? i)} className="text-sm">
                  镜 {i + 1}：{String(shot.visualPrompt ?? '')} · 景别 {String(shot.shotSize ?? '—')} · 运镜 {String(shot.cameraMovement ?? '—')}
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      {spec.status === 'DRAFT' && (
        <Card>
          <CardHeader>
            <CardTitle>人工确认</CardTitle>
            <CardDescription>逐镜/逐格强制确认，不提供批量跳过</CardDescription>
          </CardHeader>
          <CardContent className="flex gap-2">
            <Button onClick={() => void handleApprove()}>通过</Button>
            <Input
              value={reason}
              onChange={(e) => setReason(e.target.value)}
              placeholder="驳回原因（必填）"
              className="max-w-xs"
            />
            <Button variant="outline" onClick={() => void handleReject()} disabled={!reason.trim()}>
              驳回
            </Button>
          </CardContent>
        </Card>
      )}

      {/* 进入产线（APPROVED 后） */}
      {spec.status === 'APPROVED' && (
        <Card>
          <CardHeader>
            <CardTitle>进入产线</CardTitle>
            <CardDescription>选择产线继续生成</CardDescription>
          </CardHeader>
          <CardContent className="flex gap-2">
            {spec.kind !== 'manga' && (
              <Link
                to={`/projects/${projectId}/specs/${specId}/drama`}
                className="inline-flex h-9 items-center rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:bg-primary/90"
              >
                短剧产线
              </Link>
            )}
            {spec.kind !== 'drama' && (
              <Link
                to={`/projects/${projectId}/specs/${specId}/manga`}
                className="inline-flex h-9 items-center rounded-md border border-input bg-background px-4 text-sm font-medium hover:bg-muted"
              >
                动漫产线
              </Link>
            )}
            <Link
              to={`/specs/${specId}/translations`}
              className="inline-flex h-9 items-center rounded-md border border-input bg-background px-4 text-sm font-medium hover:bg-muted"
            >
              多语种译配
            </Link>
          </CardContent>
        </Card>
      )}

      {/* M5 恢复语义：只有来源页（本页）可以显式恢复，运行记录页只读。 */}
      {run && (
        <Card>
          <CardHeader>
            <CardTitle>关联运行</CardTitle>
            <CardDescription>
              状态：{run.status} · 阶段：{run.currentStage}
              {run.lastError && ` · 最近错误：${String(run.lastError.message ?? JSON.stringify(run.lastError))}`}
            </CardDescription>
          </CardHeader>
          <CardContent>
            {run.status === 'WAITING_RECOVERY' ? (
              <div className="space-y-3">
                <p className="text-sm text-destructive">
                  产线已暂停，恢复位置：{run.checkpointRef ?? '当前阶段'}。后台轮询不会自动清除该状态。
                </p>
                <div className="flex items-center gap-2">
                  <Input
                    value={resumeReason}
                    onChange={(e) => setResumeReason(e.target.value)}
                    placeholder="例如：供应商已恢复"
                    className="max-w-xs"
                  />
                  <Button onClick={() => void handleResume()} disabled={resuming || !resumeReason.trim()}>
                    {resuming ? '恢复中…' : '显式恢复'}
                  </Button>
                </div>
              </div>
            ) : (
              <p className="text-xs text-muted-foreground">
                无需恢复；重试、审批等操作请在本页或对应镜头页面完成。
              </p>
            )}
          </CardContent>
        </Card>
      )}

      {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
    </div>
  );
}
