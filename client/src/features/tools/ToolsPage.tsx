import { useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type MediaResultView, type ModerationResultView, type QualityReportView } from '../../lib/api';
import { Button } from '../../components/ui/button';
import { Input } from '../../components/ui/input';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../../components/ui/card';
import { Badge } from '../../components/ui/badge';

/**
 * 工具页：质量检测（FR-16）、内容安全（FR-22）、生成缓存（FR-20）、媒体引擎。
 */
export function ToolsPage() {
  // 质检
  const [qualityAssetId, setQualityAssetId] = useState('');
  const [qualityKind, setQualityKind] = useState<'image' | 'video' | 'long_image'>('image');
  const [qualityPrompt, setQualityPrompt] = useState('');
  const [quality, setQuality] = useState<QualityReportView | null>(null);

  // 内容安全
  const [moderationText, setModerationText] = useState('');
  const [moderation, setModeration] = useState<ModerationResultView | null>(null);

  // 缓存
  const [cachePrompt, setCachePrompt] = useState('');
  const [cacheResult, setCacheResult] = useState<string | null>(null);

  // 媒体
  const [mediaUrls, setMediaUrls] = useState('');
  const [media, setMedia] = useState<MediaResultView | null>(null);

  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleQuality() {
    if (!qualityAssetId.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.checkQuality({ assetId: qualityAssetId.trim(), kind: qualityKind, prompt: qualityPrompt });
      setQuality(res);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function handleModeration() {
    if (!moderationText.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.checkModeration(moderationText);
      setModeration(res);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function handleCacheLookup() {
    if (!cachePrompt.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.cacheLookup({ prompt: cachePrompt, refImages: [], params: {}, model: '' });
      setCacheResult(res.hit ? `命中（hitCount=${res.hitCount}）` : '未命中');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function handleMediaStitch() {
    const urls = mediaUrls.split(',').map((s) => s.trim()).filter(Boolean);
    if (urls.length === 0) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.mediaStitch({ imageUrls: urls });
      setMedia(res);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="mx-auto max-w-4xl space-y-6 p-6">
      <nav className="flex gap-4 text-sm">
        <Link to="/" className="text-primary hover:underline">← 返回工作台</Link>
      </nav>

      <header className="space-y-2">
        <h1 className="text-2xl font-semibold tracking-tight">工具</h1>
        <p className="text-sm text-muted-foreground">质检（FR-16）· 内容安全（FR-22）· 缓存（FR-20）· 媒体引擎</p>
      </header>

      {error && <p className="text-sm text-destructive" role="alert">{error}</p>}

      {/* 质检 */}
      <Card>
        <CardHeader>
          <CardTitle>质量检测</CardTitle>
          <CardDescription>图片/视频/长图三维规则级质检 + 评分</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <Input value={qualityAssetId} onChange={(e) => setQualityAssetId(e.target.value)} placeholder="资产 ID" className="w-40" />
            <select value={qualityKind} onChange={(e) => setQualityKind(e.target.value as 'image' | 'video' | 'long_image')} className="h-9 rounded-md border border-input bg-transparent px-3 text-sm">
              <option value="image">图片</option>
              <option value="video">视频</option>
              <option value="long_image">长图</option>
            </select>
            <Input value={qualityPrompt} onChange={(e) => setQualityPrompt(e.target.value)} placeholder="提示词（可选）" className="w-56" />
            <Button onClick={() => void handleQuality()} disabled={busy || !qualityAssetId.trim()}>
              检测
            </Button>
          </div>
          {quality && (
            <div className="space-y-2 text-sm">
              <p>
                得分 <strong>{quality.score}</strong>
                {quality.redoSuggested && <Badge className="ml-2 text-destructive bg-destructive/10">建议重做</Badge>}
              </p>
              {quality.issues.length > 0 ? (
                <ul className="space-y-1">
                  {quality.issues.map((issue, i) => (
                    <li key={i} className="text-xs">
                      <Badge className="mr-1">{issue.severity}</Badge>
                      {issue.category}：{issue.message}
                      {issue.suggestion && <span className="text-muted-foreground">（{issue.suggestion}）</span>}
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="text-xs text-success">无问题</p>
              )}
            </div>
          )}
        </CardContent>
      </Card>

      {/* 内容安全 */}
      <Card>
        <CardHeader>
          <CardTitle>内容安全</CardTitle>
          <CardDescription>违规拦截（暴力/色情/仇恨/违法）</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="flex items-center gap-2">
            <Input value={moderationText} onChange={(e) => setModerationText(e.target.value)} placeholder="待检测文本" className="w-96" />
            <Button onClick={() => void handleModeration()} disabled={busy || !moderationText.trim()}>
              检测
            </Button>
          </div>
          {moderation && (
            <p className="text-sm">
              <Badge className={moderation.passed ? 'text-success bg-success/10' : 'text-destructive bg-destructive/10'}>
                {moderation.passed ? '通过' : '拦截'}
              </Badge>
              {!moderation.passed && <span className="ml-2">原因：{moderation.reason}</span>}
            </p>
          )}
        </CardContent>
      </Card>

      {/* 缓存 */}
      <Card>
        <CardHeader>
          <CardTitle>生成缓存</CardTitle>
          <CardDescription>命中不扣费（FR-20）</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="flex items-center gap-2">
            <Input value={cachePrompt} onChange={(e) => setCachePrompt(e.target.value)} placeholder="提示词" className="w-96" />
            <Button onClick={() => void handleCacheLookup()} disabled={busy || !cachePrompt.trim()}>
              查询缓存
            </Button>
          </div>
          {cacheResult && <p className="text-sm">{cacheResult}</p>}
        </CardContent>
      </Card>

      {/* 媒体引擎 */}
      <Card>
        <CardHeader>
          <CardTitle>媒体引擎</CardTitle>
          <CardDescription>多图纵向拼接长图（无需 AI API）</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="flex items-center gap-2">
            <Input value={mediaUrls} onChange={(e) => setMediaUrls(e.target.value)} placeholder="图片 URL（逗号分隔）" className="w-96" />
            <Button onClick={() => void handleMediaStitch()} disabled={busy || !mediaUrls.trim()}>
              拼接
            </Button>
          </div>
          {media && (
            <p className="text-sm">
              产出：<a href={String(media.outputUrl)} target="_blank" rel="noreferrer" className="text-primary hover:underline">{String(media.outputUrl)}</a>
            </p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
