import React, { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowUpRight,
  Clock3,
  FileCode2,
  FolderOpen,
  FolderPlus,
  Home,
  Pencil,
  RefreshCw,
  RotateCcw,
  ScanLine,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react';
import type { AuthUser } from './api/authClient';
import { WorkspaceApiError, isAbortError, workspaceClient } from './api/workspaceClient';
import { ConfirmDialog } from './components/ConfirmDialog';
import {
  DevIntelligencePanel,
  type ExplainCodeTrigger,
} from './components/DevIntelligencePanel';
import { DiagnosticsBar } from './components/DiagnosticsBar';
import { FileExplorer } from './components/FileExplorer';
import { PreviewPanel } from './components/PreviewPanel';
import {
  NewProjectModal,
  RenameProjectModal,
  SynthesizeModal,
} from './components/ProjectModals';
import { SourceEditor, type EditorJumpTarget } from './components/SourceEditor';
import type {
  EditorTabState,
  WorkspacePreviewResponse,
  WorkspaceProjectMetadata,
  WorkspaceProjectResponse,
} from './types/workspace';

type MobilePane = 'explorer' | 'editor' | 'preview' | 'ai_dev';
const SpatialLab = lazy(() =>
  import('./SpatialLab').then((module) => ({ default: module.SpatialLab }))
);

type PendingConfirm =
  | { kind: 'delete_project'; projectId: string; projectName: string }
  | { kind: 'reset_project'; projectId: string; projectName: string }
  | { kind: 'delete_entry'; path: string; entryKind: 'file' | 'folder' }
  | { kind: 'discard_tab'; path: string }
  | { kind: 'switch_project'; targetProjectId: string }
  | { kind: 'dashboard' }
  | null;

function formatDashboardDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return 'Recently updated';
  return `Updated ${new Intl.DateTimeFormat(undefined, {
    month: 'short',
    day: 'numeric',
  }).format(date)}`;
}

function sourceModeLabel(sourceMode: WorkspaceProjectMetadata['source_mode']): string {
  switch (sourceMode) {
    case 'blank':
      return 'Blank workspace';
    case 'starter':
      return 'Starter project';
    case 'synthesis_mock':
      return 'Screenshot synthesis';
    case 'synthesis_live':
      return 'AI synthesis';
  }
}

function formatError(err: unknown): string {
  if (err instanceof WorkspaceApiError) {
    return `[${err.errorCode}] ${err.message}`;
  }
  if (err instanceof Error) {
    return err.message;
  }
  return 'Unexpected workspace error occurred.';
}

interface AppProps {
  currentUser?: AuthUser;
  onLogout?: () => void | Promise<void>;
}

