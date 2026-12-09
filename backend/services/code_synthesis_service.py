"""Phase 3.3 async code synthesis service implementing authoritative Option B orchestration."""

from __future__ import annotations

import threading
import time

import anyio

from backend.ai.code_synthesis_provider import GeminiCodeSynthesisProvider
from backend.ai.gemini_provider import GeminiProvider
from backend.ai.mock_provider import MockAIProvider
from backend.ai.mock_synthesis_provider import build_mock_synthesis_payload
from backend.ai.provider import AIProvider, ProviderConfigurationError
from backend.ai.visual_intelligence import VisualIntelligenceEngine
from backend.core.config import Settings
from backend.engines.code_validator import validate_generated_bundle
from backend.engines.design_spec_builder import build_design_spec_ir
from backend.engines.quality_scorer import score_synthesized_bundle
from backend.prompts.synthesis_templates import SYNTHESIS_PROMPT_VERSION
from backend.schemas.analysis import DetectedComponent, VisualAnalysisRequest
from backend.schemas.base import ProvenanceTag, SynthesisProvenance
from backend.schemas.design_spec import DesignSpecIR
from backend.schemas.recommendations import EvidenceReference
from backend.schemas.synthesis import (
    CodeSynthesisResponse,
    CodeSynthesisSpec,
    CodeTraceabilityEntry,
    CodeValidationReport,
    DesignTokens,
    GeminiCodeSynthesisPayload,
    GeneratedCodeFile,
    ServerAnalysisSummary,
    SynthesisExecutionMetadata,
    SynthesisRequestOptions,
)
from backend.services.foundation_service import run_deterministic_pipeline, select_ai_provider


class SynthesisConcurrencyError(Exception):
    """Raised immediately when concurrent synthesis requests reach configured capacity."""


class SynthesisValidationError(Exception):
    """Raised when synthesized files fail mandatory zero-execution security or bundle checks."""

    def __init__(self, message: str, *, report: CodeValidationReport | None = None) -> None:
        super().__init__(message)
        self.report = report


class SynthesisConcurrencyGuard:
    """Non-blocking thread-safe concurrency limiter capping active synthesis requests."""

    def __init__(self, *, max_concurrent: int = 4) -> None:
        if isinstance(max_concurrent, bool) or max_concurrent <= 0:
            raise ValueError("max_concurrent must be a positive integer.")
        self._max_concurrent = max_concurrent
        self._active = 0
        self._lock = threading.Lock()

    @property
    def active_count(self) -> int:
        with self._lock:
            return self._active

    def try_acquire(self) -> bool:
        with self._lock:
            if self._active >= self._max_concurrent:
                return False
            self._active += 1
            return True

    def release(self) -> None:
        with self._lock:
            if self._active > 0:
                self._active -= 1


def _reconcile_traceability(
    *,
    payload: GeminiCodeSynthesisPayload,
    ir: DesignSpecIR,
    provenance: SynthesisProvenance,
) -> list[CodeTraceabilityEntry]:
    valid_nodes = {n.node_id for n in ir.component_nodes}
    valid_assumptions = {a.assumption_id for a in ir.assumptions}
    ev_map = {f"{ev.source_type}:{ev.reference_id}": ev for ev in ir.evidence_references}

    by_path = {link.file_path: link for link in payload.traceability_links}
    entries: list[CodeTraceabilityEntry] = []

    for draft in payload.files:
        link = by_path.get(draft.path)
        raw_nodes = link.ir_node_ids if link is not None else draft.ir_node_ids
        raw_asms = link.assumption_ids if link is not None else draft.assumption_ids
        raw_evs = link.evidence_ids if link is not None else []

        verified_nodes: list[str] = []
        verified_asms: list[str] = []
        verified_evs: list[EvidenceReference] = []
        unverified: list[str] = []

        for nid in raw_nodes:
            if nid in valid_nodes:
                verified_nodes.append(nid)
            else:
                unverified.append(f"ir_node:{nid}")

        for aid in raw_asms:
            if aid in valid_assumptions:
                verified_asms.append(aid)
            else:
                unverified.append(f"assumption:{aid}")

        for ev_key in raw_evs:
            if ev_key in ev_map:
                verified_evs.append(ev_map[ev_key])
            else:
                unverified.append(f"evidence:{ev_key}")

        entries.append(
            CodeTraceabilityEntry(
                file_path=draft.path,
                ir_node_ids=verified_nodes,
                evidence_references=verified_evs,
                assumption_ids=verified_asms,
                unverified_references=unverified,
                provenance=provenance,
            )
        )
    return entries


