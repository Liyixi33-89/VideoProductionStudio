import { useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type SpecVersionView } from '../../lib/api';

/**
 * 工作台：输入创意 → 生成规格草稿 → 查看快照列表。
 * 骨架版：聚焦 M1 对话收敛与规格确认链路，UI 从简。
 */
export function WorkspacePage() {
  const projectId = 'demo-project';
  const [idea, setIdea] = useState('');
  const [kind, setKind] = useState<'drama' | 'manga'>('drama');
  const [specs, setSpecs] = useState<SpecVersionView[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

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

  return (
    <div style={{ maxWidth: 720, margin: '0 auto', padding: 24 }}>
      <h1>Video Production Studio 工作台</h1>
      <p style={{ color: '#666' }}>M1 骨架：对话收敛 → 规格快照 → 人工确认</p>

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
    </div>
  );
}
