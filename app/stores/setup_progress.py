"""In-process setup-progress store.

SD-63 scope only: remember which guided-setup steps (SD-62's vocabulary —
connect tools, First Read, three changes, KPIs, monitoring) a company has
already finished, so leaving and returning to setup doesn't lose them.
Mirrors the SD-02 companies_store / SD-05 members_store pattern: a real
RLS-backed Postgres table lands with SD-04, same as those stores. Keyed by
company_id so each company's progress is isolated from every other
company's (row-level security, enforced here since there is no per-table
RLS policy yet).

SD-30 adds `monitoring_completed_at`: the moment this company finished the
MONITORING step — this codebase's own definition of "launch", already
established and shipped by SD-31a's churn-risk score. SD-63 recorded only
*whether* each step was finished; SD-30's launch-velocity metric is the
first to need *when*, so this stays scoped to the one step SD-31a already
treats as "live" rather than timestamping every step.
"""

from enum import Enum
from typing import Optional


class SetupStep(str, Enum):
    """The fixed step vocabulary SD-62's guided setup wizard walks
    through: connect tools, First Read, three changes, KPIs, monitoring."""

    CONNECT_TOOLS = "connect_tools"
    FIRST_READ = "first_read"
    THREE_CHANGES = "three_changes"
    KPIS = "kpis"
    MONITORING = "monitoring"


# Fixed, deterministic order steps are reported in — SetupStep's own
# declaration order, independent of the order a caller happens to PATCH
# them in.
STEP_ORDER: list[str] = [step.value for step in SetupStep]

# company_id -> {"steps": set of finished step values,
#                "monitoring_completed_at": ISO timestamp str or None}
setup_progress_store: dict[str, dict] = {}


def _company_row(company_id: str) -> dict:
    return setup_progress_store.setdefault(
        company_id, {"steps": set(), "monitoring_completed_at": None}
    )


def get_completed_steps(company_id: str) -> list[str]:
    """This company's finished steps, in SetupStep's fixed order."""
    finished = setup_progress_store.get(company_id, {}).get("steps", set())
    return [step for step in STEP_ORDER if step in finished]


def get_monitoring_completed_at(company_id: str) -> Optional[str]:
    """The ISO timestamp this company finished the MONITORING step, or
    None if it has not finished it yet — never a fabricated placeholder
    (code-quality.md: "a value that couldn't be computed shows as
    missing")."""
    return setup_progress_store.get(company_id, {}).get("monitoring_completed_at")


def mark_step_complete(company_id: str, step: str, completed_at: Optional[str] = None) -> list[str]:
    """Record one step as finished for this company. Idempotent — marking
    an already-finished step again is a no-op, not an error.

    When the step is MONITORING, also records the completion time (first
    time only — re-marking an already-finished MONITORING step never
    rewrites its original completion time, per code-quality.md's
    append-only-history rule)."""
    row = _company_row(company_id)
    row["steps"].add(step)
    if step == SetupStep.MONITORING.value and row["monitoring_completed_at"] is None:
        row["monitoring_completed_at"] = completed_at
    return get_completed_steps(company_id)
