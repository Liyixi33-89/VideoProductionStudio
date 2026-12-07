import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { createBrowserRouter, RouterProvider } from 'react-router-dom';
import './index.css';
import { WorkspacePage } from './features/workspace/WorkspacePage';
import { SpecPage } from './features/spec/SpecPage';
import { SettingsPage } from './features/settings/SettingsPage';
import { RunsPage } from './features/runs/RunsPage';
import { SeriesPage } from './features/series/SeriesPage';

const router = createBrowserRouter([
  { path: '/', element: <WorkspacePage /> },
  { path: '/projects/:projectId/specs/:specId', element: <SpecPage /> },
  { path: '/settings', element: <SettingsPage /> },
  { path: '/runs', element: <RunsPage /> },
  { path: '/series', element: <SeriesPage /> },
]);

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <RouterProvider router={router} />
  </StrictMode>,
);
