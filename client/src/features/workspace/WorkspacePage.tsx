import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type BudgetView, type GenerateSpecResponse, type SpecVersionView } from '../../lib/api';
import { Button } from '../../components/ui/button';
import { Input } from '../../components/ui/input';
import { Textarea } from '../../components/ui/textarea';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../../components/ui/card';
import { Badge } from '../../components/ui/badge';

/**
 * 工作台：输入创意 → 生成规格草稿 → 查看快照列表；并显示项目预算（M5）。
 * 迭代一 UI 样板：Tailwind + shadcn/ui + design tokens，替代内联 style。
 */
export function WorkspacePage() {
  const projectId = 'demo-project';
  const [idea, setIdea] = useState('');
  const [kind, setKind] = useState<'drama' | 'manga'>('drama');
  const [specs, setSpecs] = useState<SpecVersionView[]>([]);
  const [draft, setDraft] = useState<GenerateSpecResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [committing, setCommitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [budget, setBudget] = useState<BudgetView | null>(null);
  const [limitInput, setLimitInput] = useState('');
  const [budgetBusy, setBudgetBusy] = useState(false);

  useEffect(() => {
    api.getBudget(projectId)
      .then((view) => {
        setBudget(view);
        setLimitInput(view.limit === null ? '' : String(view.limit));
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
    refreshSpecs();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function handleGenerate() {
    setLoading(true);
    setError(null);
    setNotice(null);
    setDraft(null);
    try {
      const res = await api.generateSpec(projectId, kind, idea);
      setDraft(res);
      setNotice('草稿已生成，请确认后提交为快照');
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }

  async function handleCommit() {
    if (!draft) return;
    setCommitting(true);
    setError(null);
    setNotice(null);
    try {
      await api.commitSpec(
        projectId,
        kind,
        draft.storyBible,
        (draft.shotList as Record<string, unknown>) ?? null,
        (draft.panelScript as Record<string, unknown>) ?? null,
      );
      setDraft(null);
      setNotice('已提交为快照');
      await refreshSpecs();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setCommitting(false);
    }
  }

  async function refreshSpecs() {
    try {
      const res = await api.listSpecs(projectId);
      setSpecs(res.items);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function handleSaveBudget(clear: boolean) {
    const limit = clear ? null : limitInput.trim() === '' ? null : Number(limitInput);
    if (limit !== null && (!Number.isFinite(limit) || limit < 0)) {
      setError('预算上限必须是非负数，留空表示不设上限');
      return;
    }
    setBudgetBusy(true);
    setError(null);
    try {
      const view = await api.setBudget(projectId, limit);
      setBudget(view);
      setLimitInput(view.limit === null ? '' : String(view.limit));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBudgetBusy(false);
    }
  }

  const statusVariant = (status: string) => {
    if (status === 'APPROVED') return 'text-success border-success/30 bg-success/10';
    if (status === 'SUPERSEDED') return 'text-muted-foreground border-border bg-muted';
    return 'text-warning border-warning/30 bg-warning/10';
  };

  return (
    <div className="mx-auto max-w-3xl space-y-6 p-6">
      <header className="space-y-2">
        <h1 className="text-2xl font-semibold tracking-tight">Video Production Studio</h1>
        <p className="text-sm text-muted-foreground">
          对话收敛 → 规格快照 → 人工确认
        </p>
        <nav className="flex gap-4 text-sm">
          <Link to="/settings" className="text-primary hover:underline">设置</Link>
          <Link to="/runs" className="text-primary hover:underline">运行记录</Link>
          <Link to="/series" className="text-primary hover:underline">系列化生产</Link>
          <Link to="/characters" className="text-primary hover:underline">角色妆造</Link>
          <Link to="/tools" className="text-primary hover:underline">工具</Link>
        </nav>
      </header>

      <Card>
        <CardHeader>
          <CardTitle>创作新内容</CardTitle>
          <CardDescription>输入创意或剧本，AI 收敛为结构化规格草稿</CardDescription>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex items-center gap-4">
            <label className="flex items-center gap-2 text-sm">
              产线
              <select
                value={kind}
                onChange={(e) => setKind(e.target.value as 'drama' | 'manga')}
                className="h-9 rounded-md border border-input bg-transparent px-3 text-sm"
              >
                <option value="drama">短剧</option>
                <option value="manga">动漫</option>
              </select>
            </label>
          </div>
          <Textarea
            value={idea}
            onChange={(e) => setIdea(e.target.value)}
            placeholder="输入创意或剧本，例如：一个都市逆袭的故事…"
            rows={4}
          />
          <div className="flex gap-2">
            <Button onClick={() => void handleGenerate()} disabled={loading || !idea.trim()}>
              {loading ? '生成中…' : '生成规格草稿'}
            </Button>
            <Button variant="outline" onClick={() => void refreshSpecs()}>
              刷新快照列表
            </Button>
          </div>
        </CardContent>
      </Card>

      {error && (
        <p className="text-sm text-destructive" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="text-sm text-success" role="status">
          {notice}
        </p>
      )}

      {draft && (
        <Card>
          <CardHeader>
            <CardTitle>草稿预览</CardTitle>
            <CardDescription>确认内容无误后提交为不可变快照</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <div className="space-y-1 text-sm">
              {(() => {
                const bible = draft.storyBible as Record<string, unknown>;
                const logline = typeof bible.logline === 'string' ? bible.logline : '';
                const genre = typeof bible.genre === 'string' ? bible.genre : Array.isArray(bible.genre) ? bible.genre.join('、') : '';
                const characters = Array.isArray(bible.characters) ? bible.characters : [];
                const locations = Array.isArray(bible.locations) ? bible.locations : [];
                const shots = (draft.shotList as { shots?: unknown[] } | null)?.shots ?? [];
                const pages = (draft.panelScript as { pages?: unknown[] } | null)?.pages ?? [];
                return (
                  <>
                    <p><strong>梗概：</strong>{logline || '—'}</p>
                    {genre && <p><strong>类型：</strong>{genre}</p>}
                    <p><strong>角色：</strong>{characters.length} 个</p>
                    <p><strong>场景：</strong>{locations.length} 个</p>
                    {kind === 'drama' ? (
                      <p><strong>镜头：</strong>{shots.length} 个</p>
                    ) : (
                      <p><strong>页面：</strong>{pages.length} 页</p>
                    )}
                  </>
                );
              })()}
            </div>
            <div className="flex gap-2">
              <Button onClick={() => void handleCommit()} disabled={committing}>
                {committing ? '提交中…' : '提交为快照'}
              </Button>
              <Button variant="ghost" onClick={() => setDraft(null)}>
                放弃
              </Button>
            </div>
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle>规格快照</CardTitle>
          <CardDescription>已收敛的规格版本</CardDescription>
        </CardHeader>
        <CardContent>
          {specs.length === 0 ? (
            <p className="text-sm text-muted-foreground">暂无快照</p>
          ) : (
            <ul className="space-y-2">
              {specs.map((s) => (
                <li key={s.id} className="flex items-center gap-3">
                  <Link
                    to={`/projects/${projectId}/specs/${s.id}`}
                    className="text-primary hover:underline"
                  >
                    版本 v{s.version}（{s.kind}）
                  </Link>
                  <Badge className={statusVariant(s.status)}>{s.status}</Badge>
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>项目预算</CardTitle>
          <CardDescription>只用于预估与消耗核对，不触发扣费</CardDescription>
        </CardHeader>
        <CardContent>
          {budget ? (
            <div className="space-y-3">
              <p className="text-sm">
                已消耗：
                <strong className="font-semibold">
                  {budget.spent.toFixed(4)} {budget.currency}
                </strong>
                {' · '}上限：
                {budget.limit === null
                  ? '未设置（不阻断任务）'
                  : `${budget.limit} ${budget.currency}`}
                {budget.exceeded && (
                  <strong className="ml-2 text-destructive"> · 已超限</strong>
                )}
              </p>
              <div className="flex items-center gap-2">
                <Input
                  type="number"
                  min={0}
                  step="any"
                  value={limitInput}
                  onChange={(e) => setLimitInput(e.target.value)}
                  className="w-40"
                  placeholder="上限（留空 = 不设限）"
                />
                <Button
                  variant="secondary"
                  onClick={() => void handleSaveBudget(false)}
                  disabled={budgetBusy}
                >
                  保存
                </Button>
                <Button
                  variant="ghost"
                  onClick={() => void handleSaveBudget(true)}
                  disabled={budgetBusy || budget.limit === null}
                >
                  取消上限
                </Button>
              </div>
              <p className="text-xs text-muted-foreground">
                预算只用于预估提示与消耗核对，不触发扣费；超限任务需二次确认后才继续。
              </p>
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">预算信息加载失败，请刷新页面。</p>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
