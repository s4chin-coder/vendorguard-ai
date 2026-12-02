"""LangGraph StateGraph compilation, conditional routing, and execution helper."""

from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from src.models.schemas import Decision, UploadedDocument, VendorSubmissionInput
from src.models.state import VendorOnboardingState
from src.workflow.nodes import WorkflowDependencies, build_nodes


def route_after_validation(state: VendorOnboardingState) -> str:
    """Proceed to PDF extraction if any uploaded document has a readable path."""
    docs = state.get("documents", [])
    has_pdf = any(
        bool(doc.storage_path)
        and doc.original_filename.lower().endswith(".pdf")
        and doc.byte_size > 0
        for doc in docs
    )
    return "extract_pdf_text" if has_pdf else "screen_internal_data"


def route_after_pdf(state: VendorOnboardingState) -> str:
    """Proceed to LLM extraction if at least one PDF yielded usable text."""
    pdf_texts = state.get("pdf_texts", {})
    has_usable = any(pt.usable for pt in pdf_texts.values())
    return "classify_and_extract_documents" if has_usable else "screen_internal_data"


def route_after_decision(state: VendorOnboardingState) -> str:
    """Route deterministically based on final DecisionResult."""
    decision = state.get("decision")
    if decision is None:
        return "prepare_correction"
    if decision.decision == Decision.APPROVED:
        return "register_vendor"
    if decision.decision == Decision.REJECTED:
        return "prepare_rejection"
    return "prepare_correction"


def build_workflow(deps: WorkflowDependencies) -> CompiledStateGraph[VendorOnboardingState, Any, Any, Any]:
    """Compile the VendorGuard AI onboarding StateGraph."""
    nodes = build_nodes(deps)
    graph = StateGraph(VendorOnboardingState)

    for name, fn in nodes.items():
        graph.add_node(name, fn)

    graph.add_edge(START, "initialize_run")
    graph.add_edge("initialize_run", "validate_submission")
    graph.add_conditional_edges(
        "validate_submission",
        route_after_validation,
        {
            "extract_pdf_text": "extract_pdf_text",
            "screen_internal_data": "screen_internal_data",
        },
    )
    graph.add_conditional_edges(
        "extract_pdf_text",
        route_after_pdf,
        {
            "classify_and_extract_documents": "classify_and_extract_documents",
            "screen_internal_data": "screen_internal_data",
        },
    )
    graph.add_edge("classify_and_extract_documents", "cross_verify")
    graph.add_edge("cross_verify", "screen_internal_data")
    graph.add_edge("screen_internal_data", "decide")
    graph.add_conditional_edges(
        "decide",
        route_after_decision,
        {
            "register_vendor": "register_vendor",
            "prepare_correction": "prepare_correction",
            "prepare_rejection": "prepare_rejection",
        },
    )
    graph.add_edge("register_vendor", "deliver_notification")
    graph.add_edge("prepare_correction", "deliver_notification")
    graph.add_edge("prepare_rejection", "deliver_notification")
    graph.add_edge("deliver_notification", "finalize_run")
    graph.add_edge("finalize_run", END)

    return graph.compile()


def run_onboarding(
    data: VendorSubmissionInput,
    documents: list[UploadedDocument],
    deps: WorkflowDependencies,
) -> VendorOnboardingState:
    """Execute one vendor onboarding workflow run end-to-end."""
    compiled = build_workflow(deps)
    run_id = uuid4()
    submission_id = uuid4()
    initial_state: VendorOnboardingState = {
        "run_id": run_id,
        "submission_id": submission_id,
        "correlation_id": str(run_id),
        "input": data,
        "documents": documents,
        "validation_issues": [],
        "pdf_texts": {},
        "extractions": [],
        "check_results": [],
        "screening_results": [],
        "decision": None,
        "vendor_id": None,
        "notification_ids": [],
        "warnings": [],
        "technical_errors": [],
        "started_at": datetime.now(UTC),
        "completed_at": None,
    }
    return compiled.invoke(initial_state)
