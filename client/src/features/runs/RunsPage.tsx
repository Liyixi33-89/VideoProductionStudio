import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type RunListView, type WorkflowEventView } from '../../lib/api';
import { Button } from '../../components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../../components/ui/card';
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '../../components/ui/table';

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

  if (loading) return <p className="p-6 text-sm text-muted-foreground">加载中…</p>;

  return (
    <div className="mx-auto max-w-6xl space-y-6 p-6">
      <nav className="text-sm">
        <Link to="/" className="text-primary hover:underline">← 返回工作台</Link>
      </nav>

      <header className="space-y-2">
        <h1 className="text-2xl font-semibold tracking-tight">运行记录（只读）</h1>
        <p className="text-sm text-muted-foreground">
          本页不提供重试、审批、恢复或取消按钮；失败/暂停记录请通过「来源页」返回对应页面操作。
        </p>
      </header>

      {error && <p className="text-sm text-destructive" role="alert">{error}</p>}

      {runs.length === 0 ? (
        <p className="text-sm text-muted-foreground">暂无运行记录</p>
      ) : (
        <Card>
          <CardContent className="p-0">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>运行 ID</TableHead>
                  <TableHead>类型</TableHead>
                  <TableHead>状态</TableHead>
                  <TableHead>阶段</TableHead>
                  <TableHead>进度</TableHead>
                  <TableHead>消耗</TableHead>
                  <TableHead>恢复位置</TableHead>
                  <TableHead>来源页</TableHead>
                  <TableHead>事件</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {runs.map((run) => (
                  <TableRow key={run.id}>
                    <TableCell className="font-mono text-xs">{run.id}</TableCell>
                    <TableCell>{run.kind}</TableCell>
                    <TableCell>
                      <strong
                        className={
                          run.status === 'WAITING_RECOVERY'
                            ? 'text-destructive'
                            : run.status === 'COMPLETED'
                              ? 'text-success'
                              : undefined
                        }
                      >
                        {run.status}
                      </strong>
                    </TableCell>
                    <TableCell>{run.currentStage}</TableCell>
                    <TableCell>{run.keyframeCount} 关键帧 / {run.clipCount} 片段</TableCell>
                    <TableCell>{run.totalCost.toFixed(4)}</TableCell>
                    <TableCell>{run.checkpointRef ?? '—'}</TableCell>
                    <TableCell>
                      <Link to={run.sourceRoute} className="text-primary hover:underline">打开</Link>
                    </TableCell>
                    <TableCell>
                      <Button variant="ghost" size="sm" onClick={() => void toggleEvents(run.id)}>
                        {expanded === run.id ? '收起' : '查看'}
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      )}

      {expanded && (
        <Card>
          <CardHeader>
            <CardTitle>事件流：{expanded}</CardTitle>
            <CardDescription>append-only 事件</CardDescription>
          </CardHeader>
          <CardContent>
            {(events[expanded] ?? []).length === 0 ? (
              <p className="text-sm text-muted-foreground">暂无事件</p>
            ) : (
              <ol className="space-y-1 font-mono text-xs">
                {(events[expanded] ?? []).map((event) => (
                  <li key={event.id}>
                    {event.createdAt} · {event.type} · {JSON.stringify(event.payload)}
                  </li>
                ))}
              </ol>
            )}
          </CardContent>
        </Card>
      )}
    </div>
  );
}
