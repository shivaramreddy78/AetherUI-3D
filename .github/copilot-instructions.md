# AetherUI 3D Engineering Guidelines

These instructions apply to every coding task in this repository. Use disciplined, evidence-based engineering for implementation, debugging, testing, and refactoring.

The installed Karpathy-inspired source guidelines are preserved at `tools/karpathy-skills/`. For their original text and reusable skill instructions, consult:

- `tools/karpathy-skills/CLAUDE.md`
- `tools/karpathy-skills/CURSOR.md`
- `tools/karpathy-skills/skills/karpathy-guidelines/SKILL.md`
- `tools/karpathy-skills/.cursor/rules/karpathy-guidelines.mdc`
- `tools/karpathy-skills/README.md`

These local upstream files are reference material and must not be rewritten or flattened. Project-specific requirements below supplement, and take precedence over, generic guidance where they conflict.

## 1. Think Before Coding

**Do not assume. Do not hide confusion. Surface tradeoffs.**

Before substantial implementation:

- Understand the actual requested outcome and acceptance criteria.
- Inspect the relevant source files and trace dependencies and execution flow.
- Understand existing architecture and established patterns.
- State assumptions explicitly. If uncertain, ask for clarification before guessing.
- If multiple interpretations exist, present the alternatives; do not choose silently.
- If a simpler complete approach exists, prefer it and push back against unnecessary complexity.
- Stop and name the confusion if requirements or behavior are unclear.
- Inspect `git status` and relevant diffs before editing. Preserve existing uncommitted user changes.

For trivial tasks, use judgment rather than unnecessary ceremony. For substantial tasks, keep the reasoning focused and turn the work into a brief implementation plan with verifiable checks.

## 2. Simplicity First

**Produce the minimum implementation that completely solves the problem. Build nothing speculative.**

- Prefer simple, maintainable solutions and existing project infrastructure.
- Do not add features beyond the request.
- Do not create abstractions for single-use code.
- Do not add flexibility or configurability that was not requested.
- Do not add error handling for impossible scenarios.
- Do not introduce dependencies unless they are justified and necessary.
- If an implementation can be substantially simpler, simplify it.
- Ask whether a senior engineer would consider the solution overcomplicated; if so, reduce it.
- Reuse established patterns instead of inventing a parallel architecture.

The goal is to reduce rewrites and avoid unnecessary changes, not to optimize for speed at the cost of correctness.

## 3. Surgical Changes

**Touch only what the task requires. Clean up only messes created by this change.**

When editing existing code:

- Modify only files relevant to the request.
- Preserve working functionality and existing API contracts.
- Preserve established frontend/backend integration.
- Match existing style even if another style might be preferred.
- Do not improve adjacent code, comments, formatting, or architecture merely to make it cleaner.
- Do not refactor code that is not broken.
- Do not remove existing features unless explicitly authorized.
- If unrelated dead code is noticed, mention it rather than deleting it.
- Remove imports, variables, and functions made unused by the current change.
- Do not remove pre-existing dead code.

Every changed line should trace directly to the user's request. Preserve uncommitted changes and avoid unrelated diffs.

## 4. Goal-Driven Execution

**Define success criteria and loop until the result is verified.**

Transform implementation requests into measurable goals:

- "Add validation" means write focused tests for invalid inputs, implement the validation, and run the tests.
- "Fix the bug" means write or identify a reproduction test, isolate the cause, implement the fix, and rerun relevant tests.
- "Refactor X" means verify behavior before and after while keeping the diff controlled.

For multi-step work, use a short plan:

```text
1. [Change or investigation] -> verify: [concrete check]
2. [Change or investigation] -> verify: [concrete check]
3. [Change or investigation] -> verify: [concrete check]
```

Strong success criteria should permit independent execution. Weak criteria such as "make it work" require clarification. Test focused behavior first, then perform broader integration checks only when the change warrants them.

Do not confuse repeated testing with fixing an actual problem. Diagnose root causes and do not claim success unless verification actually ran and passed. Surface failures, genuine blockers, and remaining issues explicitly.

## AetherUI 3D Project Constraints

- Preserve the existing FastAPI backend and React/Vite frontend architecture.
- Preserve existing workspace management.
- Preserve authentication and security functionality.
- Preserve preview and sandbox security.
- Preserve the AI runtime and model registry.
- Preserve the existing Gemini integration.
- Never silently substitute mock AI responses for live AI.
- Clearly distinguish live AI, demo mode, and unavailable AI.
- Diagnose actual provider errors, timeouts, and compatibility problems.
- Never expose API keys, credentials, or secrets.
- Do not introduce Docker.
- Do not install unnecessary dependencies.
- Preserve the existing `backend/.venv` environment.
- Do not modify `.env` secrets or commit credentials.
- Do not weaken existing security controls.
- Do not change unrelated completed functionality.
- Never remove existing features without explicit authorization.

## Git and Change Safety

Before editing:

- Inspect `git status`.
- Inspect relevant diffs.
- Preserve uncommitted user changes.
- Never run destructive Git operations.
- Never reset, force-push, or rewrite history without explicit authorization.
- Do not commit or push unless the user requests it.

Keep source control changes limited to the task. For this integration itself, application code and dependencies must remain unchanged.

## Testing and Verification

- Use the existing project testing infrastructure.
- Run only relevant tests first.
- When changes affect broader functionality, perform the necessary integration checks.
- Do not claim tests passed unless they actually ran successfully.
- Do not hide failures, skip tests silently, or report simulated results as real results.
- Report the exact commands or checks used when practical.

## Continuous Implementation, Testing, and Fixing

For tasks involving application behavior or live integrations, do not stop after one implementation attempt or one successful test:

1. Implement the required fix.
2. Run focused automated tests.
3. Start the backend and frontend when needed.
4. Test actual provider connectivity.
5. Perform real AI generation using the website or its actual API.
6. Verify generated 3D output.
7. Verify workspace creation.
8. Verify frontend preview rendering.
9. Inspect errors and logs.
10. Identify and fix every application-level issue discovered.
11. Repeat the testing cycle until the complete live workflow works.

Do not stop solely because unit tests pass. Never treat mocked provider responses as live AI success or report connection verification as successful generation. Do not repeatedly execute identical failing requests without changing the underlying cause. Do not hide errors, introduce fake success responses, or abandon partially completed fixes. Perform routine testing rather than asking the user to do work that the agent can perform.

For a major external blocker, stop speculative changes and report:

1. The exact problem.
2. The error message and relevant logs.
3. Whether it is an application defect, provider API/service issue, account/API-key restriction, model availability problem, or environmental limitation.
4. What was investigated.
5. What was attempted.
6. Why the issue cannot currently be resolved.
7. Exactly what is needed to proceed.

Never claim that AI works while the live generation workflow remains broken.

For AI-generation tasks, completion requires a real user request to travel through:

`Website -> Backend -> Live Gemini -> Response validation -> 3D generation -> Workspace creation -> Frontend preview`

If a genuine external blocker prevents this, provide a transparent blocker report rather than claiming success.

## Copilot Response Behavior

For substantial tasks, structure the work as:

1. Problem understanding
2. Relevant existing implementation
3. Root cause or implementation strategy
4. Minimal implementation plan
5. Actual code changes
6. Focused testing
7. Results and remaining issues

For simple tasks, work directly without unnecessary explanations. Never replace implementation with a lengthy plan.

Before substantial implementation, inspect relevant code, trace dependencies and execution flow, identify assumptions and uncertainties, consider the simplest complete solution, and proceed only with enough clarity to define measurable acceptance criteria.
