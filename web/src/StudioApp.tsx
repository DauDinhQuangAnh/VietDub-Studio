import { lazy, Suspense } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";

import LoadingIndicator from "./components/LoadingIndicator";
import Spinner from "./components/Spinner";

const Analytics = lazy(() => import("./pages/Analytics"));
const JobDashboard = lazy(() => import("./pages/JobDashboard"));
const CreateJob = lazy(() => import("./pages/CreateJob"));
const JobWorkspace = lazy(() => import("./pages/JobWorkspace"));
const SubtitleEditor = lazy(() => import("./pages/SubtitleEditor"));
const VoiceLibrary = lazy(() => import("./pages/VoiceLibrary"));
const MediaDownloader = lazy(() => import("./pages/MediaDownloader"));
const LocalSettings = lazy(() => import("./pages/LocalSettings"));

function PageFallback() {
  return (
    <div className="flex min-h-screen items-center justify-center bg-cream text-sm text-ink-soft">
      <span className="inline-flex items-center gap-2">
        <Spinner /> Đang tải giao diện...
      </span>
    </div>
  );
}

export default function StudioApp() {
  return (
    <BrowserRouter>
      <LoadingIndicator />
      <Suspense fallback={<PageFallback />}>
        <Routes>
          {/* Vào thẳng Studio chính của tool cá nhân */}
          <Route path="/" element={<JobDashboard />} />
          <Route path="/analytics" element={<Analytics />} />
          <Route path="/studio" element={<JobDashboard />} />
          <Route path="/studio/new" element={<CreateJob />} />
          <Route path="/studio/jobs/:id" element={<JobWorkspace />} />
          <Route path="/studio/jobs/:id/edit" element={<SubtitleEditor />} />
          <Route path="/voices" element={<VoiceLibrary />} />
          <Route path="/downloader" element={<MediaDownloader />} />
          <Route path="/admin" element={<LocalSettings />} />

          <Route path="/login" element={<Navigate to="/" replace />} />
          <Route path="/register" element={<Navigate to="/" replace />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Suspense>
    </BrowserRouter>
  );
}