def _build_legacy_spec(
    *,
    ir: DesignSpecIR,
    files: list[GeneratedCodeFile],
    execution_mode: str,
    model_used: str,
    is_mock: bool,
) -> CodeSynthesisSpec:
    html_code = next((f.source_code for f in files if f.file_type == "html"), "")
    tsx_code = next((f.source_code for f in files if f.file_type == "tsx"), None)
    ts_interfaces = next((f.source_code for f in files if f.path.endswith("design.ts")), None)
    if not html_code:
        html_code = "<main data-synthesized='react-bundle'>See generated TSX files.</main>"

    legacy_prov: ProvenanceTag = "mock_simulated" if is_mock else "ai_inferred"
    return CodeSynthesisSpec(
        html_tailwind_code=html_code,
        react_tsx_code=tsx_code,
        typescript_interfaces=ts_interfaces,
        tailwind_suggestions=[
            f"Use WCAG-verified accent/text tokens: {', '.join(ir.accessibility_constraints.safe_palette_candidates[:3])}"
        ]
        if ir.accessibility_constraints.safe_palette_candidates
        else [],
        design_tokens=DesignTokens(
            colors={t.token_name: t.hex for t in ir.color_tokens},
            spacing_scale=list(ir.spacing_scale),
            typography_notes=list(ir.typography_assumptions),
        ),
        component_specs=[
            DetectedComponent(
                type=n.role,
                label=n.label,
                depth_layer=n.depth_layer,
            )
            for n in ir.component_nodes
            if n.node_id != "ir_root"
        ],
        execution_mode=execution_mode,  # type: ignore[arg-type]
        model_used=model_used,
        provenance=legacy_prov,
    )


