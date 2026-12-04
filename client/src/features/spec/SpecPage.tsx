import { useEffect, useState } from 'react';
import { useParams, Link } from 'react-router-dom';
import { api, type SpecVersionView } from '../../lib/api';

/**
 * 规格确认页：预览 StoryBible + 分镜，支持通过 / 驳回。
 * 骨架版：聚焦 M1 人工确认门。
 */
export function SpecPage() {
  const { specId } = useParams<{ specId: string }>();
  const [spec, setSpec] = useState<SpecVersionView | null>(null);
  const [reason, setReason] = useState('');
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!specId) return;
    api.getSpec(specId)
      .then(setSpec)
      .catch((e) => setError(e instanceof Error ? e.message : String(e)))
      .finally(() => setLoading(false));
  }, [specId]);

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

  if (loading) return <p>加载中…</p>;
  if (!spec) return <p style={{ color: '#c00' }}>规格不存在或加载失败：{error}</p>;

  const bible = spec.storyBible as Record<string, unknown>;
  const shots = (spec.shotList as { shots?: Array<Record<string, unknown>> } | null)?.shots ?? [];

  return (
    <div style={{ maxWidth: 720, margin: '0 auto', padding: 24 }}>
      <p>
        <Link to="/">← 返回工作台</Link>
      </p>
      <h1>规格确认（v{spec.version}）</h1>
      <p>
        状态：<strong>{spec.status}</strong>
        {spec.approvedAt && ` · 通过于 ${spec.approvedAt}`}
        {spec.rejectReason && ` · 驳回原因：${spec.rejectReason}`}
      </p>

      <h2>故事圣经</h2>
      <div style={{ background: '#f7f7f7', padding: 12, borderRadius: 4 }}>
        <p><strong>logline：</strong>{String(bible.logline ?? '')}</p>
        <p><strong>类型：</strong>{String(bible.genre ?? '')}</p>
        <p><strong>画风：</strong>{String(bible.style ?? '')}</p>
      </div>

      <h2>分镜（{shots.length} 镜）</h2>
      {shots.length === 0 ? (
        <p style={{ color: '#999' }}>无分镜</p>
      ) : (
        <ul>
          {shots.map((shot, i) => (
            <li key={String(shot.id ?? i)} style={{ marginBottom: 8 }}>
              镜 {i + 1}：{String(shot.visualPrompt ?? '')} · 景别 {String(shot.shotSize ?? '—')} · 运镜 {String(shot.cameraMovement ?? '—')}
            </li>
          ))}
        </ul>
      )}

      {spec.status === 'DRAFT' && (
        <div style={{ marginTop: 16 }}>
          <button onClick={handleApprove}>通过</button>
          <input
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="驳回原因（必填）"
            style={{ marginLeft: 8, padding: 4, width: 240 }}
          />
          <button onClick={handleReject} disabled={!reason.trim()} style={{ marginLeft: 8 }}>
            驳回
          </button>
        </div>
      )}

      {error && <p style={{ color: '#c00' }}>错误：{error}</p>}
    </div>
  );
}
