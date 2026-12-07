import { useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type CharacterConsistencyView, type CharacterLookView } from '../../lib/api';
import { Button } from '../../components/ui/button';
import { Input } from '../../components/ui/input';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../../components/ui/card';
import { Badge } from '../../components/ui/badge';

/**
 * 角色妆造 + 一致性检测页（迭代一 FR-14 / FR-17）。
 * 妆造：身份特征固定、外观可变；一致性：锚点比对（只读）。
 */
export function CharacterPage() {
  const [characterId, setCharacterId] = useState('');
  const [looks, setLooks] = useState<CharacterLookView[]>([]);
  const [consistency, setConsistency] = useState<CharacterConsistencyView | null>(null);
  const [outfit, setOutfit] = useState('');
  const [makeup, setMakeup] = useState('');
  const [hairstyle, setHairstyle] = useState('');
  const [identityProfile, setIdentityProfile] = useState('');
  const [assetIds, setAssetIds] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  async function handleListLooks() {
    if (!characterId.trim()) return;
    setError(null);
    try {
      const res = await api.listLooks(characterId.trim());
      setLooks(res.items);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function handleCreateLook() {
    if (!characterId.trim() || !outfit.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await api.createLook(characterId.trim(), { outfit, makeup, hairstyle, accessories: [] });
      setNotice('妆造已创建');
      setOutfit('');
      setMakeup('');
      setHairstyle('');
      await handleListLooks();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function handleCheckConsistency() {
    if (!characterId.trim()) return;
    setError(null);
    try {
      let profile: Record<string, unknown> = {};
      try {
        profile = identityProfile.trim() ? JSON.parse(identityProfile) : {};
      } catch {
        setError('身份特征必须是合法 JSON');
        return;
      }
      const ids = assetIds.split(',').map((s) => s.trim()).filter(Boolean);
      const res = await api.checkCharacterConsistency(characterId.trim(), profile, ids);
      setConsistency(res);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  return (
    <div className="mx-auto max-w-4xl space-y-6 p-6">
      <nav className="flex gap-4 text-sm">
        <Link to="/" className="text-primary hover:underline">← 返回工作台</Link>
      </nav>

      <header className="space-y-2">
        <h1 className="text-2xl font-semibold tracking-tight">角色妆造 & 一致性</h1>
        <p className="text-sm text-muted-foreground">FR-14 妆造分离 + FR-17 一致性检测</p>
      </header>

      {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
      {notice && <p className="text-sm text-success" role="status">{notice}</p>}

      {/* 妆造 */}
      <Card>
        <CardHeader>
          <CardTitle>妆造管理</CardTitle>
          <CardDescription>身份特征固定，妆造可变（换妆不重建角色）</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="flex items-center gap-2">
            <Input
              value={characterId}
              onChange={(e) => setCharacterId(e.target.value)}
              placeholder="角色 ID（如 char_linwan）"
              className="w-56"
            />
            <Button variant="outline" onClick={() => void handleListLooks()} disabled={!characterId.trim()}>
              查询妆造
            </Button>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Input value={outfit} onChange={(e) => setOutfit(e.target.value)} placeholder="服装" className="w-40" />
            <Input value={makeup} onChange={(e) => setMakeup(e.target.value)} placeholder="妆容" className="w-40" />
            <Input value={hairstyle} onChange={(e) => setHairstyle(e.target.value)} placeholder="发型" className="w-40" />
            <Button onClick={() => void handleCreateLook()} disabled={busy || !characterId.trim() || !outfit.trim()}>
              创建妆造
            </Button>
          </div>

          {looks.length > 0 && (
            <ul className="space-y-2">
              {looks.map((l) => (
                <li key={l.id} className="flex items-center gap-3 rounded-md border p-2 text-sm">
                  <Badge>v{l.version}</Badge>
                  <span>{l.outfit} · {l.makeup} · {l.hairstyle}</span>
                  {l.supersededById && <Badge className="text-muted-foreground bg-muted">已废弃</Badge>}
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      {/* 一致性检测 */}
      <Card>
        <CardHeader>
          <CardTitle>一致性检测</CardTitle>
          <CardDescription>锚点比对（faceShape/eyeColor/skinTone），只读不改写</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="space-y-2">
            <Input
              value={identityProfile}
              onChange={(e) => setIdentityProfile(e.target.value)}
              placeholder='身份特征 JSON，如 {"faceShape":"oval","eyeColor":"brown"}'
            />
            <Input
              value={assetIds}
              onChange={(e) => setAssetIds(e.target.value)}
              placeholder="资产 ID 列表（逗号分隔）"
            />
            <Button onClick={() => void handleCheckConsistency()} disabled={!characterId.trim()}>
              检测
            </Button>
          </div>
          {consistency && (
            <div className="space-y-1 text-sm">
              <p>
                <Badge className={consistency.consistent ? 'text-success bg-success/10' : 'text-destructive bg-destructive/10'}>
                  {consistency.consistent ? '一致' : '存在漂移'}
                </Badge>
                {' '}相似度 {consistency.similarity}（阈值 {consistency.threshold}）
              </p>
              {consistency.driftPositions.length > 0 && (
                <ul className="space-y-1">
                  {consistency.driftPositions.map((d, i) => (
                    <li key={i} className="text-xs text-destructive">
                      {d.assetId}：{d.field} 期望 {d.expected}，未命中
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
