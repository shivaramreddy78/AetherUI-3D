"""Phase 6 intelligent AI orchestration: task routing, relevance-ranked token budgeting, and concurrency guards."""

from __future__ import annotations

import hashlib
import re
import threading
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from backend.ai.gemini_provider import estimate_token_count
from backend.ai.provider import AIProviderError
from backend.core.security import wrap_untrusted_text
from backend.dev_intelligence.context_collector import (
    CollectedWorkspaceFile,
    WorkspaceContextBundle,
)
from backend.schemas.dev_intelligence import (
    CompletenessStatus,
    GeminiDevelopmentPlanPayload,
    OrchestrationTelemetry,
    TaskClassification,
)

DEFAULT_CONTEXT_TOKEN_BUDGET = 8_000
_TOKEN_WORD_RE = re.compile(r"[a-z0-9_./-]{3,40}")


class DevConcurrencyConflictError(AIProviderError):
    """Raised when duplicate in-flight AI work or concurrency capacity blocks a request."""

    error_code = "AI_REQUEST_IN_FLIGHT"
    status_code = 409


class DevOperationGuard:
    """Thread-safe concurrency and duplicate in-flight AI request protector."""

    def __init__(self, *, max_concurrent: int = 4) -> None:
        self._max_concurrent = max(1, max_concurrent)
        self._lock = threading.Lock()
        self._active_total = 0
        self._in_flight_keys: set[str] = set()

    @property
    def active_count(self) -> int:
        with self._lock:
            return self._active_total

    def try_acquire(self, *, project_id: str, operation: str, fingerprint: str) -> str:
        key_raw = f"{project_id}:{operation}:{fingerprint}"
        key_hash = hashlib.sha256(key_raw.encode("utf-8")).hexdigest()[:24]
        with self._lock:
            if key_hash in self._in_flight_keys:
                raise DevConcurrencyConflictError(
                    f"An identical '{operation}' AI request is already running for this project. "
                    "Wait for completion or cancel the active request before retrying."
                )
            if self._active_total >= self._max_concurrent:
                raise DevConcurrencyConflictError(
                    "AI engineering concurrency capacity reached. Please retry in a moment."
                )
            self._active_total += 1
            self._in_flight_keys.add(key_hash)
            return key_hash

    def release(self, token: str | None) -> None:
        if not token:
            return
        with self._lock:
            if token in self._in_flight_keys:
                self._in_flight_keys.remove(token)
            if self._active_total > 0:
                self._active_total -= 1


@dataclass(frozen=True, slots=True)
class TaskRoutingDecision:
    """Classification, recommended thinking posture, and clarification hints."""

    task_classification: TaskClassification
    routing_reason: str
    recommended_thinking_level: str
    preferred_extensions: tuple[str, ...]
    clarification_warnings: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class BudgetedContextResult:
    """Ranked, token-budgeted workspace context payload plus exact telemetry."""

    formatted_xml_block: str
    selected_paths: list[str]
    dropped_paths: list[str]
    estimated_input_tokens: int
    token_budget: int
    budget_truncated: bool


