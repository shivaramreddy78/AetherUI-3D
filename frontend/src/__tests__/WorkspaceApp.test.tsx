import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { App } from '../App';
import { WorkspaceApiError, workspaceClient } from '../api/workspaceClient';
import type {
  WorkspaceFileContentResponse,
  WorkspacePreviewResponse,
  WorkspaceProjectMetadata,
  WorkspaceProjectResponse,
} from '../types/workspace';

vi.mock('../api/workspaceClient', async () => {
  const actual = await vi.importActual<typeof import('../api/workspaceClient')>(
    '../api/workspaceClient'
  );
  return {
    ...actual,
    workspaceClient: {
      listProjects: vi.fn(),
      createProject: vi.fn(),
      openProject: vi.fn(),
      renameProject: vi.fn(),
      resetProject: vi.fn(),
      deleteProject: vi.fn(),
      synthesizeAndInit: vi.fn(),
      initFromSynthesisJson: vi.fn(),
      readFile: vi.fn(),
      createEntry: vi.fn(),
      saveFile: vi.fn(),
      batchSaveFiles: vi.fn(),
      moveEntry: vi.fn(),
      deleteEntry: vi.fn(),
      buildPreview: vi.fn(),
    },
  };
});

const CSP =
  "default-src 'none'; style-src 'unsafe-inline'; img-src data: blob: 'self'; script-src 'none'; connect-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'";

function makeProjectMeta(overrides?: Partial<WorkspaceProjectMetadata>): WorkspaceProjectMetadata {
  return {
    project_id: 'proj_alpha',
    name: 'Alpha Studio',
    description: 'Spatial HUD workspace',
    status: 'active',
    source_mode: 'starter',
    revision: 1,
    created_at_utc: '2026-12-08T10:00:00Z',
    updated_at_utc: '2026-12-08T10:00:00Z',
    file_count: 2,
    total_bytes: 120,
    has_synthesis_snapshot: false,
    previewable: true,
    ...overrides,
  };
}

function makeProjectResponse(overrides?: Partial<WorkspaceProjectResponse>): WorkspaceProjectResponse {
  const meta = makeProjectMeta(overrides?.project);
  return {
    project: meta,
    tree: [
      {
        path: 'styles',
        name: 'styles',
        kind: 'folder',
        extension: null,
        language: null,
        byte_size: 0,
        editable: false,
        previewable: false,
        read_only_reason: null,
        children: [
          {
            path: 'styles/main.css',
            name: 'main.css',
            kind: 'file',
            extension: '.css',
            language: 'css',
            byte_size: 42,
            editable: true,
            previewable: true,
            read_only_reason: null,
            children: [],
          },
        ],
      },
      {
        path: 'index.html',
        name: 'index.html',
        kind: 'file',
        extension: '.html',
        language: 'html',
        byte_size: 78,
        editable: true,
        previewable: true,
        read_only_reason: null,
        children: [],
      },
      {
        path: 'manifest.json',
        name: 'manifest.json',
        kind: 'file',
        extension: '.json',
        language: 'json',
        byte_size: 20,
        editable: false,
        previewable: false,
        read_only_reason: 'Extension .json is read-only in Phase 4.',
        children: [],
      },
    ],
    files: [
      {
        path: 'index.html',
        name: 'index.html',
        kind: 'file',
        extension: '.html',
        language: 'html',
        byte_size: 78,
        sha256: 'sha_index_1',
        editable: true,
        previewable: true,
        read_only_reason: null,
        updated_at_utc: '2026-12-08T10:00:00Z',
      },
      {
        path: 'styles/main.css',
        name: 'main.css',
        kind: 'file',
        extension: '.css',
        language: 'css',
        byte_size: 42,
        sha256: 'sha_css_1',
        editable: true,
        previewable: true,
        read_only_reason: null,
        updated_at_utc: '2026-12-08T10:00:00Z',
      },
      {
        path: 'manifest.json',
        name: 'manifest.json',
        kind: 'file',
        extension: '.json',
        language: 'json',
        byte_size: 20,
        sha256: 'sha_json_1',
        editable: false,
        previewable: false,
        read_only_reason: 'Extension .json is read-only in Phase 4.',
        updated_at_utc: '2026-12-08T10:00:00Z',
      },
    ],
    stats: {
      file_count: 3,
      folder_count: 1,
      total_bytes: 140,
      max_files: 64,
      max_total_bytes: 2097152,
    },
    synthesis_notes: [],
    file_mapping: {},
    ...overrides,
  };
}

