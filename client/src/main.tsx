import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { createBrowserRouter, RouterProvider } from 'react-router-dom';
import { WorkspacePage } from './features/workspace/WorkspacePage';
import { SpecPage } from './features/spec/SpecPage';

const router = createBrowserRouter([
  { path: '/', element: <WorkspacePage /> },
  { path: '/projects/:projectId/specs/:specId', element: <SpecPage /> },
]);

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <RouterProvider router={router} />
  </StrictMode>,
);
