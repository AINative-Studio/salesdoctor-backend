"""In-process setup-progress store.

SD-63 scope only: remember which guided-setup steps (SD-62's vocabulary —
connect tools, First Read, three changes, KPIs, monitoring) a company has
already finished, so leaving and returning to setup doesn't lose them.
Mirrors the SD-02 companies_store / SD-05 members_store pattern: a real
RLS-backed Postgres table lands with SD-04, same as those stores. Keyed by
company_id so each company's progress is isolated from every other
company's (row-level security, enforced here since there is no per-table
RLS policy yet).
"""

from enum import Enum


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

# company_id -> set of finished step values
setup_progress_store: dict[str, set[str]] = {}


def get_completed_steps(company_id: str) -> list[str]:
    """This company's finished steps, in SetupStep's fixed order."""
    finished = setup_progress_store.get(company_id, set())
    return [step for step in STEP_ORDER if step in finished]


def mark_step_complete(company_id: str, step: str) -> list[str]:
    """Record one step as finished for this company. Idempotent — marking
    an already-finished step again is a no-op, not an error."""
    setup_progress_store.setdefault(company_id, set()).add(step)
    return get_completed_steps(company_id)
