"""SD-73/SD-74: direct unit coverage for app/stores/report_edits.py's
internal placeholder-locking helpers (`_format_value`, `_resolve_token`,
`_render`).

tests/test_report_edits.py and tests/test_report_edit_conversation.py
already cover the end-to-end HTTP flow (POST .../edits) with the model
stubbed through chat_completions. Several of this module's own branches
are only reachable from specific model-reply shapes or specific stored
figure values that none of those HTTP-level tests happen to construct --
this file exercises those branches directly against the real functions,
same scope note as test_speed_to_lead.py's split between the pure
calculation engine and its HTTP wrapper.
"""
from datetime import date, datetime, timezone

import pytest

from app.stores.report_edits import _format_value, _render, _resolve_token
from app.stores.kpi_history import kpi_history_store, record_reading
from app.stores.reports import Report, ReportFigure


def setup_function():
    kpi_history_store.clear()


def teardown_function():
    kpi_history_store.clear()


def _report(company_id: str, report_id: str, figures: list[ReportFigure]) -> Report:
    return Report(
        id=report_id,
        company_id=company_id,
        period="2026-12",
        created_at=datetime.now(timezone.utc),
        figures=figures,
    )


# --- _format_value ----------------------------------------------------


def test_format_value_renders_a_fractional_value_with_its_decimal():
    """Integer-valued figures (12000.0) are rendered as plain
    thousands-grouped integers elsewhere in the suite; a genuinely
    fractional value (e.g. a 5.5-month runway) must keep its decimal
    rather than being truncated."""
    assert _format_value(12_000.5) == "12,000.5"


def test_format_value_renders_a_whole_value_without_a_decimal_point():
    assert _format_value(12_000.0) == "12,000"


# --- _resolve_token -----------------------------------------------------


def test_resolve_token_returns_none_for_a_previous_value_whose_kpi_is_unknown():
    """A `{{figure:<kpi>:previous}}` token naming a kpi that isn't even
    on the report at all must resolve to None (an "unknown placeholder"
    for the caller to refuse), not a KeyError or a fabricated value."""
    report = _report(
        "company-a", "report-1", [ReportFigure(label="MRR", kpi="mrr", value=12_000.0)]
    )

    result = _resolve_token(report, "nrr:previous")

    assert result is None


def test_resolve_token_returns_none_when_there_is_no_previous_reading():
    """A kpi that IS on the report but has fewer than two recorded
    readings has no "previous" value to compare against -- resolving its
    `:previous` token must return None, not a fabricated number."""
    record_reading("company-a", "mrr", date(2026, 12, 1), 12_000.0)
    report = _report(
        "company-a", "report-1", [ReportFigure(label="MRR", kpi="mrr", value=12_000.0)]
    )

    result = _resolve_token(report, "mrr:previous")

    assert result is None


def test_resolve_token_returns_none_for_a_figure_with_no_saved_value():
    """A current-period token for a kpi whose figure.value is None (a
    gap -- SD-72's existing 'missing' convention) must resolve to None,
    never a fabricated 0."""
    report = _report(
        "company-a", "report-1", [ReportFigure(label="NRR", kpi="nrr", value=None)]
    )

    result = _resolve_token(report, "nrr")

    assert result is None


def test_resolve_token_returns_none_for_a_token_naming_an_unknown_figure():
    report = _report(
        "company-a", "report-1", [ReportFigure(label="MRR", kpi="mrr", value=12_000.0)]
    )

    result = _resolve_token(report, "does-not-exist")

    assert result is None


# --- _render --------------------------------------------------------------


def test_render_raises_when_a_locked_value_is_available_but_no_placeholder_used():
    """AC's structural enforcement: a model reply that drops every
    placeholder in favor of free-typed prose (or a free-typed number)
    must be refused, even if the free text happens to contain no digits
    at all -- the reply must actively use at least one locked token for
    any figure that has a real value."""
    report = _report(
        "company-a", "report-1", [ReportFigure(label="MRR", kpi="mrr", value=12_000.0)]
    )

    with pytest.raises(ValueError, match="used no locked figure placeholder"):
        _render(report, "Revenue grew steadily this month with strong momentum.")


def test_render_raises_when_the_reply_references_an_unknown_placeholder():
    """A model reply that invents a placeholder token for a figure that
    doesn't actually exist on this report must be refused rather than
    silently dropped or rendered as a blank."""
    report = _report(
        "company-a", "report-1", [ReportFigure(label="MRR", kpi="mrr", value=12_000.0)]
    )

    with pytest.raises(ValueError, match="unknown figure placeholder"):
        _render(report, "Revenue was {{figure:does_not_exist}} this month.")


def test_render_raises_when_a_bare_number_survives_outside_any_placeholder():
    """Even when the reply DOES use a real, valid placeholder, any extra
    bare digit sequence left over outside of it (e.g. a model retyping
    the number again elsewhere in the sentence) must still be refused --
    structural enforcement, not merely 'at least one placeholder was
    used'."""
    report = _report(
        "company-a", "report-1", [ReportFigure(label="MRR", kpi="mrr", value=12_000.0)]
    )

    with pytest.raises(ValueError, match="number outside of a locked figure placeholder"):
        _render(
            report,
            "Revenue hit {{figure:mrr}} this month, roughly $12,000 in total.",
        )
