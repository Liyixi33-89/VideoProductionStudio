import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { createBrowserRouter, RouterProvider } from 'react-router-dom';
import './index.css';
import { ToastProvider } from './components/ui/toast';
import { WorkspacePage } from './features/workspace/WorkspacePage';
import { SpecPage } from './features/spec/SpecPage';
import { SettingsPage } from './features/settings/SettingsPage';
import { RunsPage } from './features/runs/RunsPage';
import { SeriesPage } from './features/series/SeriesPage';
import { DramaPipelinePage } from './features/drama/DramaPipelinePage';
import { MangaPipelinePage } from './features/manga/MangaPipelinePage';
import { CharacterPage } from './features/character/CharacterPage';
import { TranslationPage } from './features/translation/TranslationPage';
import { ToolsPage } from './features/tools/ToolsPage';

const router = createBrowserRouter([
  { path: '/', element: <WorkspacePage /> },
  { path: '/projects/:projectId/specs/:specId', element: <SpecPage /> },
  { path: '/projects/:projectId/specs/:specId/drama', element: <DramaPipelinePage /> },
  { path: '/projects/:projectId/specs/:specId/manga', element: <MangaPipelinePage /> },
  { path: '/specs/:specId/translations', element: <TranslationPage /> },
  { path: '/characters', element: <CharacterPage /> },
  { path: '/tools', element: <ToolsPage /> },
  { path: '/settings', element: <SettingsPage /> },
  { path: '/runs', element: <RunsPage /> },
  { path: '/series', element: <SeriesPage /> },
]);

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ToastProvider>
      <RouterProvider router={router} />
    </ToastProvider>
  </StrictMode>,
);
