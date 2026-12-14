import React, { useMemo, useState } from 'react';
import {
  BookOpen,
  CheckCircle2,
  Code2,
  FolderKanban,
  HelpCircle,
  Layers,
  LayoutDashboard,
  Plus,
  Settings as SettingsIcon,
  Sparkles,
  X,
} from 'lucide-react';
import type { WorkspaceProjectMetadata } from '../types/workspace';

export type DashboardSection =
  | 'overview'
  | 'projects'
  | 'create'
  | 'explain'
  | 'settings';

interface SaaSDashboardProps {
  userEmail: string;
  projects: WorkspaceProjectMetadata[];
  busy: boolean;
  onCreateBlankProject: () => void;
  onCreateFromScreenshot: () => void;
  onOpenProject: (projectId: string) => void;
  onOpenSpatialLab: () => void;
}

const ONBOARDING_KEY = 'aetherui_onboarding_seen_v1';

const ONBOARDING_STEPS = [
  {
    title: '1. What AetherUI 3D does',
    description:
      'AetherUI 3D turns UI screenshots and design references into clean, editable HTML, CSS, and React code.',
  },
  {
    title: '2. Upload a screenshot',
    description:
      'Start from any PNG, JPEG, or WEBP screenshot in Create with AI, or open a blank project to code from scratch.',
  },
  {
    title: '3. AI analyzes your design',
    description:
      'Gemini examines layout structure, typography, colors, spacing, repeated cards, and responsive behavior.',
  },
  {
    title: '4. Generate editable code',
    description:
      'AetherUI 3D builds a modular project bundle validated against strict security and accessibility rules.',
  },
  {
    title: '5. Preview & refine',
    description:
      'Inspect the live sandboxed preview across desktop, tablet, and mobile viewports, then ask AI to refine any section.',
  },
  {
    title: '6. Export your project',
    description:
      'Download your complete project files anytime from the workspace or Export History.',
  },
];

function formatShortDate(value: string): string {
  const parsed = Date.parse(value);
  if (Number.isNaN(parsed)) return 'Recently';
  return new Date(parsed).toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  });
}