function makeReadyPreview(projectId = 'proj_alpha'): WorkspacePreviewResponse {
  return {
    project_id: projectId,
    project_revision: 1,
    entry_path: 'index.html',
    status: 'ready',
    rendered: true,
    preview_html: `<!doctype html><html><head><meta http-equiv="Content-Security-Policy" content="${CSP}"><style>body{color:#fff}</style></head><body><h1>Hello Aether</h1></body></html>`,
    csp_policy: CSP,
    sandbox_attribute: '',
    scripts_enabled: false,
    same_origin_enabled: false,
    execution_performed: false,
    blocking_errors: [],
    warnings: [],
    assets: [{ path: 'styles/main.css', status: 'inlined', detail: 'Inlined stylesheet' }],
    explanation: 'Static preview generated safely with scripts disabled.',
  };
}

const mockedClient = vi.mocked(workspaceClient);

describe('AetherUI 3D Phase 4 Workspace App', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    const alpha = makeProjectResponse();
    mockedClient.listProjects.mockResolvedValue({ projects: [alpha.project], total_count: 1 });
    mockedClient.openProject.mockResolvedValue(alpha);
    mockedClient.buildPreview.mockResolvedValue(makeReadyPreview());
    mockedClient.readFile.mockImplementation(async (_projectId, filePath) => {
      if (filePath === 'index.html') {
        return {
          project_id: 'proj_alpha',
          metadata: alpha.files[0],
          content: '<h1>Initial Title</h1>',
          execution_performed: false,
        } satisfies WorkspaceFileContentResponse;
      }
      if (filePath === 'styles/main.css') {
        return {
          project_id: 'proj_alpha',
          metadata: alpha.files[1],
          content: 'body { background: #0b0f17; }',
          execution_performed: false,
        } satisfies WorkspaceFileContentResponse;
      }
      return {
        project_id: 'proj_alpha',
        metadata: alpha.files[2],
        content: '{"name":"aether"}',
        execution_performed: false,
      } satisfies WorkspaceFileContentResponse;
    });
  });

  afterEach(() => {
    cleanup();
  });

  it('shows the first-project welcome actions when no workspace exists', async () => {
    const user = userEvent.setup();
    mockedClient.listProjects.mockResolvedValue({ projects: [], total_count: 0, max_projects: 20 });

    render(<App />);

    expect(await screen.findByRole('heading', { name: 'AETHERUI 3D' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Create New Project' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Open Existing Project' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Synthesize from Screenshot' })).toBeEnabled();
    expect(screen.getByText('Project usage: 0 / 20')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Create New Project' }));
    expect(screen.getByRole('dialog')).toHaveTextContent('Create Workspace Project');
  });

  it('shows account identity and provides a functional sign-out action', async () => {
    const user = userEvent.setup();
    const onLogout = vi.fn();
    render(
      <App
        currentUser={{
          id: 'user-id',
          email: 'developer@example.com',
          created_at_utc: '2025-01-01T00:00:00Z',
        }}
        onLogout={onLogout}
      />
    );

    expect(await screen.findByRole('heading', { name: /Turn any screenshot into production code/i })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Account menu for developer@example.com' }));
    expect(screen.getAllByText('developer@example.com')).toHaveLength(2);
    await user.click(screen.getByRole('button', { name: 'Sign out' }));
    expect(onLogout).toHaveBeenCalledOnce();
  });

  it('opens a project from the signed-in dashboard and confirms before discarding edits to return', async () => {
    const user = userEvent.setup();
    render(
      <App
        currentUser={{
          id: 'user-id',
          email: 'developer@example.com',
          created_at_utc: '2025-01-01T00:00:00Z',
        }}
      />
    );

    expect(await screen.findByRole('heading', { name: /Turn any screenshot into production code/i })).toBeInTheDocument();
    expect(screen.getByText('Alpha Studio')).toBeInTheDocument();
    expect(mockedClient.openProject).not.toHaveBeenCalled();

    await user.click(screen.getByRole('button', { name: 'Open' }));
    const editor = await screen.findByLabelText('Source editor for index.html');
    await user.clear(editor);
    await user.type(editor, '<h1>Unsaved change</h1>');
    await user.click(screen.getByRole('button', { name: 'Dashboard' }));

    const confirmation = screen.getByRole('dialog');
    expect(confirmation).toHaveTextContent('discard 1 unsaved file');
    await user.click(within(confirmation).getByRole('button', { name: 'Discard & Continue' }));

    expect(await screen.findByRole('heading', { name: /Turn any screenshot into production code/i })).toBeInTheDocument();
    expect(screen.getByText('Alpha Studio')).toBeInTheDocument();
  });

  it('loads workspace, renders hierarchical tree, opens editor, and enforces empty iframe sandbox=""', async () => {
    render(<App />);

    const editor = await screen.findByLabelText('Source editor for index.html');
    expect(editor).toHaveValue('<h1>Initial Title</h1>');

    const iframe = await screen.findByTitle('Isolated Workspace Preview');
    expect(iframe).toHaveAttribute('sandbox', '');
    expect(iframe.getAttribute('sandbox')).not.toContain('allow-scripts');
    expect(iframe.getAttribute('sandbox')).not.toContain('allow-same-origin');
    expect(iframe.getAttribute('srcdoc') ?? iframe.getAttribute('srcDoc')).toContain(
      "script-src 'none'"
    );
    expect(screen.getByTestId('preview-status-badge')).toHaveTextContent('ready');
  });

  it('supports creating, renaming, resetting with confirmation, and deleting projects', async () => {
    const user = userEvent.setup();
    const beta = makeProjectResponse({
      project: makeProjectMeta({
        project_id: 'proj_beta',
        name: 'Beta Workspace',
        status: 'empty',
        source_mode: 'blank',
        file_count: 0,
      }),
      tree: [],
      files: [],
      stats: { file_count: 0, folder_count: 0, total_bytes: 0, max_files: 64, max_total_bytes: 2097152 },
    });

    mockedClient.createProject.mockResolvedValue(beta);
    mockedClient.renameProject.mockResolvedValue({
      ...beta,
      project: makeProjectMeta({ project_id: 'proj_beta', name: 'Beta Renamed' }),
    });
    mockedClient.resetProject.mockResolvedValue(beta);
    mockedClient.deleteProject.mockResolvedValue({ deleted_project_id: 'proj_beta', status: 'deleted' });

    render(<App />);
    await screen.findByLabelText('Source editor for index.html');

    // Create project
    await user.click(screen.getByRole('button', { name: /New Project/i }));
    const nameInput = screen.getByLabelText('Project Name');
    await user.type(nameInput, 'Beta Workspace');
    await user.selectOptions(screen.getByLabelText('Starter Template'), 'blank');
    await user.click(screen.getByRole('button', { name: 'Create Project' }));

    expect(mockedClient.createProject).toHaveBeenCalledWith({
      name: 'Beta Workspace',
      description: '',
      starter_template: 'blank',
    });

    // Rename project
    await user.click(screen.getByRole('button', { name: 'Rename Project' }));
    const renameInput = screen.getByLabelText('New Name');
    await user.clear(renameInput);
    await user.type(renameInput, 'Beta Renamed');
    await user.click(screen.getByRole('button', { name: 'Save Changes' }));
    expect(mockedClient.renameProject).toHaveBeenCalledWith('proj_beta', {
      name: 'Beta Renamed',
      description: 'Spatial HUD workspace',
    });

    // Reset project with confirm dialog
    await user.click(screen.getByRole('button', { name: 'Reset Project' }));
    const resetDialog = screen.getByRole('dialog');
    expect(resetDialog).toHaveTextContent('Reset Workspace Files');
    await user.click(within(resetDialog).getByRole('button', { name: 'Reset Workspace' }));
    expect(mockedClient.resetProject).toHaveBeenCalledWith('proj_beta');

    // Delete project with confirm dialog
    await user.click(screen.getByRole('button', { name: 'Delete Project' }));
    const deleteDialog = screen.getByRole('dialog');
    expect(deleteDialog).toHaveTextContent('Delete Workspace Project');
    await user.click(within(deleteDialog).getByRole('button', { name: 'Delete Project' }));
    await waitFor(() => expect(mockedClient.deleteProject).toHaveBeenCalledWith('proj_beta'));
  });

  it('tracks dirty edits, supports Save, Save All, Revert, and guards unsaved changes on tab close/project switch', async () => {
    const user = userEvent.setup();
    const projectTwo = makeProjectMeta({ project_id: 'proj_two', name: 'Project Two' });
    mockedClient.listProjects.mockResolvedValue({
      projects: [makeProjectMeta(), projectTwo],
      total_count: 2,
    });
    mockedClient.saveFile.mockResolvedValue({
      project_id: 'proj_alpha',
      metadata: { ...makeProjectResponse().files[0], sha256: 'sha_index_2', byte_size: 25 },
      content: '<h1>Updated Title</h1>',
      execution_performed: false,
    });
    mockedClient.batchSaveFiles.mockResolvedValue({
      project: makeProjectMeta({ revision: 3 }),
      saved_files: [
        { ...makeProjectResponse().files[0], sha256: 'sha_index_3', byte_size: 26 },
        { ...makeProjectResponse().files[1], sha256: 'sha_css_2', byte_size: 22 },
      ],
    });

    render(<App />);
    const htmlEditor = await screen.findByLabelText('Source editor for index.html');

    // Edit and revert
    await user.clear(htmlEditor);
    await user.type(htmlEditor, '<h1>Temp Draft</h1>');
    expect(screen.getByText('1 unsaved')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Revert' }));
    expect(htmlEditor).toHaveValue('<h1>Initial Title</h1>');

    // Edit again and save via Save button
    await user.clear(htmlEditor);
    await user.type(htmlEditor, '<h1>Updated Title</h1>');
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() =>
      expect(mockedClient.saveFile).toHaveBeenCalledWith('proj_alpha', {
        path: 'index.html',
        content: '<h1>Updated Title</h1>',
        expected_sha256: 'sha_index_1',
      })
    );

    // Open second file, make both dirty, test Save All
    await user.click(screen.getByTitle('styles/main.css'));
    const cssEditor = await screen.findByLabelText('Source editor for styles/main.css');
    fireEvent.change(cssEditor, { target: { value: 'body { color: cyan; }' } });

    await user.click(within(screen.getByLabelText('Workspace File Explorer')).getByTitle('index.html'));
    const reloadedHtml = await screen.findByLabelText('Source editor for index.html');
    await user.clear(reloadedHtml);
    await user.type(reloadedHtml, '<h1>Batch Title</h1>');

    expect(screen.getByText('2 unsaved')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Save All' }));
    await waitFor(() => expect(mockedClient.batchSaveFiles).toHaveBeenCalledTimes(1));

    // Unsaved prompt on project switch & closing dirty tab
    await user.clear(reloadedHtml);
    await user.type(reloadedHtml, '<h1>Unsaved</h1>');
    await user.selectOptions(screen.getByLabelText('Active workspace project'), 'proj_two');
    expect(screen.getByRole('dialog')).toHaveTextContent('Discard Unsaved Changes');
    await user.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(screen.getByLabelText('Source editor for index.html')).toHaveValue('<h1>Unsaved</h1>');

    // Confirm close dirty tab
    await user.click(screen.getByRole('button', { name: 'Close index.html' }));
    expect(screen.getByRole('dialog')).toHaveTextContent('Unsaved Changes');
    await user.click(screen.getByRole('button', { name: 'Discard Changes' }));
    expect(screen.queryByLabelText('Source editor for index.html')).not.toBeInTheDocument();
  });

  it('handles folder collapse, file creation, rename/move, delete confirmation, and read-only enforcement', async () => {
    const user = userEvent.setup();
    const afterCreate = makeProjectResponse();
    mockedClient.createEntry.mockResolvedValue(afterCreate);
    mockedClient.moveEntry.mockResolvedValue(afterCreate);
    mockedClient.deleteEntry.mockResolvedValue(afterCreate);

    render(<App />);
    await screen.findByLabelText('Source editor for index.html');

    // Collapse folder hides nested styles/main.css
    expect(screen.getByTitle('styles/main.css')).toBeInTheDocument();
    await user.click(screen.getByTitle('styles'));
    expect(screen.queryByTitle('styles/main.css')).not.toBeInTheDocument();

    // Open read-only manifest.json and verify lock notice + readOnly textarea
    await user.click(screen.getByTitle('manifest.json'));
    const jsonEditor = await screen.findByLabelText('Source editor for manifest.json');
    expect(jsonEditor).toHaveAttribute('readonly');
    expect(screen.getByText(/Read-only: Extension .json is read-only/i)).toBeInTheDocument();

    // Create file
    await user.click(screen.getByRole('button', { name: 'New File' }));
    await user.type(screen.getByLabelText('New file path'), 'notes.txt');
    await user.click(screen.getByRole('button', { name: 'Add' }));
    expect(mockedClient.createEntry).toHaveBeenCalledWith('proj_alpha', {
      path: 'notes.txt',
      kind: 'file',
      content: '',
    });

    // Rename file
    await user.click(screen.getByRole('button', { name: 'Rename index.html' }));
    const moveInput = screen.getByLabelText('New path for index.html');
    await user.clear(moveInput);
    await user.type(moveInput, 'home.html');
    await user.click(screen.getByRole('button', { name: 'Move' }));
    expect(mockedClient.moveEntry).toHaveBeenCalledWith('proj_alpha', {
      source_path: 'index.html',
      dest_path: 'home.html',
    });

    // Delete file with confirmation
    await user.click(screen.getByRole('button', { name: 'Delete manifest.json' }));
    expect(screen.getByRole('dialog')).toHaveTextContent('Delete "manifest.json"');
    await user.click(screen.getByRole('button', { name: 'Delete' }));
    expect(mockedClient.deleteEntry).toHaveBeenCalledWith('proj_alpha', 'manifest.json');
  });

  it('refuses iframe rendering and displays security diagnostics when preview is blocked or unsupported', async () => {
    mockedClient.buildPreview.mockResolvedValue({
      project_id: 'proj_alpha',
      project_revision: 1,
      entry_path: 'index.html',
      status: 'blocked',
      rendered: false,
      preview_html: null,
      csp_policy: CSP,
      sandbox_attribute: '',
      scripts_enabled: false,
      same_origin_enabled: false,
      execution_performed: false,
      blocking_errors: [
        {
          rule_id: 'XSS_SCRIPT_TAG',
          category: 'xss',
          severity: 'error',
          path: 'index.html',
          line_hint: 1,
          message: '<script> tags are blocked in static preview.',
        },
      ],
      warnings: [],
      assets: [{ path: 'https://evil.test/x.js', status: 'blocked', detail: 'External asset blocked' }],
      explanation: 'Preview blocked due to active script or dangerous markup.',
    });

    render(<App />);

    await screen.findByText('Preview blocked due to active script or dangerous markup.');
    expect(screen.queryByTitle('Isolated Workspace Preview')).not.toBeInTheDocument();
    expect(screen.getByText(/\[XSS_SCRIPT_TAG\]/)).toBeInTheDocument();
    expect(screen.getByText(/https:\/\/evil\.test\/x\.js: blocked/i)).toBeInTheDocument();
  });

  it('shows non-executable notice for unsupported React/TSX workspaces without rendering iframe', async () => {
    mockedClient.buildPreview.mockResolvedValue({
      project_id: 'proj_alpha',
      project_revision: 1,
      entry_path: null,
      status: 'unsupported',
      rendered: false,
      preview_html: null,
      csp_policy: CSP,
      sandbox_attribute: '',
      scripts_enabled: false,
      same_origin_enabled: false,
      execution_performed: false,
      blocking_errors: [],
      warnings: [],
      assets: [],
      explanation: 'TSX/React components cannot be statically executed in Phase 4.',
    });

    render(<App />);

    await screen.findByText('TSX/React components cannot be statically executed in Phase 4.');
    expect(screen.getByTestId('preview-status-badge')).toHaveTextContent('unsupported');
    expect(screen.queryByTitle('Isolated Workspace Preview')).not.toBeInTheDocument();
  });

  it('supports screenshot synthesis handoff modal, error alerts, and responsive mobile tab switching', async () => {
    const user = userEvent.setup();
    const synthProject = makeProjectResponse({
      project: makeProjectMeta({
        project_id: 'proj_synth',
        name: 'Synthesized Dashboard',
        source_mode: 'synthesis_mock',
      }),
    });
    mockedClient.synthesizeAndInit.mockResolvedValue(synthProject);

    render(<App />);
    await screen.findByLabelText('Source editor for index.html');

    // Open Synthesize UI modal and submit uploaded screenshot
    await user.click(screen.getByRole('button', { name: /Synthesize UI/i }));
    const file = new File([new Uint8Array([137, 80, 78, 71])], 'screen.png', { type: 'image/png' });
    const fileInput = screen.getByLabelText(/UI Screenshot/i);
    await user.upload(fileInput, file);
    await user.click(screen.getByRole('button', { name: 'Create Workspace' }));

    await waitFor(() => expect(mockedClient.synthesizeAndInit).toHaveBeenCalledTimes(1));
    const submittedForm = mockedClient.synthesizeAndInit.mock.calls[0][0];
    expect(submittedForm.get('framework')).toBe('html');
    expect(submittedForm.get('styling_system')).toBe('tailwind');

    // Mobile panel tab navigation
    const previewTabBtn = screen.getByRole('button', { name: 'Preview' });
    await user.click(previewTabBtn);
    expect(screen.getByLabelText('Isolated Preview Panel')).toHaveClass('is-mobile-active');

    // API error alert and dismiss
    mockedClient.buildPreview.mockRejectedValueOnce(
      new WorkspaceApiError(422, 'WORKSPACE_PREVIEW_UNSAFE', 'Blocked preview error')
    );
    await user.click(screen.getByRole('button', { name: 'Refresh Preview' }));
    const alertBanner = await screen.findByRole('alert');
    expect(alertBanner).toHaveTextContent('[WORKSPACE_PREVIEW_UNSAFE] Blocked preview error');
    await user.click(screen.getByRole('button', { name: 'Dismiss error' }));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();

    // Ctrl+S keyboard shortcut saves dirty editor
    const editor = await screen.findByLabelText('Source editor for index.html');
    await user.clear(editor);
    await user.type(editor, '<h1>Shortcut Save</h1>');
    fireEvent.keyDown(editor, { key: 's', ctrlKey: true });
    await waitFor(() => expect(mockedClient.saveFile).toHaveBeenCalled());
  });

  it('prevents stale file and preview async responses from overwriting newer selections', async () => {
    const user = userEvent.setup();
    const alpha = makeProjectResponse();
    const beta = makeProjectResponse({
      project: makeProjectMeta({ project_id: 'proj_beta', name: 'Beta Studio' }),
    });

    mockedClient.listProjects.mockResolvedValue({
      projects: [alpha.project, beta.project],
      total_count: 2,
    });

    let resolveSlowCss!: (val: WorkspaceFileContentResponse) => void;
    let resolveFastJson!: (val: WorkspaceFileContentResponse) => void;
    let resolveAlphaPreview!: (val: WorkspacePreviewResponse) => void;

    mockedClient.openProject.mockImplementation(async (projectId) =>
      projectId === 'proj_beta' ? beta : alpha
    );
    mockedClient.readFile.mockImplementation((_projectId, filePath) => {
      if (filePath === 'index.html') {
        return Promise.resolve({
          project_id: _projectId,
          metadata: alpha.files[0],
          content: '<h1>Alpha Home</h1>',
          execution_performed: false,
        });
      }
      if (filePath === 'styles/main.css') {
        return new Promise((resolve) => {
          resolveSlowCss = resolve;
        });
      }
      return new Promise((resolve) => {
        resolveFastJson = resolve;
      });
    });

    let previewCalls = 0;
    mockedClient.buildPreview.mockImplementation((projectId) => {
      previewCalls += 1;
      if (projectId === 'proj_alpha' && previewCalls === 2) {
        return new Promise((resolve) => {
          resolveAlphaPreview = resolve;
        });
      }
      if (projectId === 'proj_beta') {
        return Promise.resolve({
          ...makeReadyPreview('proj_beta'),
          preview_html: `<!doctype html><html><head><meta http-equiv="Content-Security-Policy" content="${CSP}"></head><body><h1>Beta Preview Winner</h1></body></html>`,
        });
      }
      return Promise.resolve(makeReadyPreview('proj_alpha'));
    });

    render(<App />);
    await screen.findByLabelText('Source editor for index.html');

    // Click styles/main.css (slow), then quickly click manifest.json (fast).
    await user.click(screen.getByTitle('styles/main.css'));
    await user.click(screen.getByTitle('manifest.json'));

    resolveFastJson({
      project_id: 'proj_alpha',
      metadata: alpha.files[2],
      content: '{"newer":"manifest"}',
      execution_performed: false,
    });
    const manifestEditor = await screen.findByLabelText('Source editor for manifest.json');
    expect(manifestEditor).toHaveValue('{"newer":"manifest"}');

    // Resolving the older styles/main.css request late must NOT hijack active selection.
    resolveSlowCss({
      project_id: 'proj_alpha',
      metadata: alpha.files[1],
      content: 'body { color: stale; }',
      execution_performed: false,
    });
    await waitFor(() => {
      expect(screen.getByLabelText('Source editor for manifest.json')).toHaveValue(
        '{"newer":"manifest"}'
      );
    });
    expect(screen.queryByLabelText('Source editor for styles/main.css')).not.toBeInTheDocument();

    // Trigger manual preview refresh on proj_alpha (slow), then immediately switch to proj_beta.
    await user.click(screen.getByRole('button', { name: 'Refresh Preview' }));
    await user.selectOptions(screen.getByLabelText('Active workspace project'), 'proj_beta');

    await waitFor(() => {
      const iframe = screen.getByTitle('Isolated Workspace Preview');
      expect(iframe.getAttribute('srcdoc') ?? iframe.getAttribute('srcDoc')).toContain(
        'Beta Preview Winner'
      );
    });

    // Late resolution of proj_alpha's preview must NOT replace proj_beta's preview.
    resolveAlphaPreview({
      ...makeReadyPreview('proj_alpha'),
      preview_html: `<!doctype html><html><head><meta http-equiv="Content-Security-Policy" content="${CSP}"></head><body><h1>Alpha Stale Clobber</h1></body></html>`,
    });
    await waitFor(() => {
      const iframe = screen.getByTitle('Isolated Workspace Preview');
      const doc = iframe.getAttribute('srcdoc') ?? iframe.getAttribute('srcDoc') ?? '';
      expect(doc).toContain('Beta Preview Winner');
      expect(doc).not.toContain('Alpha Stale Clobber');
    });
  });

  it('uses accurate synthesis schema placeholder and restores focus when modals/dialogs close', async () => {
    const user = userEvent.setup();
    render(<App />);
    await screen.findByLabelText('Source editor for index.html');

    // Verify synthesis JSON placeholder names (`files` and `validation`) & Escape focus restore.
    const synthTrigger = screen.getByRole('button', { name: /Synthesize UI/i });
    synthTrigger.focus();
    await user.click(synthTrigger);
    await user.click(screen.getByRole('button', { name: 'Synthesis JSON' }));
    const jsonTextarea = screen.getByPlaceholderText('{"files": [...], "validation": {"passed": true}}');
    expect(jsonTextarea).toBeInTheDocument();
    await user.keyboard('{Escape}');
    await waitFor(() => expect(synthTrigger).toHaveFocus());

    // Verify ConfirmDialog restores focus cleanly to invoking Reset button on Escape.
    const resetTrigger = screen.getByRole('button', { name: 'Reset Project' });
    resetTrigger.focus();
    await user.click(resetTrigger);
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    await user.keyboard('{Escape}');
    await waitFor(() => expect(resetTrigger).toHaveFocus());
  });

  it('syncs SourceEditor gutter scrollTop, bounds large-file gutter DOM nodes, and resets FileExplorer on switch', async () => {
    const user = userEvent.setup();
    const longContent = Array.from({ length: 3500 }, (_, i) => `line ${i + 1}`).join('\n');
    const alpha = makeProjectResponse({
      project: makeProjectMeta({ project_id: 'proj_alpha', name: 'Alpha Studio' }),
    });
    const beta = makeProjectResponse({
      project: makeProjectMeta({ project_id: 'proj_beta', name: 'Beta Studio' }),
    });

    mockedClient.listProjects.mockResolvedValue({
      projects: [alpha.project, beta.project],
      total_count: 2,
    });
    mockedClient.openProject.mockImplementation(async (projectId) =>
      projectId === 'proj_beta' ? beta : alpha
    );
    mockedClient.readFile.mockImplementation(async (projectId, filePath) => ({
      project_id: projectId,
      metadata: { ...alpha.files[0], path: filePath, name: filePath.split('/').pop() ?? filePath, sha256: `sha_${projectId}` },
      content: projectId === 'proj_alpha' ? longContent : '<h1>Beta Fresh</h1>',
      execution_performed: false,
    }));

    const { container } = render(<App />);
    const textarea = (await screen.findByLabelText('Source editor for index.html')) as HTMLTextAreaElement;
    const gutter = container.querySelector('.ws-editor-gutter') as HTMLElement;
    expect(gutter).not.toBeNull();
    // Large 3500-line file must NOT create thousands of individual line <div> nodes!
    expect(gutter.childElementCount).toBe(0);
    expect(gutter.textContent).toContain('3500');

    // Sync gutter scrollTop cleanly when scrolling textarea
    textarea.scrollTop = 240;
    fireEvent.scroll(textarea);
    expect(gutter.scrollTop).toBe(240);

    // Collapse 'styles' folder and open New File inline form in Alpha
    expect(screen.getByTitle('styles/main.css')).toBeInTheDocument();
    await user.click(screen.getByTitle('styles'));
    expect(screen.queryByTitle('styles/main.css')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'New File' }));
    expect(screen.getByLabelText('New file path')).toBeInTheDocument();

    // Switch to Beta: FileExplorer must reset collapsedFolders and close pending inline forms
    await user.selectOptions(screen.getByLabelText('Active workspace project'), 'proj_beta');
    await screen.findByLabelText('Source editor for index.html');
    await waitFor(() => {
      expect(screen.queryByLabelText('New file path')).not.toBeInTheDocument();
      expect(screen.getByTitle('styles/main.css')).toBeInTheDocument();
    });
  });

  it('aborts superseded workspace requests cleanly, protects dirty edits on beforeunload, and avoids global list rescan on save', async () => {
    const user = userEvent.setup();
    const alpha = makeProjectResponse();
    const signals: AbortSignal[] = [];

    mockedClient.readFile.mockImplementation((_projectId, filePath, opts) => {
      if (opts?.signal) signals.push(opts.signal);
      if (filePath === 'index.html') {
        return Promise.resolve({
          project_id: 'proj_alpha',
          metadata: alpha.files[0],
          content: '<h1>Alpha Home</h1>',
          execution_performed: false,
        });
      }
      return new Promise((_resolve, reject) => {
        opts?.signal?.addEventListener('abort', () => {
          reject(new DOMException('The operation was aborted', 'AbortError'));
        });
      });
    });
    mockedClient.saveFile.mockResolvedValue({
      project_id: 'proj_alpha',
      metadata: { ...alpha.files[0], sha256: 'sha_index_saved', byte_size: 24 },
      content: '<h1>Saved Locally</h1>',
      execution_performed: false,
    });

    render(<App />);
    await screen.findByLabelText('Source editor for index.html');

    // Click styles/main.css (hangs until aborted), then switch back to already-open index.html
    await user.click(screen.getByTitle('styles/main.css'));
    expect(signals.length).toBeGreaterThanOrEqual(2);
    const pendingCssSignal = signals[signals.length - 1];
    expect(pendingCssSignal.aborted).toBe(false);

    await user.click(within(screen.getByLabelText('Workspace File Explorer')).getByTitle('index.html'));
    expect(pendingCssSignal.aborted).toBe(true);
    // Aborting superseded readFile must NOT trigger an error alert banner
    await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());

    // Edit file -> dirty beforeunload navigation guard activates
    const activeHtmlEditor = await screen.findByLabelText('Source editor for index.html');
    fireEvent.change(activeHtmlEditor, { target: { value: '<h1>Saved Locally</h1>' } });
    await screen.findByText('1 unsaved');
    const dirtyUnload = new Event('beforeunload', { cancelable: true });
    window.dispatchEvent(dirtyUnload);
    expect(dirtyUnload.defaultPrevented).toBe(true);

    // Save calls saveFile without triggering an extra global listProjects rescan beyond initial load
    const listCallsBeforeSave = mockedClient.listProjects.mock.calls.length;
    await user.click(screen.getByRole('button', { name: 'Save' }));
    await waitFor(() => expect(mockedClient.saveFile).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(screen.queryByText('1 unsaved')).not.toBeInTheDocument());
    expect(mockedClient.listProjects.mock.calls.length).toBe(listCallsBeforeSave);

    // Once saved (clean), beforeunload no longer blocks navigation
    const cleanUnload = new Event('beforeunload', { cancelable: true });
    window.dispatchEvent(cleanUnload);
    expect(cleanUnload.defaultPrevented).toBe(false);
  });
});
