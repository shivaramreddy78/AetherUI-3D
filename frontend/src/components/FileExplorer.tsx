import React, { useEffect, useMemo, useState } from 'react';
import {
  ChevronDown,
  ChevronRight,
  Edit3,
  FileCode2,
  FilePlus,
  Folder,
  FolderOpen,
  FolderPlus,
  Lock,
  RefreshCw,
  Trash2,
} from 'lucide-react';
import type { WorkspaceProjectResponse, WorkspaceTreeNode } from '../types/workspace';

export interface FileExplorerProps {
  projectData: WorkspaceProjectResponse | null;
  selectedPath: string | null;
  dirtyPaths: Set<string>;
  busy: boolean;
  onSelectFile: (path: string) => void;
  onCreateEntry: (path: string, kind: 'file' | 'folder', content?: string) => Promise<void>;
  onMoveEntry: (sourcePath: string, destPath: string) => Promise<void>;
  onRequestDeleteEntry: (path: string, kind: 'file' | 'folder') => void;
  onRefresh: () => Promise<void>;
  mobileActive?: boolean;
}

function collectFolderPaths(nodes: WorkspaceTreeNode[]): string[] {
  const result: string[] = [];
  for (const node of nodes) {
    if (node.kind === 'folder') {
      result.push(node.path);
      result.push(...collectFolderPaths(node.children));
    }
  }
  return result;
}