async def synthesize_ui_from_upload(
    image_bytes: bytes,
    settings: Settings,
    *,
    options: SynthesisRequestOptions,
    provider: AIProvider | None = None,
    concurrency_guard: SynthesisConcurrencyGuard | None = None,
) -> CodeSynthesisResponse:
    """Execute Option B server-authoritative analysis followed by validated code synthesis."""
    guard = concurrency_guard or SynthesisConcurrencyGuard(
        max_concurrent=settings.max_concurrent_synthesis
    )
    if not guard.try_acquire():
        raise SynthesisConcurrencyError(
            "Synthesis worker capacity reached. Please retry shortly."
        )

    started_total = time.perf_counter()
    try:
        # Fail fast before expensive CV/AI work when live mode lacks credentials.
        if not settings.demo_mock_mode and not settings.has_api_key:
            raise ProviderConfigurationError(
                "GEMINI_API_KEY is required when DEMO_MOCK_MODE is disabled."
            )

        active_provider = provider or select_ai_provider(settings)
        det_request = VisualAnalysisRequest(
            text_size=options.text_size,
            include_layout_regions=options.include_layout_regions,
            include_code_synthesis=False,
        )
        deterministic = await anyio.to_thread.run_sync(
            lambda: run_deterministic_pipeline(image_bytes, settings, request=det_request)
        )

        visual_engine = VisualIntelligenceEngine(settings=settings, provider=active_provider)
        visual_analysis = await visual_engine.analyze(
            processed_image=deterministic.processed_image,
            color_result=deterministic.color_result,
            contrast_analysis=deterministic.contrast_analysis,
            score_result=deterministic.score_result,
            layout_result=deterministic.layout_result,
            deterministic_time_ms=deterministic.total_processing_time_ms,
            analysis_focus=options.analysis_focus,
            media_resolution=options.media_resolution,
        )

        # Build DesignSpecIR strictly from server-generated VisualAnalysisResponse.
        design_ir = build_design_spec_ir(
            analysis=visual_analysis,
            options=options,
            settings=settings,
        )

        is_mock = isinstance(active_provider, MockAIProvider)
        if is_mock:
            synth_started = time.perf_counter()
            raw_payload = build_mock_synthesis_payload(ir=design_ir, options=options)
            synthesis_ms = max(0, int(round((time.perf_counter() - synth_started) * 1000.0)))
            synth_model = MockAIProvider.MOCK_MODEL_ID
            ai_called = False
            external_tx = False
            file_prov: SynthesisProvenance = "mock_simulated"
        else:
            if not isinstance(active_provider, GeminiProvider):
                raise ProviderConfigurationError("Unsupported AI provider configured for synthesis.")
            synth_provider = GeminiCodeSynthesisProvider(active_provider, settings)
            raw_payload, synthesis_ms = await synth_provider.generate_synthesis_payload(
                ir=design_ir,
                options=options,
            )
            synth_model = synth_provider.synthesis_model_name
            ai_called = True
            external_tx = True
            file_prov = "combined_analysis"

        traceability = _reconcile_traceability(
            payload=raw_payload,
            ir=design_ir,
            provenance=file_prov,
        )

        validated_files, validation_report = validate_generated_bundle(
            drafts=raw_payload.files,
            file_provenance=file_prov,
            ir=design_ir,
            settings=settings,
        )

        if not validation_report.passed:
            raise SynthesisValidationError(
                "Synthesized code bundle failed mandatory security or bundle validation.",
                report=validation_report,
            )

        quality_report = score_synthesized_bundle(
            files=validated_files,
            validation=validation_report,
            ir=design_ir,
            traceability=traceability,
        )

        legacy_spec = (
            _build_legacy_spec(
                ir=design_ir,
                files=validated_files,
                execution_mode=active_provider.execution_mode,
                model_used=synth_model,
                is_mock=is_mock,
            )
            if options.include_legacy_spec
            else None
        )

        total_ms = max(0, int(round((time.perf_counter() - started_total) * 1000.0)))
        summary = ServerAnalysisSummary(
            dominant_colors=visual_analysis.dominant_colors,
            contrast_pairs=visual_analysis.contrast_pairs,
            accessibility_score=visual_analysis.accessibility_score,
            auto_fixed_palette=visual_analysis.auto_fixed_palette,
            layout_regions=visual_analysis.layout_regions,
            recommendations=visual_analysis.recommendations,
            uncertain_findings=visual_analysis.uncertain_findings,
            visual_ai_called=visual_analysis.provider_metadata.ai_called,
            visual_model_used=visual_analysis.provider_metadata.model_used,
        )

        return CodeSynthesisResponse(
            request_options=options,
            analysis_summary=summary,
            design_spec_ir=design_ir,
            files=validated_files,
            validation=validation_report,
            quality=quality_report,
            traceability=traceability,
            assumptions=design_ir.assumptions,
            legacy_spec=legacy_spec,
            limitations=[
                "Generated artifacts are returned as inert text; tsc and browser execution were not run.",
                *quality_report.limitations,
            ],
            provider_metadata=SynthesisExecutionMetadata(
                execution_mode=active_provider.execution_mode,
                provider_name=active_provider.provider_name,
                model_used=synth_model,
                model_verified=False,
                prompt_version=SYNTHESIS_PROMPT_VERSION,
                ai_called=ai_called,
                deterministic_time_ms=visual_analysis.analysis_metadata.deterministic_time_ms,
                visual_ai_time_ms=visual_analysis.analysis_metadata.ai_time_ms,
                synthesis_time_ms=synthesis_ms,
                total_processing_time_ms=total_ms,
                external_transmission_occurred=external_tx,
                persisted=False,
            ),
            provenance_map={
                "dominant_colors": "mock_simulated" if is_mock else "computer_vision",
                "accessibility_constraints": "mock_simulated" if is_mock else "computer_vision",
                "design_spec_ir": design_ir.provenance,
                "generated_files": file_prov,
                "assumptions": "design_assumption",
                "user_requirements": "user_requirement",
            },
        )
    finally:
        guard.release()