export const App: React.FC<AppProps> = ({ currentUser, onLogout }) => {
  const [signingOut, setSigningOut] = useState(false);
  const [projects, setProjects] = useState<WorkspaceProjectMetadata[]>([]);
  const [projectData, setProjectData] = useState<WorkspaceProjectResponse | null>(null);
  const [tabs, setTabs] = useState<EditorTabState[]>([]);
  const [activeTabPath, setActiveTabPath] = useState<string | null>(null);
  const [selectedPath, setSelectedPath] = useState<string | null>(null);
  const [preview, setPreview] = useState<WorkspacePreviewResponse | null>(null);
  const [selectedPreviewEntry, setSelectedPreviewEntry] = useState<string | null>(null);
  const [jumpTarget, setJumpTarget] = useState<EditorJumpTarget | null>(null);
  const [explainRequest, setExplainRequest] = useState<ExplainCodeTrigger | null>(null);

  const [busy, setBusy] = useState(false);
  const [loadingFile, setLoadingFile] = useState(false);
  const [loadingPreview, setLoadingPreview] = useState(false);
  const [errorBanner, setErrorBanner] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState('Ready');
  const [mobilePane, setMobilePane] = useState<MobilePane>('editor');
  const [rightPaneMode, setRightPaneMode] = useState<'preview' | 'ai_dev'>('preview');
  const [spatialLabOpen, setSpatialLabOpen] = useState(false);

  const [newModalOpen, setNewModalOpen] = useState(false);
  const [renameModalOpen, setRenameModalOpen] = useState(false);
  const [synthModalOpen, setSynthModalOpen] = useState(false);
  const [pendingConfirm, setPendingConfirm] = useState<PendingConfirm>(null);

  const mountedRef = useRef(true);
  const tabsRef = useRef<EditorTabState[]>(tabs);
  tabsRef.current = tabs;
  const projectEpochRef = useRef(0);
  const fileReqSeqRef = useRef(0);
  const previewReqSeqRef = useRef(0);
  const openAbortRef = useRef<AbortController | null>(null);
  const fileAbortRef = useRef<AbortController | null>(null);
  const previewAbortRef = useRef<AbortController | null>(null);
  const selectedPreviewEntryRef = useRef<string | null>(selectedPreviewEntry);
  selectedPreviewEntryRef.current = selectedPreviewEntry;
  const jumpSeqRef = useRef(0);
  const explainSeqRef = useRef(0);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      projectEpochRef.current += 1;
      fileReqSeqRef.current += 1;
      previewReqSeqRef.current += 1;
      openAbortRef.current?.abort();
      fileAbortRef.current?.abort();
      previewAbortRef.current?.abort();
    };
  }, []);

  const dirtyPaths = useMemo(
    () =>
      new Set(
        tabs.filter((tab) => tab.draftContent !== tab.savedContent).map((tab) => tab.path)
      ),
    [tabs]
  );

  const dashboardProjects = useMemo(
    () => [...projects].sort((a, b) => b.updated_at_utc.localeCompare(a.updated_at_utc)),
    [projects]
  );
  const dashboardFileCount = useMemo(
    () => projects.reduce((total, project) => total + project.file_count, 0),
    [projects]
  );

  useEffect(() => {
    if (dirtyPaths.size === 0) return undefined;
    const handleBeforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = '';
    };
    window.addEventListener('beforeunload', handleBeforeUnload);
    return () => window.removeEventListener('beforeunload', handleBeforeUnload);
  }, [dirtyPaths.size]);

  const activeProjectId = projectData?.project.project_id ?? null;

  const patchProjectSummary = useCallback((meta: WorkspaceProjectMetadata) => {
    setProjects((prev) => {
      const filtered = prev.filter((item) => item.project_id !== meta.project_id);
      return [meta, ...filtered].sort((a, b) =>
        b.updated_at_utc.localeCompare(a.updated_at_utc)
      );
    });
  }, []);

  const refreshPreviewForProject = useCallback(async (projectId: string, entryPathOverride?: string | null) => {
    const epoch = projectEpochRef.current;
    const seq = ++previewReqSeqRef.current;
    previewAbortRef.current?.abort();
    const controller = new AbortController();
    previewAbortRef.current = controller;
    setLoadingPreview(true);
    const chosenEntry =
      entryPathOverride !== undefined
        ? (entryPathOverride ?? undefined)
        : (selectedPreviewEntryRef.current ?? undefined);
    try {
      const result = await workspaceClient.buildPreview(projectId, chosenEntry, {
        signal: controller.signal,
      });
      if (!mountedRef.current || controller.signal.aborted || epoch !== projectEpochRef.current || seq !== previewReqSeqRef.current) {
        return;
      }
      setPreview(result);
    } catch (err) {
      if (
        controller.signal.aborted ||
        isAbortError(err) ||
        !mountedRef.current ||
        epoch !== projectEpochRef.current ||
        seq !== previewReqSeqRef.current
      ) {
        return;
      }
      setPreview(null);
      setErrorBanner(formatError(err));
    } finally {
      if (mountedRef.current && !controller.signal.aborted && epoch === projectEpochRef.current && seq === previewReqSeqRef.current) {
        setLoadingPreview(false);
      }
    }
  }, []);

  const refreshProjectsList = useCallback(async (): Promise<WorkspaceProjectMetadata[]> => {
    const listed = await workspaceClient.listProjects();
    if (mountedRef.current) {
      setProjects(listed.projects);
    }
    return listed.projects;
  }, []);

  const loadFileIntoEditor = useCallback(async (projectId: string, filePath: string) => {
    const epoch = projectEpochRef.current;
    const seq = ++fileReqSeqRef.current;
    fileAbortRef.current?.abort();
    const controller = new AbortController();
    fileAbortRef.current = controller;
    setLoadingFile(true);
    setErrorBanner(null);
    try {
      const res = await workspaceClient.readFile(projectId, filePath, {
        signal: controller.signal,
      });
      if (!mountedRef.current || controller.signal.aborted || epoch !== projectEpochRef.current || seq !== fileReqSeqRef.current) {
        return;
      }
      const nextTab: EditorTabState = {
        path: res.metadata.path,
        name: res.metadata.name,
        language: res.metadata.language,
        editable: res.metadata.editable,
        readOnlyReason: res.metadata.read_only_reason,
        savedContent: res.content,
        draftContent: res.content,
        savedSha256: res.metadata.sha256,
        byteSize: res.metadata.byte_size,
      };
      setTabs((prev) => {
        const idx = prev.findIndex((t) => t.path === nextTab.path);
        if (idx >= 0) {
          const copy = [...prev];
          copy[idx] = nextTab;
          return copy;
        }
        return [...prev, nextTab];
      });
      setActiveTabPath(nextTab.path);
      setSelectedPath(nextTab.path);
      setMobilePane('editor');
    } catch (err) {
      if (
        controller.signal.aborted ||
        isAbortError(err) ||
        !mountedRef.current ||
        epoch !== projectEpochRef.current ||
        seq !== fileReqSeqRef.current
      ) {
        return;
      }
      setErrorBanner(formatError(err));
    } finally {
      if (mountedRef.current && !controller.signal.aborted && epoch === projectEpochRef.current && seq === fileReqSeqRef.current) {
        setLoadingFile(false);
      }
    }
  }, []);

  const openProjectById = useCallback(
    async (projectId: string, autoOpenFirstFile = true) => {
      const epoch = ++projectEpochRef.current;
      fileReqSeqRef.current += 1;
      previewReqSeqRef.current += 1;
      openAbortRef.current?.abort();
      fileAbortRef.current?.abort();
      previewAbortRef.current?.abort();
      const controller = new AbortController();
      openAbortRef.current = controller;
      setBusy(true);
      setLoadingFile(false);
      setLoadingPreview(false);
      setErrorBanner(null);
      setTabs([]);
      setActiveTabPath(null);
      setSelectedPath(null);
      setPreview(null);
      setSelectedPreviewEntry(null);
      selectedPreviewEntryRef.current = null;
      setJumpTarget(null);
      try {
        const opened = await workspaceClient.openProject(projectId, {
          signal: controller.signal,
        });
        if (!mountedRef.current || controller.signal.aborted || epoch !== projectEpochRef.current) {
          return;
        }
        setProjectData(opened);
        patchProjectSummary(opened.project);
        setStatusMessage(`Opened ${opened.project.name}`);
        const firstEditable = opened.files.find((f) => f.kind === 'file');
        await Promise.all([
          autoOpenFirstFile && firstEditable
            ? loadFileIntoEditor(opened.project.project_id, firstEditable.path)
            : Promise.resolve(),
          refreshPreviewForProject(opened.project.project_id),
        ]);
      } catch (err) {
        if (
          controller.signal.aborted ||
          isAbortError(err) ||
          !mountedRef.current ||
          epoch !== projectEpochRef.current
        ) {
          return;
        }
        setErrorBanner(formatError(err));
      } finally {
        if (mountedRef.current && !controller.signal.aborted && epoch === projectEpochRef.current) {
          setBusy(false);
        }
      }
    },
    [loadFileIntoEditor, patchProjectSummary, refreshPreviewForProject]
  );

  useEffect(() => {
    let cancelled = false;
    const bootstrap = async () => {
      setBusy(true);
      try {
        const list = await workspaceClient.listProjects();
        if (cancelled) return;
        setProjects(list.projects);
        if (list.projects.length > 0 && !currentUser) {
          await openProjectById(list.projects[0].project_id);
        } else if (list.projects.length === 0) {
          setStatusMessage('No projects yet — create or synthesize one to begin.');
        } else {
          setStatusMessage('Dashboard ready');
        }
      } catch (err) {
        if (!cancelled) {
          setErrorBanner(formatError(err));
        }
      } finally {
        if (!cancelled) setBusy(false);
      }
    };
    void bootstrap();
    return () => {
      cancelled = true;
    };
  }, [currentUser, openProjectById]);

  const handleSelectFile = useCallback(
    (path: string) => {
      if (!activeProjectId) return;
      setSelectedPath(path);
      const existing = tabsRef.current.find((tab) => tab.path === path);
      if (existing) {
        fileReqSeqRef.current += 1;
        fileAbortRef.current?.abort();
        setLoadingFile(false);
        setActiveTabPath(path);
        setMobilePane('editor');
        return;
      }
      void loadFileIntoEditor(activeProjectId, path);
    },
    [activeProjectId, loadFileIntoEditor]
  );

  const handleCloseTab = useCallback(
    (path: string) => {
      if (dirtyPaths.has(path)) {
        setPendingConfirm({ kind: 'discard_tab', path });
        return;
      }
      setTabs((prev) => {
        const remaining = prev.filter((tab) => tab.path !== path);
        setActiveTabPath((curr) =>
          curr === path ? (remaining[remaining.length - 1]?.path ?? null) : curr
        );
        return remaining;
      });
    },
    [dirtyPaths]
  );

  const handleChangeDraft = useCallback((path: string, content: string) => {
    setTabs((prev) =>
      prev.map((tab) => (tab.path === path ? { ...tab, draftContent: content } : tab))
    );
  }, []);

  const handleSaveActive = useCallback(async () => {
    if (!activeProjectId || !activeTabPath) return;
    const targetTab = tabsRef.current.find((tab) => tab.path === activeTabPath);
    if (!targetTab || !targetTab.editable) return;

    setBusy(true);
    setErrorBanner(null);
    try {
      const saved = await workspaceClient.saveFile(activeProjectId, {
        path: targetTab.path,
        content: targetTab.draftContent,
        expected_sha256: targetTab.savedSha256,
      });
      setTabs((prev) =>
        prev.map((tab) =>
          tab.path === targetTab.path
            ? {
                ...tab,
                savedContent: saved.content,
                draftContent: saved.content,
                savedSha256: saved.metadata.sha256,
                byteSize: saved.metadata.byte_size,
              }
            : tab
        )
      );
      const [refreshedProject] = await Promise.all([
        workspaceClient.openProject(activeProjectId),
        refreshPreviewForProject(activeProjectId),
      ]);
      setProjectData(refreshedProject);
      patchProjectSummary(refreshedProject.project);
      setStatusMessage(`Saved ${targetTab.path}`);
    } catch (err) {
      if (!isAbortError(err)) {
        setErrorBanner(formatError(err));
      }
    } finally {
      setBusy(false);
    }
  }, [activeProjectId, activeTabPath, patchProjectSummary, refreshPreviewForProject]);

  const handleSaveAll = useCallback(async () => {
    if (!activeProjectId) return;
    const dirtyTabs = tabsRef.current.filter(
      (tab) => tab.editable && tab.draftContent !== tab.savedContent
    );
    if (dirtyTabs.length === 0) return;

    setBusy(true);
    setErrorBanner(null);
    try {
      const res = await workspaceClient.batchSaveFiles(
        activeProjectId,
        dirtyTabs.map((tab) => ({
          path: tab.path,
          content: tab.draftContent,
          expected_sha256: tab.savedSha256,
        }))
      );
      const byPath = new Map(res.saved_files.map((meta) => [meta.path, meta]));
      setTabs((prev) =>
        prev.map((tab) => {
          const updatedMeta = byPath.get(tab.path);
          if (!updatedMeta) return tab;
          return {
            ...tab,
            savedContent: tab.draftContent,
            savedSha256: updatedMeta.sha256,
            byteSize: updatedMeta.byte_size,
          };
        })
      );
      patchProjectSummary(res.project);
      const [refreshedProject] = await Promise.all([
        workspaceClient.openProject(activeProjectId),
        refreshPreviewForProject(activeProjectId),
      ]);
      setProjectData(refreshedProject);
      patchProjectSummary(refreshedProject.project);
      setStatusMessage(`Saved ${res.saved_files.length} file(s)`);
    } catch (err) {
      if (!isAbortError(err)) {
        setErrorBanner(formatError(err));
      }
    } finally {
      setBusy(false);
    }
  }, [activeProjectId, patchProjectSummary, refreshPreviewForProject]);

  const handleRevertActive = useCallback(() => {
    if (!activeTabPath) return;
    setTabs((prev) =>
      prev.map((tab) =>
        tab.path === activeTabPath ? { ...tab, draftContent: tab.savedContent } : tab
      )
    );
    setStatusMessage(`Reverted ${activeTabPath}`);
  }, [activeTabPath]);

  const handleCreateEntry = useCallback(
    async (path: string, kind: 'file' | 'folder', content?: string) => {
      if (!activeProjectId) return;
      setBusy(true);
      setErrorBanner(null);
      try {
        const updated = await workspaceClient.createEntry(activeProjectId, {
          path,
          kind,
          content,
        });
        setProjectData(updated);
        patchProjectSummary(updated.project);
        await Promise.all([
          kind === 'file' ? loadFileIntoEditor(activeProjectId, path) : Promise.resolve(),
          refreshPreviewForProject(activeProjectId),
        ]);
        setStatusMessage(`Created ${kind} ${path}`);
      } catch (err) {
        setErrorBanner(formatError(err));
      } finally {
        setBusy(false);
      }
    },
    [activeProjectId, loadFileIntoEditor, patchProjectSummary, refreshPreviewForProject]
  );

  const handleMoveEntry = useCallback(
    async (sourcePath: string, destPath: string) => {
      if (!activeProjectId) return;
      setBusy(true);
      setErrorBanner(null);
      try {
        const updated = await workspaceClient.moveEntry(activeProjectId, {
          source_path: sourcePath,
          dest_path: destPath,
        });
        setProjectData(updated);
        setTabs((prev) =>
          prev.map((tab) => {
            if (tab.path === sourcePath) {
              const name = destPath.split('/').pop() ?? destPath;
              return { ...tab, path: destPath, name };
            }
            if (tab.path.startsWith(`${sourcePath}/`)) {
              const suffix = tab.path.slice(sourcePath.length);
              const nextPath = `${destPath}${suffix}`;
              const name = nextPath.split('/').pop() ?? nextPath;
              return { ...tab, path: nextPath, name };
            }
            return tab;
          })
        );
        setActiveTabPath((curr) => {
          if (!curr) return null;
          if (curr === sourcePath) return destPath;
          if (curr.startsWith(`${sourcePath}/`)) {
            return `${destPath}${curr.slice(sourcePath.length)}`;
          }
          return curr;
        });
        patchProjectSummary(updated.project);
        await refreshPreviewForProject(activeProjectId);
        setStatusMessage(`Moved ${sourcePath} -> ${destPath}`);
      } catch (err) {
        setErrorBanner(formatError(err));
      } finally {
        setBusy(false);
      }
    },
    [activeProjectId, patchProjectSummary, refreshPreviewForProject]
  );

  const handleRefreshExplorer = useCallback(async () => {
    if (!activeProjectId) return;
    setBusy(true);
    setErrorBanner(null);
    try {
      const updated = await workspaceClient.openProject(activeProjectId);
      setProjectData(updated);
      setStatusMessage('Explorer synchronized');
    } catch (err) {
      setErrorBanner(formatError(err));
    } finally {
      setBusy(false);
    }
  }, [activeProjectId]);

  const handleProjectSelectChange = (targetProjectId: string) => {
    if (!targetProjectId || targetProjectId === activeProjectId) return;
    if (dirtyPaths.size > 0) {
      setPendingConfirm({ kind: 'switch_project', targetProjectId });
      return;
    }
    void openProjectById(targetProjectId);
  };

  const clearProjectForDashboard = () => {
    projectEpochRef.current += 1;
    fileReqSeqRef.current += 1;
    previewReqSeqRef.current += 1;
    openAbortRef.current?.abort();
    fileAbortRef.current?.abort();
    previewAbortRef.current?.abort();
    setProjectData(null);
    setTabs([]);
    setActiveTabPath(null);
    setSelectedPath(null);
    setPreview(null);
    setSelectedPreviewEntry(null);
    selectedPreviewEntryRef.current = null;
    setLoadingFile(false);
    setLoadingPreview(false);
    setErrorBanner(null);
    setRightPaneMode('preview');
    setStatusMessage('Dashboard ready');
  };

  const handleReturnToDashboard = () => {
    if (dirtyPaths.size > 0) {
      setPendingConfirm({ kind: 'dashboard' });
      return;
    }
    clearProjectForDashboard();
  };

  const handleCreateProject = async (payload: {
    name: string;
    description: string;
    starter_template: 'blank' | 'static_html';
  }) => {
    setBusy(true);
    setErrorBanner(null);
    try {
      const created = await workspaceClient.createProject(payload);
      const epoch = ++projectEpochRef.current;
      fileReqSeqRef.current += 1;
      previewReqSeqRef.current += 1;
      fileAbortRef.current?.abort();
      previewAbortRef.current?.abort();
      setNewModalOpen(false);
      setTabs([]);
      setActiveTabPath(null);
      setPreview(null);
      setSelectedPreviewEntry(null);
      selectedPreviewEntryRef.current = null;
      setProjectData(created);
      patchProjectSummary(created.project);
      const firstFile = created.files.find((f) => f.kind === 'file');
      await Promise.all([
        firstFile ? loadFileIntoEditor(created.project.project_id, firstFile.path) : Promise.resolve(),
        refreshPreviewForProject(created.project.project_id),
      ]);
      if (epoch === projectEpochRef.current) {
        setStatusMessage(`Created project ${created.project.name}`);
      }
    } catch (err) {
      setErrorBanner(formatError(err));
    } finally {
      setBusy(false);
    }
  };

  const handleRenameProject = async (payload: { name: string; description: string }) => {
    if (!activeProjectId) return;
    setBusy(true);
    setErrorBanner(null);
    try {
      const renamed = await workspaceClient.renameProject(activeProjectId, payload);
      setProjectData(renamed);
      patchProjectSummary(renamed.project);
      setRenameModalOpen(false);
      setStatusMessage(`Renamed workspace to ${renamed.project.name}`);
    } catch (err) {
      setErrorBanner(formatError(err));
    } finally {
      setBusy(false);
    }
  };

  const handleSynthesizeUpload = async (formData: FormData) => {
    setBusy(true);
    setErrorBanner(null);
    try {
      const created = await workspaceClient.synthesizeAndInit(formData);
      ++projectEpochRef.current;
      fileReqSeqRef.current += 1;
      previewReqSeqRef.current += 1;
      fileAbortRef.current?.abort();
      previewAbortRef.current?.abort();
      setSynthModalOpen(false);
      setTabs([]);
      setActiveTabPath(null);
      setPreview(null);
      setSelectedPreviewEntry(null);
      selectedPreviewEntryRef.current = null;
      setProjectData(created);
      patchProjectSummary(created.project);
      const firstFile = created.files.find((f) => f.kind === 'file');
      await Promise.all([
        firstFile ? loadFileIntoEditor(created.project.project_id, firstFile.path) : Promise.resolve(),
        refreshPreviewForProject(created.project.project_id),
      ]);
      setStatusMessage(`Initialized synthesized workspace ${created.project.name}`);
    } catch (err) {
      setErrorBanner(formatError(err));
    } finally {
      setBusy(false);
    }
  };

  const handleSynthesizeJson = async (payload: {
    project_name: string;
    description: string;
    synthesis_result: Record<string, unknown>;
  }) => {
    setBusy(true);
    setErrorBanner(null);
    try {
      const created = await workspaceClient.initFromSynthesisJson(payload);
      ++projectEpochRef.current;
      fileReqSeqRef.current += 1;
      previewReqSeqRef.current += 1;
      fileAbortRef.current?.abort();
      previewAbortRef.current?.abort();
      setSynthModalOpen(false);
      setTabs([]);
      setActiveTabPath(null);
      setPreview(null);
      setSelectedPreviewEntry(null);
      selectedPreviewEntryRef.current = null;
      setProjectData(created);
      patchProjectSummary(created.project);
      const firstFile = created.files.find((f) => f.kind === 'file');
      await Promise.all([
        firstFile ? loadFileIntoEditor(created.project.project_id, firstFile.path) : Promise.resolve(),
        refreshPreviewForProject(created.project.project_id),
      ]);
      setStatusMessage(`Initialized workspace from synthesis JSON`);
    } catch (err) {
      setErrorBanner(formatError(err));
    } finally {
      setBusy(false);
    }
  };

  const handleExecuteConfirm = async () => {
    if (!pendingConfirm) return;
    const action = pendingConfirm;
    setPendingConfirm(null);

    if (action.kind === 'dashboard') {
      clearProjectForDashboard();
      return;
    }

    if (action.kind === 'discard_tab') {
      setTabs((prev) => {
        const remaining = prev.filter((tab) => tab.path !== action.path);
        setActiveTabPath((curr) =>
          curr === action.path ? (remaining[remaining.length - 1]?.path ?? null) : curr
        );
        return remaining;
      });
      return;
    }

    if (action.kind === 'switch_project') {
      await openProjectById(action.targetProjectId);
      return;
    }

    if (action.kind === 'delete_entry' && activeProjectId) {
      setBusy(true);
      setErrorBanner(null);
      try {
        const updated = await workspaceClient.deleteEntry(activeProjectId, action.path);
        setProjectData(updated);
        setTabs((prev) => {
          const remaining = prev.filter(
            (tab) => tab.path !== action.path && !tab.path.startsWith(`${action.path}/`)
          );
          setActiveTabPath((curr) =>
            curr && (curr === action.path || curr.startsWith(`${action.path}/`))
              ? (remaining[remaining.length - 1]?.path ?? null)
              : curr
          );
          return remaining;
        });
        patchProjectSummary(updated.project);
        await refreshPreviewForProject(activeProjectId);
        setStatusMessage(`Deleted ${action.path}`);
      } catch (err) {
        setErrorBanner(formatError(err));
      } finally {
        setBusy(false);
      }
      return;
    }

    if (action.kind === 'reset_project') {
      setBusy(true);
      setErrorBanner(null);
      setTabs([]);
      setActiveTabPath(null);
      setSelectedPath(null);
      setPreview(null);
      setSelectedPreviewEntry(null);
      selectedPreviewEntryRef.current = null;
      try {
        const resetRes = await workspaceClient.resetProject(action.projectId);
        setProjectData(resetRes);
        patchProjectSummary(resetRes.project);
        await refreshPreviewForProject(action.projectId);
        setStatusMessage(`Reset workspace ${action.projectName}`);
      } catch (err) {
        setErrorBanner(formatError(err));
      } finally {
        setBusy(false);
      }
      return;
    }

    if (action.kind === 'delete_project') {
      setBusy(true);
      setErrorBanner(null);
      setTabs([]);
      setActiveTabPath(null);
      setSelectedPath(null);
      setPreview(null);
      setSelectedPreviewEntry(null);
      selectedPreviewEntryRef.current = null;
      try {
        await workspaceClient.deleteProject(action.projectId);
        const remaining = await refreshProjectsList();
        if (remaining.length > 0) {
          await openProjectById(remaining[0].project_id);
        } else {
          setProjectData(null);
          setStatusMessage(`Deleted project ${action.projectName}`);
        }
      } catch (err) {
        setErrorBanner(formatError(err));
      } finally {
        setBusy(false);
      }
    }
  };

  const handleWorkspaceMutatedByPlan = useCallback(async () => {
    if (!activeProjectId) return;
    const epoch = projectEpochRef.current;
    const [updated] = await Promise.all([
      workspaceClient.openProject(activeProjectId),
      refreshPreviewForProject(activeProjectId),
    ]);
    if (!mountedRef.current || epoch !== projectEpochRef.current) return;
    setProjectData(updated);
    patchProjectSummary(updated.project);

    const byPath = new Map(updated.files.map((f) => [f.path, f]));
    const currentTabs = tabsRef.current;
    const tabsToReload = currentTabs.filter((tab) => {
      const meta = byPath.get(tab.path);
      return meta && tab.draftContent === tab.savedContent && meta.sha256 !== tab.savedSha256;
    });

    const reloadedEntries = await Promise.all(
      tabsToReload.map((tab) => workspaceClient.readFile(activeProjectId, tab.path))
    );
    if (!mountedRef.current || epoch !== projectEpochRef.current) return;
    const reloadedByPath = new Map(reloadedEntries.map((res) => [res.metadata.path, res]));

    setTabs((prev) => {
      const nextTabs = prev
        .filter((tab) => byPath.has(tab.path))
        .map((tab) => {
          const fresh = reloadedByPath.get(tab.path);
          if (!fresh) return tab;
          return {
            ...tab,
            savedContent: fresh.content,
            draftContent: fresh.content,
            savedSha256: fresh.metadata.sha256,
            byteSize: fresh.metadata.byte_size,
            editable: fresh.metadata.editable,
            readOnlyReason: fresh.metadata.read_only_reason,
          };
        });
      setActiveTabPath((curr) =>
        curr && byPath.has(curr) ? curr : (nextTabs[0]?.path ?? null)
      );
      return nextTabs;
    });
  }, [activeProjectId, patchProjectSummary, refreshPreviewForProject]);

  const htmlEntryPaths = useMemo(
    () =>
      (projectData?.files ?? [])
        .filter((f) => f.kind === 'file' && f.extension === '.html')
        .map((f) => f.path),
    [projectData]
  );

  const hasUnsavedPreviewEdits = useMemo(
    () =>
      tabs.some(
        (t) => t.draftContent !== t.savedContent && /\.(?:html|css|svg)$/i.test(t.path)
      ),
    [tabs]
  );

  const handleOpenFileAtLine = useCallback(
    (path: string, lineHint?: number | null) => {
      if (!activeProjectId) return;
      handleSelectFile(path);
      if (lineHint && lineHint > 0) {
        setJumpTarget({ path, line: lineHint, seq: ++jumpSeqRef.current });
      }
    },
    [activeProjectId, handleSelectFile]
  );

  const handleExplainFromEditor = useCallback(
    (payload: {
      path: string;
      selectedCode: string | null;
      startLine: number | null;
      endLine: number | null;
    }) => {
      setExplainRequest({ ...payload, seq: ++explainSeqRef.current });
      setRightPaneMode('ai_dev');
      setMobilePane('ai_dev');
    },
    []
  );

  const confirmDialogProps = useMemo(() => {
    if (!pendingConfirm) {
      return { open: false, title: '', message: '', danger: false, confirmLabel: 'Confirm' };
    }
    switch (pendingConfirm.kind) {
      case 'delete_project':
        return {
          open: true,
          title: 'Delete Workspace Project',
          message: `Permanently delete "${pendingConfirm.projectName}" and all of its files? This cannot be undone.`,
          danger: true,
          confirmLabel: 'Delete Project',
        };
      case 'reset_project':
        return {
          open: true,
          title: 'Reset Workspace Files',
          message: `Reset "${pendingConfirm.projectName}" to an empty workspace and discard all active files and unsaved edits?`,
          danger: true,
          confirmLabel: 'Reset Workspace',
        };
      case 'delete_entry':
        return {
          open: true,
          title: `Delete ${pendingConfirm.entryKind === 'folder' ? 'Folder' : 'File'}`,
          message: `Delete "${pendingConfirm.path}" from this workspace?`,
          danger: true,
          confirmLabel: 'Delete',
        };
      case 'discard_tab':
        return {
          open: true,
          title: 'Unsaved Changes',
          message: `Close "${pendingConfirm.path}" and discard unsaved edits?`,
          danger: true,
          confirmLabel: 'Discard Changes',
        };
      case 'switch_project':
        return {
          open: true,
          title: 'Discard Unsaved Changes',
          message: `Switch workspace and discard ${dirtyPaths.size} unsaved file(s)?`,
          danger: true,
          confirmLabel: 'Switch & Discard',
        };
      case 'dashboard':
        return {
          open: true,
          title: 'Return to Dashboard',
          message: `Return to the dashboard and discard ${dirtyPaths.size} unsaved file(s)?`,
          danger: true,
          confirmLabel: 'Discard & Continue',
        };
    }
  }, [pendingConfirm, dirtyPaths.size]);

  if (spatialLabOpen) {
    return (
      <Suspense fallback={<main className="auth-loading" role="status">Loading Spatial Lab…</main>}>
        <SpatialLab onBack={() => setSpatialLabOpen(false)} />
      </Suspense>
    );
  }

  return (
    <div className="ws-shell">
      <header className="ws-topbar">
        <div className="ws-brand">
          <div className="ws-brand-mark" aria-hidden="true">
            A3
          </div>
          <div className="ws-brand-copy">
            <span className="ws-brand-title">AetherUI 3D</span>
            <span className="ws-brand-subtitle">Development workspace</span>
          </div>
        </div>

        {(projectData || !currentUser) && <div className="ws-project-bar">
          <label className="ws-project-picker">
            <span>Workspace</span>
            <select
              className="ws-select"
              aria-label="Active workspace project"
              value={activeProjectId ?? ''}
              disabled={busy || projects.length === 0}
              onChange={(e) => handleProjectSelectChange(e.target.value)}
            >
              {projects.length === 0 ? (
                <option value="">No projects yet</option>
              ) : (
                projects.map((p) => (
                  <option key={p.project_id} value={p.project_id}>
                    {p.name} ({p.file_count} files)
                  </option>
                ))
              )}
            </select>
          </label>

          {currentUser && projectData && (
            <button
              type="button"
              className="ws-btn ws-dashboard-nav"
              disabled={busy}
              onClick={handleReturnToDashboard}
            >
              <Home size={14} aria-hidden="true" />
              Dashboard
            </button>
          )}

          <div className="ws-primary-actions" role="group" aria-label="Create and explore">
            <button
              type="button"
              className="ws-btn ws-btn-primary"
              disabled={busy}
              onClick={() => setNewModalOpen(true)}
            >
              <FolderPlus size={13} aria-hidden="true" />
              New Project
            </button>

            <button
              type="button"
              className="ws-btn"
              disabled={busy}
              onClick={() => setSynthModalOpen(true)}
            >
              <Sparkles size={13} aria-hidden="true" />
              Synthesize UI
            </button>
            <button
              type="button"
              className="ws-btn"
              disabled={busy}
              onClick={() => setSpatialLabOpen(true)}
            >
              <ScanLine size={13} aria-hidden="true" />
              Spatial Lab
            </button>
          </div>

          {projectData && (
            <div className="ws-project-management" role="group" aria-label="Project settings">
              <button
                type="button"
                className="ws-btn"
                aria-label="Rename Project"
                disabled={busy}
                onClick={() => setRenameModalOpen(true)}
              >
                <Pencil size={13} aria-hidden="true" />
                Rename
              </button>
              <button
                type="button"
                className="ws-btn"
                aria-label="Reset Project"
                disabled={busy}
                onClick={() =>
                  setPendingConfirm({
                    kind: 'reset_project',
                    projectId: projectData.project.project_id,
                    projectName: projectData.project.name,
                  })
                }
              >
                <RotateCcw size={13} aria-hidden="true" />
                Reset
              </button>
              <button
                type="button"
                className="ws-btn ws-btn-danger"
                aria-label="Delete Project"
                disabled={busy}
                onClick={() =>
                  setPendingConfirm({
                    kind: 'delete_project',
                    projectId: projectData.project.project_id,
                    projectName: projectData.project.name,
                  })
                }
              >
                <Trash2 size={13} aria-hidden="true" />
                Delete
              </button>
            </div>
          )}
        </div>}
        {currentUser && onLogout && (
          <details className="ws-account-menu">
            <summary
              role="button"
              aria-label={`Account menu for ${currentUser.email}`}
            >
              <span className="ws-account-avatar" aria-hidden="true">
                {currentUser.email.slice(0, 1).toUpperCase()}
              </span>
              <span className="ws-account-summary-email" aria-hidden="true">{currentUser.email}</span>
              <span className="ws-account-chevron" aria-hidden="true">⌄</span>
            </summary>
            <div className="ws-account-popover">
              <span className="ws-account-email">{currentUser.email}</span>
              <button
                type="button"
                className="ws-btn"
                disabled={signingOut}
                onClick={async () => {
                  setSigningOut(true);
                  try {
                    await onLogout();
                  } finally {
                    setSigningOut(false);
                  }
                }}
              >
                {signingOut ? 'Signing out...' : 'Sign out'}
              </button>
            </div>
          </details>
        )}
      </header>

      <div>
        {errorBanner && (
          <div className="ws-banner-error" role="alert">
            <span>{errorBanner}</span>
            <button
              type="button"
              className="ws-btn ws-btn-ghost"
              aria-label="Dismiss error"
              onClick={() => setErrorBanner(null)}
            >
              <X size={14} aria-hidden="true" />
            </button>
          </div>
        )}

        {projectData && <nav className="ws-mobile-tabs" aria-label="Workspace panel navigation">
          <button
            type="button"
            className={mobilePane === 'explorer' ? 'ws-btn ws-btn-primary' : 'ws-btn'}
            onClick={() => setMobilePane('explorer')}
          >
            Explorer
          </button>
          <button
            type="button"
            className={mobilePane === 'editor' ? 'ws-btn ws-btn-primary' : 'ws-btn'}
            onClick={() => setMobilePane('editor')}
          >
            Editor
          </button>
          <button
            type="button"
            className={mobilePane === 'preview' ? 'ws-btn ws-btn-primary' : 'ws-btn'}
            onClick={() => {
              setRightPaneMode('preview');
              setMobilePane('preview');
            }}
          >
            Preview
          </button>
          <button
            type="button"
            className={mobilePane === 'ai_dev' ? 'ws-btn ws-btn-primary' : 'ws-btn'}
            onClick={() => {
              setRightPaneMode('ai_dev');
              setMobilePane('ai_dev');
            }}
          >
            AI Studio
          </button>
        </nav>}
      </div>

      <main className="ws-workspace-grid">
        {!projectData ? busy ? (
          <section className="ws-pane ws-welcome" aria-label="Loading workspace">
            <div className="ws-welcome-content" role="status" aria-live="polite">
              <span className="ws-loading-mark" aria-hidden="true">
                <RefreshCw size={17} />
              </span>
              <strong>Loading your workspace</strong>
              <span>Checking available projects and preparing the editor…</span>
            </div>
          </section>
        ) : (
          <section
            className={currentUser ? 'ws-pane ws-welcome ws-dashboard' : 'ws-pane ws-welcome'}
            aria-label={currentUser ? 'Workspace dashboard' : 'Welcome to AetherUI 3D'}
          >
            {currentUser ? (
              <div className="ws-dashboard-content">
                <div className="ws-dashboard-intro">
                  <div>
                    <span className="ws-dashboard-eyebrow">YOUR CREATIVE WORKSPACE</span>
                    <h1>Welcome back.</h1>
                    <p>Pick up where you left off, or start building something new.</p>
                  </div>
                </div>

                <div className="ws-dashboard-feature-grid">
                  <section className="ws-dashboard-hero">
                    <span className="ws-dashboard-hero-kicker">
                      <Sparkles size={14} aria-hidden="true" />
                      DESIGN · BUILD · REFINE
                    </span>
                    <h2>Your next great interface starts here.</h2>
                    <p>
                      Create a project, shape a design from a screenshot, or explore
                      spatial layouts — all in one focused workspace.
                    </p>
                    <div className="ws-dashboard-actions">
                      <button
                        type="button"
                        className="ws-btn ws-btn-primary"
                        onClick={() => setNewModalOpen(true)}
                      >
                        <FolderPlus size={15} aria-hidden="true" />
                        New project
                        <ArrowUpRight size={14} aria-hidden="true" />
                      </button>
                      <button
                        type="button"
                        className="ws-btn"
                        onClick={() => setSynthModalOpen(true)}
                      >
                        <Sparkles size={14} aria-hidden="true" />
                        Synthesize from screenshot
                      </button>
                      <button
                        type="button"
                        className="ws-btn"
                        onClick={() => setSpatialLabOpen(true)}
                      >
                        <ScanLine size={14} aria-hidden="true" />
                        Spatial Lab
                      </button>
                    </div>
                  </section>

                  <aside className="ws-dashboard-overview" aria-label="Workspace overview">
                    <div className="ws-dashboard-overview-heading">
                      <span>Workspace overview</span>
                      <span>YOUR DATA</span>
                    </div>
                    <div className="ws-dashboard-stat-grid">
                      <div className="ws-dashboard-stat">
                        <FolderOpen size={16} aria-hidden="true" />
                        <strong>{projects.length}</strong>
                        <span>{projects.length === 1 ? 'project' : 'projects'}</span>
                      </div>
                      <div className="ws-dashboard-stat">
                        <FileCode2 size={16} aria-hidden="true" />
                        <strong>{dashboardFileCount}</strong>
                        <span>{dashboardFileCount === 1 ? 'file' : 'files'}</span>
                      </div>
                    </div>
                    <p>Counts reflect the projects in your workspace.</p>
                  </aside>
                </div>

                <section className="ws-dashboard-projects" aria-labelledby="ws-projects-heading">
                  <div className="ws-dashboard-section-heading">
                    <div>
                      <span className="ws-dashboard-eyebrow">PICK UP WHERE YOU LEFT OFF</span>
                      <h2 id="ws-projects-heading">Your projects</h2>
                    </div>
                    <span className="ws-dashboard-project-count">
                      {projects.length} {projects.length === 1 ? 'workspace' : 'workspaces'}
                    </span>
                  </div>

                  {dashboardProjects.length > 0 ? (
                    <div className="ws-dashboard-project-grid">
                      {dashboardProjects.map((project) => (
                        <article className="ws-dashboard-project-card" key={project.project_id}>
                          <div className="ws-dashboard-project-top">
                            <span className="ws-dashboard-project-icon" aria-hidden="true">
                              <FolderOpen size={17} />
                            </span>
                            <span className="ws-dashboard-project-source">
                              {sourceModeLabel(project.source_mode)}
                            </span>
                          </div>
                          <h3>{project.name}</h3>
                          <p className="ws-dashboard-project-description">
                            {project.description.trim() || 'No description added.'}
                          </p>
                          <div className="ws-dashboard-project-meta">
                            <span>
                              <FileCode2 size={13} aria-hidden="true" />
                              {project.file_count} {project.file_count === 1 ? 'file' : 'files'}
                            </span>
                            <span>
                              <Clock3 size={13} aria-hidden="true" />
                              {formatDashboardDate(project.updated_at_utc)}
                            </span>
                          </div>
                          <button
                            type="button"
                            className="ws-dashboard-open"
                            disabled={busy}
                            onClick={() => void openProjectById(project.project_id)}
                          >
                            Open workspace
                            <ArrowUpRight size={15} aria-hidden="true" />
                          </button>
                        </article>
                      ))}
                    </div>
                  ) : (
                    <div className="ws-dashboard-empty">
                      <span className="ws-dashboard-empty-icon" aria-hidden="true">
                        <FolderPlus size={19} />
                      </span>
                      <div>
                        <h3>Your projects will appear here</h3>
                        <p>
                          Start with a blank workspace or a ready-to-edit starter project.
                          Your work stays private to your account.
                        </p>
                      </div>
                      <button
                        type="button"
                        className="ws-btn"
                        onClick={() => setNewModalOpen(true)}
                      >
                        Create your first project
                      </button>
                    </div>
                  )}
                </section>
              </div>
            ) : (
            <div className="ws-welcome-content">
              <div className="ws-welcome-eyebrow">
                <span className="ws-brand-mark" aria-hidden="true">A3</span>
                <span>Design · Build · Refine</span>
              </div>
              <h1 className="ws-welcome-title">
                AETHERUI 3D
              </h1>
              <p className="ws-welcome-description">
                An AI-powered development workspace to understand, edit, preview and improve web projects.
              </p>

              <div className="ws-welcome-steps">
                <div className="ws-welcome-step">
                  <span className="ws-step-number">01</span>
                  <strong>Open a project</strong>
                  <div>
                    Create a starter workspace or synthesize one from a UI screenshot.
                  </div>
                </div>
                <div className="ws-welcome-step">
                  <span className="ws-step-number">02</span>
                  <strong>Edit and preview</strong>
                  <div>
                    Browse files, edit code, and test layouts in an isolated live preview.
                  </div>
                </div>
                <div className="ws-welcome-step">
                  <span className="ws-step-number">03</span>
                  <strong>Improve with AI</strong>
                  <div>
                    Explain code, analyze designs, and review changes before applying.
                  </div>
                </div>
              </div>

              <div className="ws-welcome-actions">
                <button
                  type="button"
                  className="ws-btn ws-btn-primary"
                  onClick={() => setNewModalOpen(true)}
                >
                  <FolderPlus size={14} aria-hidden="true" />
                  Create New Project
                </button>
                <button
                  type="button"
                  className="ws-btn"
                  disabled={busy || projects.length === 0}
                  title={projects.length === 0 ? 'There are no existing projects to open yet.' : 'Open the most recently updated project'}
                  onClick={() => {
                    const mostRecent = projects[0];
                    if (mostRecent) void openProjectById(mostRecent.project_id);
                  }}
                >
                  <FolderPlus size={14} aria-hidden="true" />
                  Open Existing Project
                </button>
                <button
                  type="button"
                  className="ws-btn"
                  onClick={() => setSynthModalOpen(true)}
                >
                  <Sparkles size={14} aria-hidden="true" />
                  Synthesize from Screenshot
                </button>
                <button
                  type="button"
                  className="ws-btn"
                  onClick={() => setSpatialLabOpen(true)}
                >
                  <ScanLine size={14} aria-hidden="true" />
                  Open Spatial Lab
                </button>
              </div>
            </div>
            )}
          </section>
        ) : (
          <>
            <FileExplorer
          projectData={projectData}
          selectedPath={selectedPath}
          dirtyPaths={dirtyPaths}
          busy={busy}
          mobileActive={mobilePane === 'explorer'}
          onSelectFile={handleSelectFile}
          onCreateEntry={handleCreateEntry}
          onMoveEntry={handleMoveEntry}
          onRequestDeleteEntry={(path, entryKind) =>
            setPendingConfirm({ kind: 'delete_entry', path, entryKind })
          }
          onRefresh={handleRefreshExplorer}
        />

        <SourceEditor
          tabs={tabs}
          activeTabPath={activeTabPath}
          busy={busy}
          loadingFile={loadingFile}
          jumpTarget={jumpTarget}
          mobileActive={mobilePane === 'editor'}
          onSelectTab={(path) => {
            fileReqSeqRef.current += 1;
            fileAbortRef.current?.abort();
            setLoadingFile(false);
            setActiveTabPath(path);
          }}
          onCloseTab={handleCloseTab}
          onChangeDraft={handleChangeDraft}
          onSaveActive={handleSaveActive}
          onSaveAll={handleSaveAll}
          onRevertActive={handleRevertActive}
          onExplainCode={handleExplainFromEditor}
        />

        {rightPaneMode === 'preview' && (
          <PreviewPanel
            preview={preview}
            loading={loadingPreview}
            projectLoaded={Boolean(projectData)}
            htmlEntryPaths={htmlEntryPaths}
            selectedEntryPath={selectedPreviewEntry}
            hasUnsavedPreviewEdits={hasUnsavedPreviewEdits}
            onChangeEntryPath={(nextEntry) => {
              setSelectedPreviewEntry(nextEntry);
              selectedPreviewEntryRef.current = nextEntry;
              if (activeProjectId) {
                void refreshPreviewForProject(activeProjectId, nextEntry);
              }
            }}
            onSaveAllAndRefresh={handleSaveAll}
            mobileActive={mobilePane === 'preview'}
            onSwitchToAiDev={() => {
              setRightPaneMode('ai_dev');
              setMobilePane('ai_dev');
            }}
            onRefreshPreview={async () => {
              if (activeProjectId) {
                await refreshPreviewForProject(activeProjectId);
              }
            }}
          />
        )}
        <DevIntelligencePanel
          projectId={activeProjectId}
          projectName={projectData?.project.name ?? null}
          activeFilePath={activeTabPath}
          explainRequest={explainRequest}
          visible={rightPaneMode === 'ai_dev'}
          mobileActive={mobilePane === 'ai_dev'}
          onSwitchToPreview={() => {
            setRightPaneMode('preview');
            setMobilePane('preview');
          }}
          onWorkspaceMutated={handleWorkspaceMutatedByPlan}
          onOpenFile={handleOpenFileAtLine}
          onInitWorkspaceFromSynthesis={handleSynthesizeJson}
          onErrorBanner={(msg) => setErrorBanner(msg)}
          onStatusMessage={(msg) => setStatusMessage(msg)}
        />
          </>
        )}
      </main>

      <DiagnosticsBar
        projectData={projectData}
        preview={preview}
        dirtyCount={dirtyPaths.size}
        statusMessage={statusMessage}
      />

      <NewProjectModal
        open={newModalOpen}
        busy={busy}
        onClose={() => setNewModalOpen(false)}
        onSubmit={handleCreateProject}
      />

      <RenameProjectModal
        open={renameModalOpen}
        busy={busy}
        initialName={projectData?.project.name ?? ''}
        initialDescription={projectData?.project.description ?? ''}
        onClose={() => setRenameModalOpen(false)}
        onSubmit={handleRenameProject}
      />

      <SynthesizeModal
        open={synthModalOpen}
        busy={busy}
        onClose={() => setSynthModalOpen(false)}
        onSubmitUpload={handleSynthesizeUpload}
        onSubmitSynthesisJson={handleSynthesizeJson}
      />

      <ConfirmDialog
        open={confirmDialogProps.open}
        title={confirmDialogProps.title}
        message={confirmDialogProps.message}
        danger={confirmDialogProps.danger}
        confirmLabel={confirmDialogProps.confirmLabel}
        busy={busy}
        onCancel={() => setPendingConfirm(null)}
        onConfirm={() => {
          void handleExecuteConfirm();
        }}
      />
    </div>
  );
};

export default App;
