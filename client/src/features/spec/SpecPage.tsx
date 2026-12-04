import { useEffect, useState } from 'react';
import { useParams, Link } from 'react-router-dom';
import { api, type RunListView, type SpecVersionView } from '../../lib/api';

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

  if (loading) return <p>加载中…</p>;
  if (!spec) return <p style={{ color: '#c00' }}>规格不存在或加载失败：{error}</p>;

  const bible = spec.storyBible as Record<string, unknown>;
  const shots = (spec.shotList as { shots?: Array<Record<string, unknown>> } | null)?.shots ?? [];

  return (
    <div style={{ maxWidth: 720, margin: '0 auto', padding: 24 }}>
      <p>
        <Link to="/">← 返回工作台</Link> · <Link to="/runs">运行记录</Link>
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
          <button onClick={() => void handleApprove()}>通过</button>
          <input
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="驳回原因（必填）"
            style={{ marginLeft: 8, padding: 4, width: 240 }}
          />
          <button onClick={() => void handleReject()} disabled={!reason.trim()} style={{ marginLeft: 8 }}>
            驳回
          </button>
        </div>
      )}

      {/* M5 恢复语义：只有来源页（本页）可以显式恢复，运行记录页只读。 */}
      {run && (
        <section style={{ marginTop: 24, padding: 12, border: '1px solid #ddd', borderRadius: 4 }}>
          <h2>关联运行</h2>
          <p>
            状态：<strong>{run.status}</strong> · 阶段：{run.currentStage}
            {run.lastError && ` · 最近错误：${String(run.lastError.message ?? JSON.stringify(run.lastError))}`}
          </p>
          {run.status === 'WAITING_RECOVERY' ? (
            <div>
              <p style={{ color: '#c00' }}>
                产线已暂停，恢复位置：{run.checkpointRef ?? '当前阶段'}。后台轮询不会自动清除该状态。
              </p>
              <label>
                恢复说明（必填）：
                <input
                  value={resumeReason}
                  onChange={(e) => setResumeReason(e.target.value)}
                  placeholder="例如：供应商已恢复"
                  style={{ padding: 4, width: 240 }}
                />
              </label>{' '}
              <button onClick={() => void handleResume()} disabled={resuming || !resumeReason.trim()}>
                {resuming ? '恢复中…' : '显式恢复'}
              </button>
            </div>
          ) : (
            <p style={{ color: '#999', fontSize: 12 }}>无需恢复；重试、审批等操作请在本页或对应镜头页面完成。</p>
          )}
        </section>
      )}

      {error && <p style={{ color: '#c00' }}>错误：{error}</p>}
    </div>
  );
}