export const SaaSDashboard: React.FC<SaaSDashboardProps> = ({
  userEmail,
  projects,
  busy,
  onCreateBlankProject,
  onCreateFromScreenshot,
  onOpenProject,
  onOpenSpatialLab,
}) => {
  const [section, setSection] = useState<DashboardSection>('overview');
  const [projectQuery, setProjectQuery] = useState('');
  const [showOnboarding, setShowOnboarding] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem(ONBOARDING_KEY) !== '1';
    } catch {
      return false;
    }
  });
  const [onboardingStep, setOnboardingStep] = useState(0);

  const dismissOnboarding = () => {
    setShowOnboarding(false);
    try {
      window.localStorage.setItem(ONBOARDING_KEY, '1');
    } catch {
      // ignore storage errors
    }
  };

  const reopenOnboarding = () => {
    setOnboardingStep(0);
    setShowOnboarding(true);
  };

  const recentProjects = useMemo(() => projects.slice(0, 4), [projects]);
  const filteredProjects = useMemo(() => {
    const q = projectQuery.trim().toLowerCase();
    if (!q) return projects;
    return projects.filter(
      (p) =>
        p.name.toLowerCase().includes(q) ||
        (p.description || '').toLowerCase().includes(q),
    );
  }, [projects, projectQuery]);

  const navItems: { id: DashboardSection; label: string; icon: React.ReactNode }[] = [
    { id: 'overview', label: 'Overview', icon: <LayoutDashboard size={16} aria-hidden="true" /> },
    { id: 'projects', label: 'My Projects', icon: <FolderKanban size={16} aria-hidden="true" /> },
    { id: 'create', label: 'Create with AI', icon: <Sparkles size={16} aria-hidden="true" /> },
    { id: 'explain', label: 'AI Code Explanation', icon: <Code2 size={16} aria-hidden="true" /> },
    { id: 'settings', label: 'Settings', icon: <SettingsIcon size={16} aria-hidden="true" /> },
  ];


  return (
    <div className="saas-shell">
      <aside className="saas-sidebar" aria-label="Dashboard navigation">
        <div className="saas-sidebar-section">
          <div className="saas-sidebar-label">WORKSPACE</div>
          <nav className="saas-nav">
            {navItems.map((item) => (
              <button
                key={item.id}
                type="button"
                className={`saas-nav-item ${section === item.id ? 'is-active' : ''}`}
                onClick={() => setSection(item.id)}
                aria-current={section === item.id ? 'page' : undefined}
              >
                {item.icon}
                <span>{item.label}</span>
              </button>
            ))}
          </nav>
        </div>

        <div className="saas-sidebar-footer">
          <button
            type="button"
            className="saas-nav-item"
            onClick={reopenOnboarding}
          >
            <HelpCircle size={16} aria-hidden="true" />
            <span>Guided Tour</span>
          </button>
        </div>
      </aside>

      <div className="saas-main">
        {showOnboarding && (
          <section className="saas-onboarding" aria-label="First-time user walkthrough">
            <div className="saas-onboarding-head">
              <div className="saas-onboarding-badge">
                <BookOpen size={14} aria-hidden="true" />
                <span>Quick Walkthrough ({onboardingStep + 1} of {ONBOARDING_STEPS.length})</span>
              </div>
              <button
                type="button"
                className="saas-icon-btn"
                onClick={dismissOnboarding}
                aria-label="Skip walkthrough"
              >
                <X size={16} aria-hidden="true" />
              </button>
            </div>
            <h3>{ONBOARDING_STEPS[onboardingStep].title}</h3>
            <p>{ONBOARDING_STEPS[onboardingStep].description}</p>
            <div className="saas-onboarding-actions">
              <button type="button" className="ws-btn" onClick={dismissOnboarding}>
                Skip tour
              </button>
              <div className="saas-onboarding-step-btns">
                {onboardingStep > 0 && (
                  <button
                    type="button"
                    className="ws-btn"
                    onClick={() => setOnboardingStep((s) => s - 1)}
                  >
                    Back
                  </button>
                )}
                {onboardingStep < ONBOARDING_STEPS.length - 1 ? (
                  <button
                    type="button"
                    className="ws-btn ws-btn-primary"
                    onClick={() => setOnboardingStep((s) => s + 1)}
                  >
                    Next
                  </button>
                ) : (
                  <button
                    type="button"
                    className="ws-btn ws-btn-primary"
                    onClick={dismissOnboarding}
                  >
                    Get Started
                  </button>
                )}
              </div>
            </div>
          </section>
        )}

        {section === 'overview' && (
          <div className="saas-view">
            <section className="saas-hero saas-hero-v2">
              <div className="saas-hero-copy">
                <span className="saas-eyebrow">AETHERUI 3D · AI STUDIO</span>
                <h2>Turn any screenshot into production code.</h2>
                <p>
                  Drop a UI screenshot or design reference. Gemini analyzes layout, typography,
                  colors, and repeated cards to build editable HTML, CSS, and React with live
                  sandboxed preview.
                </p>
                <div className="saas-workflow-pills" aria-label="How it works">
                  <span><strong>01</strong> Upload Screenshot</span>
                  <span><strong>02</strong> AI Builds Code</span>
                  <span><strong>03</strong> Preview &amp; Export</span>
                </div>
              </div>
              <div className="saas-hero-actions">
                <button
                  type="button"
                  className="ws-btn ws-btn-primary saas-cta-primary saas-cta-glow"
                  onClick={() => setSection('create')}
                  disabled={busy}
                >
                  <Sparkles size={16} aria-hidden="true" />
                  Create with AI
                </button>
                <button
                  type="button"
                  className="ws-btn"
                  onClick={onCreateBlankProject}
                  disabled={busy}
                >
                  <Plus size={15} aria-hidden="true" />
                  New Blank Project
                </button>
              </div>
            </section>

            <section className="saas-stats-row" aria-label="Workspace summary">
              <div className="saas-stat-card">
                <span className="saas-stat-label">Total Projects</span>
                <strong className="saas-stat-value">{projects.length}</strong>
                <span className="saas-stat-hint">Stored securely in your workspace</span>
              </div>
              <div className="saas-stat-card">
                <span className="saas-stat-label">Workflow</span>
                <strong className="saas-stat-value">Screenshot → Code</strong>
                <span className="saas-stat-hint">Upload, analyze, preview, refine, export</span>
              </div>
              <div className="saas-stat-card">
                <span className="saas-stat-label">3D Spatial View</span>
                <strong className="saas-stat-value">Available</strong>
                <button type="button" className="saas-link-btn" onClick={onOpenSpatialLab}>
                  Open Spatial Lab →
                </button>
              </div>
            </section>

            <section className="saas-section">
              <div className="saas-section-head">
                <div>
                  <h3>Recent Projects</h3>
                  <p>Pick up where you left off or inspect generated code.</p>
                </div>
                {projects.length > 0 && (
                  <button type="button" className="saas-link-btn" onClick={() => setSection('projects')}>
                    View all ({projects.length})
                  </button>
                )}
              </div>

              {recentProjects.length === 0 ? (
                <div className="saas-empty-state">
                  <Layers size={28} aria-hidden="true" />
                  <h4>No projects yet</h4>
                  <p>
                    Start by uploading a UI screenshot in <strong>Create with AI</strong> or
                    create a blank project to write HTML/CSS directly.
                  </p>
                  <div className="saas-empty-actions">
                    <button
                      type="button"
                      className="ws-btn ws-btn-primary"
                      onClick={onCreateFromScreenshot}
                      disabled={busy}
                    >
                      <Sparkles size={15} aria-hidden="true" />
                      Upload Screenshot
                    </button>
                    <button
                      type="button"
                      className="ws-btn"
                      onClick={onCreateBlankProject}
                      disabled={busy}
                    >
                      Start Blank Project
                    </button>
                  </div>
                </div>
              ) : (
                <div className="saas-project-grid">
                  {recentProjects.map((project) => (
                    <article key={project.project_id} className="saas-project-card">
                      <div className="saas-project-card-top">
                        <strong>{project.name}</strong>
                        <span className="saas-badge">{project.file_count} files</span>
                      </div>
                      <p className="saas-project-desc">
                        {project.description || 'Editable web workspace'}
                      </p>
                      <div className="saas-project-meta">
                        <span>Updated {formatShortDate(project.updated_at_utc)}</span>
                        <button
                          type="button"
                          className="ws-btn ws-btn-primary"
                          onClick={() => onOpenProject(project.project_id)}
                          disabled={busy}
                        >
                          Open
                        </button>
                      </div>
                    </article>
                  ))}
                </div>
              )}
            </section>
          </div>
        )}

        {section === 'projects' && (
          <div className="saas-view">
            <div className="saas-section-head">
              <div>
                <h2>My Projects</h2>
                <p>All workspaces saved to your account ({projects.length}).</p>
              </div>
              <div className="saas-hero-actions">
                <input
                  type="search"
                  className="ws-input saas-search"
                  placeholder="Filter projects..."
                  value={projectQuery}
                  onChange={(e) => setProjectQuery(e.target.value)}
                  aria-label="Filter projects"
                />
                <button
                  type="button"
                  className="ws-btn ws-btn-primary"
                  onClick={onCreateBlankProject}
                  disabled={busy}
                >
                  <Plus size={15} aria-hidden="true" />
                  New Project
                </button>
              </div>
            </div>

            {filteredProjects.length === 0 ? (
              <div className="saas-empty-state">
                <FolderKanban size={28} aria-hidden="true" />
                <h4>{projects.length === 0 ? 'No projects created yet' : 'No matching projects'}</h4>
                <p>
                  {projects.length === 0
                    ? 'Create a project from a screenshot or start with a blank template.'
                    : 'Try a different search term.'}
                </p>
              </div>
            ) : (
              <div className="saas-project-grid">
                {filteredProjects.map((project) => (
                  <article key={project.project_id} className="saas-project-card">
                    <div className="saas-project-card-top">
                      <strong>{project.name}</strong>
                      <span className="saas-badge">{project.file_count} files</span>
                    </div>
                    <p className="saas-project-desc">
                      {project.description || 'Editable web workspace'}
                    </p>
                    <div className="saas-project-meta">
                      <span>Updated {formatShortDate(project.updated_at_utc)}</span>
                      <button
                        type="button"
                        className="ws-btn ws-btn-primary"
                        onClick={() => onOpenProject(project.project_id)}
                        disabled={busy}
                      >
                        Open Workspace
                      </button>
                    </div>
                  </article>
                ))}
              </div>
            )}
          </div>
        )}

        {section === 'create' && (
          <div className="saas-view">
            <div className="saas-section-head">
              <div>
                <h2>Create with AI — Guided Workflow</h2>
                <p>
                  Follow a structured path from screenshot upload to editable, previewable code.
                </p>
              </div>
            </div>

            <div className="saas-guide-grid">
              <article className="saas-guide-card">
                <span className="saas-step-pill">Step 1 · Choose Start</span>
                <h3>Upload a Screenshot or Design Reference</h3>
                <p>
                  Upload any PNG, JPEG, or WEBP UI screenshot. Gemini inspects layout, typography,
                  colors, spacing, repeated cards, and responsive structure.
                </p>
                <button
                  type="button"
                  className="ws-btn ws-btn-primary"
                  onClick={onCreateFromScreenshot}
                  disabled={busy}
                >
                  <Sparkles size={15} aria-hidden="true" />
                  Upload Screenshot & Generate
                </button>
              </article>

              <article className="saas-guide-card">
                <span className="saas-step-pill">Alternative · Blank</span>
                <h3>Start a Blank Project</h3>
                <p>
                  Create an empty HTML5/CSS3 workspace and write code directly in the editor with
                  live sandboxed preview.
                </p>
                <button
                  type="button"
                  className="ws-btn"
                  onClick={onCreateBlankProject}
                  disabled={busy}
                >
                  <Plus size={15} aria-hidden="true" />
                  Create Blank Project
                </button>
              </article>

              <article className="saas-guide-card">
                <span className="saas-step-pill">Continue</span>
                <h3>Continue an Existing Project</h3>
                <p>
                  Open any existing workspace to edit files, run AI refinement, or export your code.
                </p>
                <button
                  type="button"
                  className="ws-btn"
                  onClick={() => setSection('projects')}
                >
                  <FolderKanban size={15} aria-hidden="true" />
                  Browse My Projects ({projects.length})
                </button>
              </article>
            </div>

            <section className="saas-analysis-checklist">
              <h3>What happens during AI Analysis & Generation</h3>
              <div className="saas-checklist-grid">
                {[
                  'Layout & section hierarchy',
                  'Typography & font scale',
                  'Color tokens & WCAG contrast',
                  'Spacing & grid alignment',
                  'Repeated cards & metadata',
                  'Responsive viewport reflow',
                ].map((item) => (
                  <div key={item} className="saas-checklist-item">
                    <CheckCircle2 size={15} aria-hidden="true" />
                    <span>{item}</span>
                  </div>
                ))}
              </div>
            </section>
          </div>
        )}

        {section === 'explain' && (
          <div className="saas-view">
            <div className="saas-section-head">
              <div>
                <h2>AI Code Explanation</h2>
                <p>
                  Open any project workspace and click <strong>Explain Code</strong> to get a
                  structured, code-referenced breakdown of your HTML, CSS, JavaScript, or React files.
                </p>
              </div>
            </div>
            <div className="saas-guide-grid">
              <article className="saas-guide-card">
                <h3>What AI Code Explanation Covers</h3>
                <ul className="saas-example-list">
                  <li>File overview, purpose, and execution flow.</li>
                  <li>Actual HTML landmarks, CSS selectors, and custom properties.</li>
                  <li>Dependencies, potential issues, and evidence-based improvements.</li>
                </ul>
              </article>
              <article className="saas-guide-card">
                <h3>Open a Project to Explain</h3>
                <p>
                  {projects.length > 0
                    ? 'Select a project to inspect its files with AI Code Explanation.'
                    : 'Create a project first to use AI Code Explanation.'}
                </p>
                {projects.length > 0 ? (
                  <button
                    type="button"
                    className="ws-btn ws-btn-primary"
                    onClick={() => onOpenProject(projects[0].project_id)}
                  >
                    <Code2 size={15} aria-hidden="true" />
                    Open {projects[0].name}
                  </button>
                ) : (
                  <button
                    type="button"
                    className="ws-btn ws-btn-primary"
                    onClick={onCreateFromScreenshot}
                  >
                    Create with AI
                  </button>
                )}
              </article>
            </div>
          </div>
        )}

        {section === 'settings' && (
          <div className="saas-view">
            <div className="saas-section-head">
              <div>
                <h2>Settings</h2>
                <p>Account, workspace preferences, and onboarding controls.</p>
              </div>
            </div>
            <div className="saas-guide-grid">
              <article className="saas-guide-card">
                <h3>Account</h3>
                <p>Signed in as <strong>{userEmail}</strong></p>
                <p className="saas-stat-hint">
                  Session is protected with HttpOnly cookies and CSRF validation.
                </p>
              </article>
              <article className="saas-guide-card">
                <h3>Onboarding & Help</h3>
                <p>Revisit the 6-step product walkthrough anytime.</p>
                <button type="button" className="ws-btn" onClick={reopenOnboarding}>
                  <HelpCircle size={15} aria-hidden="true" />
                  Show Guided Tour
                </button>
              </article>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
