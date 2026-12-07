import { useCallback, useEffect, useState } from 'react';
import { useParams, Link } from 'react-router-dom';
import { api, type ComposeResultView, type KeyframeView, type SpecVersionView, type VideoClipView } from '../../lib/api';
import { Button } from '../../components/ui/button';
import { Input } from '../../components/ui/input';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../../components/ui/card';
import { Badge } from '../../components/ui/badge';

/**
 * 短剧产线页：关键帧生成 → 逐镜确认/重绘 → 视频生成 → 合成导出。
 * 对应 M2/M3/M4 三阶段（architecture.md §6.2~6.3）。
 */
export function DramaPipelinePage() {
  const { projectId, specId } = useParams<{ projectId: string; specId: string }>();
  const [spec, setSpec] = useState<SpecVersionView | null>(null);
  const [keyframes, setKeyframes] = useState<KeyframeView[]>([]);
  const [videos, setVideos] = useState<VideoClipView[]>([]);
  const [compose, setCompose] = useState<ComposeResultView | null>(null);
  const [reason, setReason] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadVideos = useCallback(() => {
    if (!specId) return;
    api.listVideos(specId)
      .then((res) => setVideos(res.items))
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [specId]);

  useEffect(() => {
    if (!specId) return;
    api.getSpec(specId)
      .then(setSpec)
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
    loadVideos();
  }, [specId, loadVideos]);

  async function handleGenerateKeyframes() {
    if (!specId) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await api.generateKeyframes(specId);
      setKeyframes(res.items);
      setNotice(`已生成 ${res.items.length} 个关键帧`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function handleApprove(keyframeId: string) {
    setError(null);
    try {
      const updated = await api.approveKeyframe(keyframeId);
      setKeyframes((prev) => prev.map((k) => (k.id === keyframeId ? updated : k)));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function handleReject(keyframeId: string) {
    if (!reason.trim()) return;
    setError(null);
    try {
      const updated = await api.rejectKeyframe(keyframeId, reason);
      setKeyframes((prev) => prev.map((k) => (k.id === keyframeId ? updated : k)));
      setReason('');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function handleRegenerate(keyframeId: string) {
    setError(null);
    try {
      const updated = await api.regenerateKeyframe(keyframeId);
      setKeyframes((prev) => [...prev.filter((k) => k.id !== keyframeId), updated]);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function handleGenerateVideos() {
    if (!specId) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.generateVideos(specId);
      setVideos(res.items);
      setNotice(`已生成 ${res.items.length} 个视频片段`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function handleCompose() {
    if (!specId) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.composeVideo(specId);
      setCompose(res);
      setNotice('合成完成');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const shots = (spec?.shotList as { shots?: Array<Record<string, unknown>> } | null)?.shots ?? [];
  const approvedCount = keyframes.filter((k) => k.approvedAt).length;

  return (
    <div className="mx-auto max-w-4xl space-y-6 p-6">
      <nav className="flex gap-4 text-sm">
        <Link to="/" className="text-primary hover:underline">← 返回工作台</Link>
        {projectId && specId && (
          <Link to={`/projects/${projectId}/specs/${specId}`} className="text-primary hover:underline">规格确认</Link>
        )}
      </nav>

      <header className="space-y-2">
        <h1 className="text-2xl font-semibold tracking-tight">短剧产线</h1>
        <p className="text-sm text-muted-foreground">
          关键帧（逐镜确认）→ 视频片段 → 合成导出
          {spec && <Badge className="ml-2">{spec.status}</Badge>}
        </p>
      </header>

      {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
      {notice && <p className="text-sm text-success" role="status">{notice}</p>}

      {/* 关键帧阶段 */}
      <Card>
        <CardHeader>
          <CardTitle>关键帧（{approvedCount}/{keyframes.length} 已确认）</CardTitle>
          <CardDescription>仅 APPROVED 规格可生成；逐镜强制确认（ADR-3）</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <Button onClick={() => void handleGenerateKeyframes()} disabled={busy}>
            生成关键帧
          </Button>

          {keyframes.length > 0 && (
            <ul className="space-y-3">
              {keyframes.map((kf) => (
                <li key={kf.id} className="rounded-md border p-3 text-sm">
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-xs">镜 {kf.shotId} · v{kf.version}</span>
                    {kf.approvedAt ? (
                      <Badge className="text-success border-success/30 bg-success/10">已确认</Badge>
                    ) : kf.supersededById ? (
                      <Badge className="text-muted-foreground bg-muted">已废弃</Badge>
                    ) : (
                      <Badge className="text-warning border-warning/30 bg-warning/10">待确认</Badge>
                    )}
                  </div>
                  <p className="mt-1 line-clamp-2 text-muted-foreground">{kf.prompt}</p>
                  {kf.url && (
                    <img src={kf.url} alt={kf.shotId} className="mt-2 h-32 w-auto rounded-md object-cover" />
                  )}
                  {!kf.approvedAt && !kf.supersededById && (
                    <div className="mt-2 flex flex-wrap items-center gap-2">
                      <Button size="sm" onClick={() => void handleApprove(kf.id)}>通过</Button>
                      <Input
                        value={reason}
                        onChange={(e) => setReason(e.target.value)}
                        placeholder="驳回原因"
                        className="h-8 w-48"
                      />
                      <Button size="sm" variant="outline" onClick={() => void handleReject(kf.id)} disabled={!reason.trim()}>
                        驳回
                      </Button>
                      <Button size="sm" variant="ghost" onClick={() => void handleRegenerate(kf.id)}>
                        重绘
                      </Button>
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      {/* 视频阶段 */}
      <Card>
        <CardHeader>
          <CardTitle>视频片段（{videos.length}）</CardTitle>
          <CardDescription>仅对已确认关键帧生成视频（ADR-3）</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <Button onClick={() => void handleGenerateVideos()} disabled={busy || approvedCount === 0}>
            生成视频
          </Button>
          {videos.length > 0 && (
            <ul className="space-y-2">
              {videos.map((v) => (
                <li key={v.id} className="flex items-center gap-3 text-sm">
                  <span className="font-mono text-xs">镜 {v.shotId}</span>
                  <span className="text-muted-foreground">{v.durationSec}s</span>
                  <a href={v.url} target="_blank" rel="noreferrer" className="text-primary hover:underline">
                    {v.url}
                  </a>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      {/* 合成阶段 */}
      <Card>
        <CardHeader>
          <CardTitle>合成导出</CardTitle>
          <CardDescription>TTS 旁白 + SRT 字幕 + 成片</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <Button onClick={() => void handleCompose()} disabled={busy || videos.length === 0}>
            合成成片
          </Button>
          {compose && (
            <div className="space-y-1 text-sm">
              <p>成片：<a href={compose.outputUrl} target="_blank" rel="noreferrer" className="text-primary hover:underline">{compose.outputUrl}</a></p>
              {compose.narrationUrls && <p className="text-muted-foreground">旁白 {compose.narrationUrls.length} 段</p>}
              {compose.srt && (
                <details>
                  <summary className="cursor-pointer text-primary">查看 SRT 字幕</summary>
                  <pre className="mt-2 whitespace-pre-wrap rounded bg-muted p-2 text-xs">{compose.srt}</pre>
                </details>
              )}
            </div>
          )}
        </CardContent>
      </Card>

      {shots.length > 0 && (
        <p className="text-xs text-muted-foreground">共 {shots.length} 镜</p>
      )}
    </div>
  );
}
