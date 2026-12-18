"""In-process company store.

SD-02 scope only: give a company its own ID, save its name, and record its
creator as owner. This is deliberately NOT the row-level-security-backed
Postgres table — per the gap analysis (docs/gap-analysis.md, SD-04 row and
the Sprint 1 sequencing note), RLS lands incrementally alongside each
company-scoped table's own story (SD-04), once a real dedicated-Postgres
schema exists for this service. Swapping this dict for the real table is
SD-04's job, not SD-02's.
"""

companies_store: dict[str, dict] = {}
