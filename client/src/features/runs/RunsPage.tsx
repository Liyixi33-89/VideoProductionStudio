import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type RunListView, type WorkflowEventView } from '../../lib/api';

/**
 * 运行记录（FR-10）：只读列表 —— 状态、进度、消耗、错误、恢复位置、来源页跳转。
 * 重试 / 审批 / 恢复 / 取消均不在本页操作，须回到对应源页面。
 */
export function RunsPage() {
  const [runs, setRuns] = useState<RunListView[]>([]);
  const [events, setEvents] = useState<Record<string, WorkflowEventView[]>>({});
  const [expanded, setExpanded] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.listRuns()
      .then((res) => setRuns(res.items))
      .catch((e) => setError(e instanceof Error ? e.message : String(e)))
      .finally(() => setLoading(false));
  }, []);

  async function toggleEvents(runId: string) {
    if (expanded === runId) {
      setExpanded(null);
      return;
    }
    setExpanded(runId);
    if (!events[runId]) {
      try {
        const res = await api.listRunEvents(runId);
        setEvents((prev) => ({ ...prev, [runId]: res.items }));
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e));
      }
    }
  }

  if (loading) return <p>加载中…</p>;

  return (
    <div style={{ maxWidth: 1080, margin: '0 auto', padding: 24 }}>
      <p><Link to="/">← 返回工作台</Link></p>
      <h1>运行记录（只读）</h1>
      <p style={{ color: '#666' }}>
        本页不提供重试、审批、恢复或取消按钮；失败/暂停记录请通过「来源页」返回对应页面操作。
      </p>
      {error && <p style={{ color: '#c00' }}>错误：{error}</p>}

      {runs.length === 0 ? (
        <p style={{ color: '#999' }}>暂无运行记录</p>
      ) : (
        <table style={{ width: '100%', borderCollapse: 'collapse' }}>
          <thead>
            <tr style={{ textAlign: 'left' }}>
              <th>运行 ID</th><th>类型</th><th>状态</th><th>阶段</th>
              <th>进度</th><th>消耗</th><th>最近错误</th><th>恢复位置</th><th>来源页</th><th>事件</th>
            </tr>
          </thead>
          <tbody>
            {runs.map((run) => (
              <tr key={run.id} style={{ borderTop: '1px solid #eee' }}>
                <td style={{ fontFamily: 'monospace', fontSize: 12 }}>{run.id}</td>
                <td>{run.kind}</td>
                <td style={{ color: run.status === 'WAITING_RECOVERY' ? '#c00' : undefined }}>
                  <strong>{run.status}</strong>
                </td>
                <td>{run.currentStage}</td>
                <td>{run.keyframeCount} 关键帧 / {run.clipCount} 片段</td>
                <td>{run.totalCost.toFixed(4)}</td>
                <td style={{ maxWidth: 200, overflowWrap: 'anywhere', fontSize: 12 }}>
                  {run.lastError ? String(run.lastError.message ?? JSON.stringify(run.lastError)) : '—'}
                </td>
                <td>{run.checkpointRef ?? '—'}</td>
                <td><Link to={run.sourceRoute}>打开</Link></td>
                <td><button onClick={() => void toggleEvents(run.id)}>{expanded === run.id ? '收起' : '查看'}</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {expanded && (
        <section style={{ marginTop: 16 }}>
          <h2>事件流：{expanded}</h2>
          {(events[expanded] ?? []).length === 0 ? (
            <p style={{ color: '#999' }}>暂无事件</p>
          ) : (
            <ol style={{ fontFamily: 'monospace', fontSize: 12 }}>
              {(events[expanded] ?? []).map((event) => (
                <li key={event.id}>
                  {event.createdAt} · {event.type} · {JSON.stringify(event.payload)}
                </li>
              ))}
            </ol>
          )}
        </section>
      )}
    </div>
  );
}