export const FileExplorer: React.FC<FileExplorerProps> = ({
  projectData,
  selectedPath,
  dirtyPaths,
  busy,
  onSelectFile,
  onCreateEntry,
  onMoveEntry,
  onRequestDeleteEntry,
  onRefresh,
  mobileActive = false,
}) => {
  const [collapsedFolders, setCollapsedFolders] = useState<Set<string>>(new Set());
  const [createMode, setCreateMode] = useState<'file' | 'folder' | null>(null);
  const [createPathInput, setCreatePathInput] = useState('');
  const [renamingPath, setRenamingPath] = useState<string | null>(null);
  const [renameDestInput, setRenameDestInput] = useState('');
  const [localError, setLocalError] = useState<string | null>(null);

  const currentProjectId = projectData?.project.project_id ?? null;

  useEffect(() => {
    setCollapsedFolders(new Set());
    setCreateMode(null);
    setCreatePathInput('');
    setRenamingPath(null);
    setRenameDestInput('');
    setLocalError(null);
  }, [currentProjectId]);

  const tree = projectData?.tree ?? [];
  const allFolderPaths = useMemo(() => collectFolderPaths(tree), [tree]);

  const toggleFolder = (folderPath: string) => {
    setCollapsedFolders((prev) => {
      const next = new Set(prev);
      if (next.has(folderPath)) {
        next.delete(folderPath);
      } else {
        next.add(folderPath);
      }
      return next;
    });
  };

  const openCreateForm = (kind: 'file' | 'folder') => {
    setLocalError(null);
    setRenamingPath(null);
    setCreateMode(kind);
    if (selectedPath && selectedPath.includes('/')) {
      const parentDir = selectedPath.slice(0, selectedPath.lastIndexOf('/') + 1);
      setCreatePathInput(parentDir);
    } else if (selectedPath && allFolderPaths.includes(selectedPath)) {
      setCreatePathInput(`${selectedPath}/`);
    } else {
      setCreatePathInput('');
    }
  };

  const handleCreateSubmit = async (event: React.FormEvent) => {
    event.preventDefault();
    const cleaned = createPathInput.trim().replace(/^\/+|\/+$/g, '');
    if (!cleaned) {
      setLocalError('Enter a valid workspace-relative path.');
      return;
    }
    setLocalError(null);
    await onCreateEntry(cleaned, createMode ?? 'file', createMode === 'file' ? '' : undefined);
    setCreateMode(null);
    setCreatePathInput('');
  };

  const handleRenameSubmit = async (event: React.FormEvent, sourcePath: string) => {
    event.preventDefault();
    const cleanedDest = renameDestInput.trim().replace(/^\/+|\/+$/g, '');
    if (!cleanedDest || cleanedDest === sourcePath) {
      setRenamingPath(null);
      return;
    }
    await onMoveEntry(sourcePath, cleanedDest);
    setRenamingPath(null);
    setRenameDestInput('');
  };

  const renderNodes = (nodes: WorkspaceTreeNode[], depth: number): React.ReactNode => {
    return nodes.map((node) => {
      const isFolder = node.kind === 'folder';
      const isCollapsed = isFolder && collapsedFolders.has(node.path);
      const isSelected = selectedPath === node.path;
      const isDirty = !isFolder && dirtyPaths.has(node.path);

      return (
        <li key={node.path} role="treeitem" aria-expanded={isFolder ? !isCollapsed : undefined} aria-selected={isSelected}>
          <div
            className="ws-tree-row"
            aria-selected={isSelected}
            style={{ paddingLeft: `${10 + depth * 14}px` }}
          >
            <button
              type="button"
              className="ws-tree-label"
              onClick={() => {
                if (isFolder) {
                  toggleFolder(node.path);
                } else {
                  onSelectFile(node.path);
                }
              }}
              title={node.path}
            >
              {isFolder ? (
                <>
                  {isCollapsed ? (
                    <ChevronRight size={14} aria-hidden="true" />
                  ) : (
                    <ChevronDown size={14} aria-hidden="true" />
                  )}
                  {isCollapsed ? (
                    <Folder size={14} color="var(--accent)" aria-hidden="true" />
                  ) : (
                    <FolderOpen size={14} color="var(--accent)" aria-hidden="true" />
                  )}
                </>
              ) : (
                <FileCode2 size={14} color="var(--text-secondary)" aria-hidden="true" />
              )}
              <span style={{ overflow: 'hidden', textOverflow: 'ellipsis' }}>
                {node.name}
                {isDirty ? ' *' : ''}
              </span>
            </button>

            <div style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
              {!isFolder && !node.editable && (
                <span title={node.read_only_reason ?? 'Read-only'}>
                  <Lock size={12} color="var(--warning)" aria-label="Read-only file" />
                </span>
              )}
              {!isFolder && (
                <span className="ws-tree-meta">{node.byte_size}B</span>
              )}
              <button
                type="button"
                className="ws-btn ws-btn-ghost"
                aria-label={`Rename ${node.path}`}
                title={`Rename / Move ${node.path}`}
                disabled={busy}
                onClick={(event) => {
                  event.stopPropagation();
                  setCreateMode(null);
                  setRenamingPath(node.path);
                  setRenameDestInput(node.path);
                }}
              >
                <Edit3 size={12} aria-hidden="true" />
              </button>
              <button
                type="button"
                className="ws-btn ws-btn-ghost"
                aria-label={`Delete ${node.path}`}
                title={`Delete ${node.path}`}
                disabled={busy}
                onClick={(event) => {
                  event.stopPropagation();
                  onRequestDeleteEntry(node.path, node.kind);
                }}
              >
                <Trash2 size={12} color="var(--danger)" aria-hidden="true" />
              </button>
            </div>
          </div>

          {renamingPath === node.path && (
            <form
              className="ws-inline-form"
              onSubmit={(event) => {
                void handleRenameSubmit(event, node.path);
              }}
            >
              <input
                type="text"
                className="ws-input"
                style={{ flex: 1, minWidth: 0 }}
                aria-label={`New path for ${node.path}`}
                value={renameDestInput}
                onChange={(event) => setRenameDestInput(event.target.value)}
                autoFocus
              />
              <button type="submit" className="ws-btn ws-btn-primary" disabled={busy}>
                Move
              </button>
              <button
                type="button"
                className="ws-btn"
                onClick={() => setRenamingPath(null)}
              >
                Cancel
              </button>
            </form>
          )}

          {isFolder && !isCollapsed && node.children.length > 0 && (
            <ul className="ws-tree-list" role="group" style={{ padding: 0 }}>
              {renderNodes(node.children, depth + 1)}
            </ul>
          )}
        </li>
      );
    });
  };

  return (
    <section
      className={mobileActive ? 'ws-pane is-mobile-active' : 'ws-pane'}
      aria-label="Workspace File Explorer"
    >
      <div className="ws-pane-header">
        <span>Explorer</span>
        <div style={{ display: 'inline-flex', alignItems: 'center', gap: '4px' }}>
          <button
            type="button"
            className="ws-btn ws-btn-ghost"
            aria-label="New File"
            title="New File"
            disabled={!projectData || busy}
            onClick={() => openCreateForm('file')}
          >
            <FilePlus size={14} aria-hidden="true" />
          </button>
          <button
            type="button"
            className="ws-btn ws-btn-ghost"
            aria-label="New Folder"
            title="New Folder"
            disabled={!projectData || busy}
            onClick={() => openCreateForm('folder')}
          >
            <FolderPlus size={14} aria-hidden="true" />
          </button>
          <button
            type="button"
            className="ws-btn ws-btn-ghost"
            aria-label="Refresh Explorer"
            title="Refresh Explorer"
            disabled={!projectData || busy}
            onClick={() => {
              void onRefresh();
            }}
          >
            <RefreshCw size={14} aria-hidden="true" />
          </button>
        </div>
      </div>

      {createMode && (
        <form
          className="ws-inline-form"
          onSubmit={(event) => {
            void handleCreateSubmit(event);
          }}
          style={{ flexDirection: 'column' }}
        >
          <div style={{ display: 'flex', gap: '6px' }}>
            <input
              type="text"
              className="ws-input"
              style={{ flex: 1, minWidth: 0 }}
              placeholder={createMode === 'file' ? 'e.g. src/card.html' : 'e.g. components'}
              aria-label={createMode === 'file' ? 'New file path' : 'New folder path'}
              value={createPathInput}
              onChange={(event) => setCreatePathInput(event.target.value)}
              autoFocus
            />
            <button type="submit" className="ws-btn ws-btn-primary" disabled={busy}>
              Add
            </button>
            <button
              type="button"
              className="ws-btn"
              onClick={() => {
                setCreateMode(null);
                setLocalError(null);
              }}
            >
              Cancel
            </button>
          </div>
          {localError && (
            <span style={{ color: 'var(--danger)', fontSize: '11px' }}>{localError}</span>
          )}
        </form>
      )}

      <div className="ws-pane-body">
        {!projectData ? (
          <div className="ws-empty-state">
            <span>No workspace selected</span>
            <span style={{ fontSize: '12px', color: 'var(--text-muted)' }}>
              Create or synthesize a project to browse files.
            </span>
          </div>
        ) : tree.length === 0 ? (
          <div className="ws-empty-state">
            <span>Empty workspace</span>
            <span style={{ fontSize: '12px', color: 'var(--text-muted)' }}>
              Use New File or New Folder above to add project files.
            </span>
          </div>
        ) : (
          <ul className="ws-tree-list" role="tree" aria-label="Project files">
            {renderNodes(tree, 0)}
          </ul>
        )}
      </div>
    </section>
  );
};