def classify_dev_task(
    *,
    operation: str,
    query_text: str | None,
    target_paths: list[str] | None = None,
    static_analysis: dict[str, Any] | None = None,
) -> TaskRoutingDecision:
    """Classify an AI engineering request into a focused routing strategy."""
    text = (query_text or "").strip().lower()
    targets = [t.lower() for t in (target_paths or []) if t.strip()]
    warnings: list[str] = []

    if operation == "plan" and len(text) < 12 and not targets:
        warnings.append(
            "Goal description is very brief without explicit target_paths; review proposed edits carefully."
        )

    if operation == "diagnose" or any(
        kw in text for kw in ("error", "exception", "fail", "bug", "broken", "syntax", "crash", "cannot find")
    ):
        return TaskRoutingDecision(
            task_classification="bug_fix_and_diagnostics",
            routing_reason="Prioritizing failing files, recent import targets, and syntax/config modules.",
            recommended_thinking_level="low",
            preferred_extensions=(".ts", ".tsx", ".js", ".jsx", ".py", ".json", ".html", ".css"),
            clarification_warnings=tuple(warnings),
        )

    if any(kw in text for kw in ("wcag", "contrast", "aria", "a11y", "accessibility", "focus", "screen reader")):
        return TaskRoutingDecision(
            task_classification="accessibility_remediation",
            routing_reason="Routing to semantic HTML landmarks, ARIA attributes, and CSS contrast tokens.",
            recommended_thinking_level="medium",
            preferred_extensions=(".html", ".css", ".tsx", ".jsx"),
            clarification_warnings=tuple(warnings),
        )

    if any(kw in text for kw in ("css", "style", "layout", "grid", "flex", "theme", "color", "card", "responsive", "ui")) or any(
        t.endswith((".css", ".html", ".svg")) for t in targets
    ):
        return TaskRoutingDecision(
            task_classification="ui_styling_and_layout",
            routing_reason="Focusing context on stylesheets, HTML entry points, and layout components.",
            recommended_thinking_level="low",
            preferred_extensions=(".html", ".css", ".tsx", ".jsx", ".svg"),
            clarification_warnings=tuple(warnings),
        )

    if any(kw in text for kw in ("refactor", "clean", "extract", "dedup", "cycle", "rename", "modular")):
        return TaskRoutingDecision(
            task_classification="refactoring_and_cleanup",
            routing_reason="Prioritizing coupled modules, circular dependency members, and exported symbols.",
            recommended_thinking_level="high",
            preferred_extensions=(".tsx", ".ts", ".jsx", ".js", ".py", ".css"),
            clarification_warnings=tuple(warnings),
        )

    if any(kw in text for kw in ("package", "config", "tsconfig", "vite", "dependency", "import", "manifest")):
        return TaskRoutingDecision(
            task_classification="configuration_and_dependencies",
            routing_reason="Prioritizing manifests, configuration files, and unresolved dependency edges.",
            recommended_thinking_level="low",
            preferred_extensions=(".json", ".ts", ".tsx", ".js", ".html"),
            clarification_warnings=tuple(warnings),
        )

    if operation == "explain":
        return TaskRoutingDecision(
            task_classification="architecture_understanding",
            routing_reason="Focusing context on the target file, its imported modules, and dependents.",
            recommended_thinking_level="low",
            preferred_extensions=(".tsx", ".ts", ".jsx", ".js", ".html", ".css", ".py", ".json"),
            clarification_warnings=tuple(warnings),
        )

    if operation == "analyze":
        return TaskRoutingDecision(
            task_classification="architecture_understanding",
            routing_reason="Balancing entry points, dependency hubs, and architectural diagnostics.",
            recommended_thinking_level="medium",
            preferred_extensions=(".html", ".tsx", ".ts", ".py", ".css", ".json"),
            clarification_warnings=tuple(warnings),
        )

    if static_analysis and static_analysis.get("circular_dependencies") and "cycle" in text:
        return TaskRoutingDecision(
            task_classification="refactoring_and_cleanup",
            routing_reason="Routing to circular dependency members identified statically.",
            recommended_thinking_level="high",
            preferred_extensions=(".tsx", ".ts", ".jsx", ".js", ".py"),
            clarification_warnings=tuple(warnings),
        )

    return TaskRoutingDecision(
        task_classification="feature_implementation",
        routing_reason="Selecting entry points, style tokens, and relevant modular components.",
        recommended_thinking_level="medium",
        preferred_extensions=(".html", ".css", ".tsx", ".ts", ".jsx", ".js"),
        clarification_warnings=tuple(warnings),
    )


