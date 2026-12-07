import { useState } from 'react';
import { useParams, Link } from 'react-router-dom';
import { api, type TranslationView } from '../../lib/api';
import { Button } from '../../components/ui/button';
import { Input } from '../../components/ui/input';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '../../components/ui/card';
import { Badge } from '../../components/ui/badge';

/**
 * 多语种译配页（FR-12.5）：为规格生成目标语言译文，不改写源规格快照。
 */
export function TranslationPage() {
  const { specId } = useParams<{ specId: string }>();
  const [language, setLanguage] = useState('en');
  const [translations, setTranslations] = useState<TranslationView[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  async function handleGenerate() {
    if (!specId || !language.trim()) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const view = await api.generateTranslations(specId, language.trim());
      setTranslations((prev) => [...prev.filter((t) => t.language !== view.language), view]);
      setNotice(`已生成 ${view.language} 译文`);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function handleList() {
    if (!specId) return;
    setError(null);
    try {
      const res = await api.listTranslations(specId);
      setTranslations(res.items);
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
        <h1 className="text-2xl font-semibold tracking-tight">多语种译配</h1>
        <p className="text-sm text-muted-foreground">规格 {specId ?? '—'} · 译文不改写源规格（FR-12.5）</p>
      </header>

      {error && <p className="text-sm text-destructive" role="alert">{error}</p>}
      {notice && <p className="text-sm text-success" role="status">{notice}</p>}

      <Card>
        <CardHeader>
          <CardTitle>生成译文</CardTitle>
          <CardDescription>短剧译 dialogue，动漫译 bubbleText</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          <div className="flex items-center gap-2">
            <Input
              value={language}
              onChange={(e) => setLanguage(e.target.value)}
              placeholder="目标语言（如 en / ja / ko）"
              className="w-40"
            />
            <Button onClick={() => void handleGenerate()} disabled={busy || !language.trim()}>
              生成译文
            </Button>
            <Button variant="outline" onClick={() => void handleList()}>
              刷新列表
            </Button>
          </div>

          {translations.length > 0 && (
            <ul className="space-y-3">
              {translations.map((t) => (
                <li key={t.id} className="rounded-md border p-3 text-sm">
                  <div className="flex items-center gap-2">
                    <Badge>{t.language}</Badge>
                    <span className="text-muted-foreground">源语言 {t.sourceLanguage} · {t.kind}</span>
                  </div>
                  {Object.keys(t.shots).length > 0 && (
                    <div className="mt-2 space-y-1">
                      {Object.entries(t.shots).slice(0, 10).map(([shotId, text]) => (
                        <p key={shotId} className="text-xs">
                          <span className="font-mono text-muted-foreground">{shotId}</span>：{text}
                        </p>
                      ))}
                    </div>
                  )}
                  {Object.keys(t.panels).length > 0 && (
                    <div className="mt-2 space-y-1">
                      {Object.entries(t.panels).slice(0, 10).map(([panelId, bubbles]) => (
                        <p key={panelId} className="text-xs">
                          <span className="font-mono text-muted-foreground">{panelId}</span>：{(bubbles as string[]).join(' / ')}
                        </p>
                      ))}
                    </div>
                  )}
                </li>
              ))}
            </ul>
          )}
        </CardContent>
      </Card>
    </div>
  );
}
