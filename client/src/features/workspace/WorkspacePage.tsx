import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type BudgetView, type SpecVersionView } from '../../lib/api';

/**
 * 工作台：输入创意 → 生成规格草稿 → 查看快照列表；并显示项目预算（M5）。
 * 骨架版：聚焦 M1 对话收敛与规格确认链路，UI 从简。
 */
export function WorkspacePage() {
  const projectId = 'demo-project';
  const [idea, setIdea] = useState('');
  const [kind, setKind] = useState<'drama' | 'manga'>('drama');
  const [specs, setSpecs] = useState<SpecVersionView[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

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
  }, []);

  async function handleGenerate() {
    setLoading(true);
    setError(null);
    try {
      await api.generateSpec(projectId, kind, idea);
      await refreshSpecs();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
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

  return (
    <div style={{ maxWidth: 720, margin: '0 auto', padding: 24 }}>
      <h1>Video Production Studio 工作台</h1>
      <p style={{ color: '#666' }}>
        M1 骨架：对话收敛 → 规格快照 → 人工确认 ·{' '}
        <Link to="/settings">设置（自定义模式）</Link> · <Link to="/runs">运行记录</Link> · <Link to="/series">系列化生产</Link>
      </p>

      <div style={{ marginBottom: 16 }}>
        <label style={{ marginRight: 8 }}>
          产线：
          <select value={kind} onChange={(e) => setKind(e.target.value as 'drama' | 'manga')}>
            <option value="drama">短剧</option>
            <option value="manga">动漫</option>
          </select>
        </label>
      </div>

      <textarea
        value={idea}
        onChange={(e) => setIdea(e.target.value)}
        placeholder="输入创意或剧本，例如：一个都市逆袭的故事…"
        rows={4}
        style={{ width: '100%', marginBottom: 12, padding: 8 }}
      />
      <button onClick={handleGenerate} disabled={loading || !idea.trim()}>
        {loading ? '生成中…' : '生成规格草稿'}
      </button>
      <button onClick={refreshSpecs} style={{ marginLeft: 8 }}>
        刷新快照列表
      </button>

      {error && <p style={{ color: '#c00' }}>错误：{error}</p>}

      <h2>规格快照</h2>
      {specs.length === 0 ? (
        <p style={{ color: '#999' }}>暂无快照</p>
      ) : (
        <ul>
          {specs.map((s) => (
            <li key={s.id} style={{ marginBottom: 8 }}>
              <Link to={`/projects/${projectId}/specs/${s.id}`}>
                版本 v{s.version}（{s.kind}）— {s.status}
              </Link>
            </li>
          ))}
        </ul>
      )}

      <h2>项目预算</h2>
      {budget ? (
        <div style={{ background: '#f7f7f7', padding: 12, borderRadius: 4 }}>
          <p>
            已消耗：<strong>{budget.spent.toFixed(4)} {budget.currency}</strong>
            {' · '}上限：{budget.limit === null ? '未设置（不阻断任务）' : `${budget.limit} ${budget.currency}`}
            {budget.exceeded && <strong style={{ color: '#c00' }}> · 已超限</strong>}
          </p>
          <label>
            上限（留空 = 不设限）：
            <input
              type="number"
              min={0}
              step="any"
              value={limitInput}
              onChange={(e) => setLimitInput(e.target.value)}
              style={{ marginLeft: 8, padding: 4 }}
            />
          </label>{' '}
          <button onClick={() => void handleSaveBudget(false)} disabled={budgetBusy}>保存</button>{' '}
          <button onClick={() => void handleSaveBudget(true)} disabled={budgetBusy || budget.limit === null}>取消上限</button>
          <p style={{ color: '#999', fontSize: 12 }}>
            预算只用于预估提示与消耗核对，不触发扣费；超限任务需二次确认后才继续。
          </p>
        </div>
      ) : (
        <p style={{ color: '#999' }}>预算信息加载失败，请刷新页面。</p>
      )}
    </div>
  );
}