def select_relevant_context(
    *,
    bundle: WorkspaceContextBundle,
    static_analysis: dict[str, Any],
    task_route: TaskRoutingDecision,
    target_paths: list[str] | None = None,
    query_text: str | None = None,
    token_budget: int = DEFAULT_CONTEXT_TOKEN_BUDGET,
) -> BudgetedContextResult:
    """Score, rank, and pack safe workspace files strictly within an input token budget."""
    normalized_targets = {t.strip().lstrip("./").lower() for t in (target_paths or []) if t.strip()}
    entry_points = {str(p).lower() for p in static_analysis.get("entry_points", [])}
    issue_paths = {
        str(getattr(d, "path", "")).lower()
        for d in static_analysis.get("diagnostics", [])
        if getattr(d, "path", None)
    }

    # Collect graph neighbors of target/entry files for contextual cohesion
    neighbors: dict[str, set[str]] = defaultdict(set)
    for edge in static_analysis.get("dependency_edges", []):
        src = getattr(edge, "source_path", None)
        dst = getattr(edge, "resolved_path", None)
        if src and dst:
            neighbors[src.lower()].add(dst.lower())
            neighbors[dst.lower()].add(src.lower())

    direct_neighbor_paths: set[str] = set()
    for seed in normalized_targets | entry_points:
        direct_neighbor_paths.update(neighbors.get(seed, set()))

    insights_by_path = {
        getattr(ins, "path", "").lower(): ins for ins in static_analysis.get("file_insights", [])
    }
    query_tokens = {
        tok
        for tok in _TOKEN_WORD_RE.findall((query_text or "").lower())
        if tok not in {"the", "and", "for", "with", "this", "that", "from", "into"}
    }

    def _score_file(f: CollectedWorkspaceFile) -> int:
        p_low = f.path.lower()
        score = 10
        if p_low in normalized_targets:
            score += 120
        elif any(p_low.endswith(f"/{t}") or t in p_low for t in normalized_targets):
            score += 70
        if p_low in entry_points:
            score += 45
        if p_low in direct_neighbor_paths:
            score += 35
        if f.path in {"package.json", "tsconfig.json", "vite.config.ts"}:
            score += 30
        if f.extension in task_route.preferred_extensions:
            score += 22
        if p_low in issue_paths:
            score += 18

        insight = insights_by_path.get(p_low)
        sym_blob = " ".join(
            [p_low]
            + [s.lower() for s in getattr(insight, "symbols", [])]
            + [e.lower() for e in getattr(insight, "exports", [])]
        )
        overlap = sum(1 for tok in query_tokens if tok in sym_blob)
        score += min(48, overlap * 12)
        return score

    ranked = sorted(
        bundle.files,
        key=lambda f: (-_score_file(f), len(f.redacted_content), f.path),
    )

    eff_budget = max(512, token_budget)
    selected_blocks: list[str] = []
    selected_paths: list[str] = []
    dropped_paths: list[str] = []
    used_tokens = 0
    budget_truncated = False

    for idx, file_snap in enumerate(ranked):
        char_cap = 6_000 if idx < 6 else 2_500
        excerpt = file_snap.redacted_content
        local_trunc = False
        if len(excerpt) > char_cap:
            excerpt = excerpt[:char_cap] + "\n...[excerpted for token budget]..."
            local_trunc = True

        block = f"--- FILE: {file_snap.path} ({file_snap.byte_size}B) ---\n{excerpt}"
        block_tokens = estimate_token_count(block)

        if used_tokens + block_tokens > eff_budget:
            # Attempt compressed summary slice ONLY for highest-priority top file if nothing selected yet
            if not selected_blocks:
                tight_chars = max(400, (eff_budget * 4) - 120)
                tight_block = (
                    f"--- FILE: {file_snap.path} ({file_snap.byte_size}B) ---\n"
                    + file_snap.redacted_content[:tight_chars]
                    + "\n...[budget trimmed]..."
                )
                selected_blocks.append(tight_block)
                selected_paths.append(file_snap.path)
                used_tokens += estimate_token_count(tight_block)
                budget_truncated = True
            else:
                dropped_paths.append(file_snap.path)
                budget_truncated = True
            continue

        if local_trunc:
            budget_truncated = True
        selected_blocks.append(block)
        selected_paths.append(file_snap.path)
        used_tokens += block_tokens

    joined = "\n\n".join(selected_blocks) if selected_blocks else "(workspace contains no readable text files)"
    return BudgetedContextResult(
        formatted_xml_block=wrap_untrusted_text("workspace_files", joined),
        selected_paths=selected_paths,
        dropped_paths=dropped_paths,
        estimated_input_tokens=used_tokens,
        token_budget=eff_budget,
        budget_truncated=budget_truncated,
    )


def evaluate_plan_completeness(
    *,
    payload: GeminiDevelopmentPlanPayload,
    bundle: WorkspaceContextBundle,
    task_route: TaskRoutingDecision,
) -> tuple[CompletenessStatus, list[str]]:
    """Inspect generated plan for incomplete, empty, or ambiguous references."""
    warnings = list(task_route.clarification_warnings)
    if not payload.file_changes:
        warnings.append(
            "AI planner proposed zero file changes; provide a more specific goal or target path."
        )
        return "incomplete", warnings

    created_paths = {c.path.strip() for c in payload.file_changes if c.action == "create"}
    known_paths = {f.path for f in bundle.files}
    for step in payload.steps:
        for ap in step.affected_paths:
            cleaned = ap.strip()
            if cleaned and cleaned not in known_paths and cleaned not in created_paths:
                warnings.append(
                    f"Plan step '{step.step_id}' mentions '{cleaned}' which was not included in file_changes."
                )

    if warnings:
        return "ambiguous", warnings
    return "complete", []


def build_orchestration_telemetry(
    *,
    task_route: TaskRoutingDecision,
    context_result: BudgetedContextResult,
    completeness_status: CompletenessStatus = "complete",
    clarification_warnings: list[str] | None = None,
) -> OrchestrationTelemetry:
    """Assemble transparent orchestration telemetry for Phase 6 responses."""
    return OrchestrationTelemetry(
        task_classification=task_route.task_classification,
        routing_reason=task_route.routing_reason,
        selected_context_paths=context_result.selected_paths,
        dropped_context_paths=context_result.dropped_paths,
        estimated_input_tokens=context_result.estimated_input_tokens,
        token_budget=context_result.token_budget,
        budget_truncated=context_result.budget_truncated,
        completeness_status=completeness_status,
        clarification_warnings=(
            list(clarification_warnings)
            if clarification_warnings is not None
            else list(task_route.clarification_warnings)
        ),
    )
