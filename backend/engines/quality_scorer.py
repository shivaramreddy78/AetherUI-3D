"""Transparent quality scoring separating objective validation checks from heuristics."""

from __future__ import annotations

import re

from backend.schemas.design_spec import DesignSpecIR
from backend.schemas.synthesis import (
    CodeTraceabilityEntry,
    CodeValidationReport,
    GeneratedCodeFile,
    QualityCheckScore,
    SynthesisQualityReport,
)

_HEX_LITERAL_RE = re.compile(r"#[0-9A-Fa-f]{6}\b")


def score_synthesized_bundle(
    *,
    files: list[GeneratedCodeFile],
    validation: CodeValidationReport,
    ir: DesignSpecIR,
    traceability: list[CodeTraceabilityEntry],
) -> SynthesisQualityReport:
    """Compute objective deterministic validation scores separately from heuristic signals."""
    allowed_hexes = {t.hex.upper() for t in ir.color_tokens} | {
        c.upper() for c in ir.accessibility_constraints.safe_palette_candidates
    }

    cited_hexes: list[str] = []
    for artifact in files:
        cited_hexes.extend(h.upper() for h in _HEX_LITERAL_RE.findall(artifact.source_code))

    if cited_hexes:
        matching_hexes = sum(1 for h in cited_hexes if h in allowed_hexes)
        token_adherence = round((matching_hexes / len(cited_hexes)) * 100.0, 2)
    else:
        token_adherence = 100.0

    trace_by_path = {entry.file_path: entry for entry in traceability}
    if files:
        traced_files = sum(
            1
            for f in files
            if (
                f.ir_node_ids
                or f.assumption_ids
                or (
                    f.path in trace_by_path
                    and (
                        trace_by_path[f.path].evidence_references
                        or trace_by_path[f.path].assumption_ids
                        or trace_by_path[f.path].ir_node_ids
                    )
                )
            )
        )
        trace_coverage = round((traced_files / len(files)) * 100.0, 2)
    else:
        trace_coverage = 0.0

    no_path_errors = not any(e.category in {"path_safety", "bundle_limit"} for e in validation.blocking_errors)
    no_security_errors = not any(
        e.category in {"html_security", "js_ts_screening", "import_allowlist", "secret_scan", "network_reference"}
        for e in validation.blocking_errors
    )
    a11y_warnings = [w for w in validation.warnings if w.category == "accessibility"]
    a11y_score = max(0.0, round(100.0 - (len(a11y_warnings) * 20.0), 2))

    deterministic_checks = [
        QualityCheckScore(
            metric_id="path_manifest_safety",
            label="Path & Bundle Boundary Safety",
            score=100.0 if no_path_errors else 0.0,
            is_objective_measurement=True,
            basis="Deterministic relative POSIX path, extension, and byte-limit enforcement.",
            rationale="Passed all path and size boundaries." if no_path_errors else "Path or size limit check failed.",
        ),
        QualityCheckScore(
            metric_id="static_security_checks",
            label="Zero-Execution Static Security Screening",
            score=100.0 if no_security_errors else 0.0,
            is_objective_measurement=True,
            basis="Deterministic HTMLParser, static import allowlist, secret regex, and sink scan.",
            rationale="No blocked static patterns found." if no_security_errors else "Blocked HTML, sink, URL, secret, or import detected.",
        ),
        QualityCheckScore(
            metric_id="ir_token_adherence",
            label="DesignSpecIR Color Token Adherence",
            score=token_adherence,
            is_objective_measurement=True,
            basis="Ratio of 6-digit hex literals matching measured CV or WCAG-safe IR tokens.",
            rationale=f"{len(cited_hexes)} hex literal(s) inspected against IR palette tokens.",
        ),
        QualityCheckScore(
            metric_id="evidence_traceability_coverage",
            label="Evidence & Assumption Traceability",
            score=trace_coverage,
            is_objective_measurement=True,
            basis="Share of generated files explicitly linked to valid IR nodes, evidence, or assumptions.",
            rationale=f"{len(traceability)} traceability link(s) reconciled across {len(files)} file(s).",
        ),
        QualityCheckScore(
            metric_id="static_accessibility_hygiene",
            label="Static Accessibility Markup Hygiene",
            score=a11y_score,
            is_objective_measurement=True,
            basis="Deterministic checks for <main>/<header>/<nav>, img alt attributes, and semantic buttons.",
            rationale=f"Detected {len(a11y_warnings)} static accessibility warning(s).",
        ),
    ]

    passed_count = sum(1 for item in deterministic_checks if item.score == 100.0)

    # Heuristic quality indicators explicitly marked is_objective_measurement=False.
    combined_source = "\n".join(f.source_code for f in files)
    ir_roles = [n.role for n in ir.component_nodes if n.role != "page_shell"]
    matched_roles = sum(1 for role in ir_roles if role.lower() in combined_source.lower()) if ir_roles else len(files) > 0
    structural_score = (
        round((matched_roles / len(ir_roles)) * 100.0, 1)
        if ir_roles
        else (80.0 if files else 0.0)
    )
    modularity_score = min(100.0, round(50.0 + len(files) * 15.0, 1)) if files else 0.0
    responsive_present = any("Detected Tailwind responsive prefix" in item for item in validation.responsive_heuristics)
    responsive_score = 80.0 if responsive_present else 40.0

    heuristic_indicators = [
        QualityCheckScore(
            metric_id="structural_completeness_heuristic",
            label="Structural Completeness (Heuristic)",
            score=structural_score,
            is_objective_measurement=False,
            basis="Heuristic text search for IR component roles within generated source files.",
            rationale="Reflects role coverage estimate; does not verify visual rendering equivalence.",
        ),
        QualityCheckScore(
            metric_id="component_modularity_heuristic",
            label="Component Modularity (Heuristic)",
            score=modularity_score,
            is_objective_measurement=False,
            basis="Heuristic count of separated token/component/entrypoint artifacts.",
            rationale=f"Bundle splits concerns across {len(files)} artifact(s); maintainability remains subjective.",
        ),
        QualityCheckScore(
            metric_id="responsive_utility_heuristic",
            label="Responsive Utility Presence (Heuristic)",
            score=responsive_score,
            is_objective_measurement=False,
            basis="Lexical presence of responsive breakpoint prefixes or flex/grid classes.",
            rationale="Utility class presence does not verify layout behavior in a real browser.",
        ),
    ]

    unverified_claims: list[str] = [
        "TypeScript compiler type-checking was not executed (tsc_verified=false).",
        "Generated code was not executed in a Node or browser runtime (runtime_executed=false).",
        "Visual layout fidelity and real rendered contrast require future isolated browser verification.",
    ]
    for entry in traceability:
        for bad_ref in entry.unverified_references:
            unverified_claims.append(f"{entry.file_path}: rejected unverified reference '{bad_ref}'.")

    return SynthesisQualityReport(
        deterministic_checks_passed=passed_count,
        deterministic_checks_total=len(deterministic_checks),
        ir_token_adherence_pct=token_adherence,
        evidence_traceability_coverage_pct=trace_coverage,
        deterministic_checks=deterministic_checks,
        heuristic_indicators=heuristic_indicators,
        unverified_claims=list(dict.fromkeys(unverified_claims)),
        limitations=[
            "Objective deterministic checks verify static syntax/security/token invariants only.",
            "Heuristic indicators are non-empirical estimates and must not be treated as measured metrics.",
            "Regex and lexical JS/TS screening is not a complete security or TypeScript compiler boundary.",
        ],
    )
