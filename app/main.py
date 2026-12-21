from datetime import datetime, timezone

from fastapi import FastAPI

# Imported for their @register_connector side effect — this is what puts
# each tool into app.connectors.registry.CONNECTOR_REGISTRY so the shared
# connections/sync endpoints can dispatch to it.
import app.connectors.attio  # noqa: F401 - SD-94: registers the "attio" connector
import app.connectors.clickup  # noqa: F401 - SD-64: registers the "clickup" connector
import app.connectors.fathom  # noqa: F401 - SD-95: registers the "fathom" connector
import app.connectors.gong  # noqa: F401 - SD-67: registers the "gong" connector
import app.connectors.hubspot  # noqa: F401
import app.connectors.intercom  # noqa: F401 - SD-92: registers the "intercom" connector
import app.connectors.linear  # noqa: F401 - SD-91: registers the "linear" connector
import app.connectors.mercury_connector  # noqa: F401 - SD-69a: registers the "mercury" connector
import app.connectors.quickbooks  # noqa: F401 - SD-68: registers the "quickbooks" connector
import app.connectors.zerobooks  # noqa: F401 - SD-86: registers the "zerobooks" connector
import app.connectors.pipedrive  # noqa: F401 - SD-93: registers the "pipedrive" connector
import app.connectors.salesforce  # noqa: F401 - SD-66: registers the "salesforce" connector
import app.connectors.serviceos  # noqa: F401 - SD-87: registers the "serviceos" connector
import app.connectors.slack  # noqa: F401 - SD-57: registers the "slack" connector
import app.connectors.stripe_connector  # noqa: F401 - SD-15: registers the "stripe" connector
import app.connectors.zendesk  # noqa: F401 - SD-65: registers the "zendesk" connector
import app.connectors.zero_invoice  # noqa: F401 - SD-96: registers the "zero_invoice" connector
import app.connectors.zeropipeline  # noqa: F401 - SD-85: registers the "zeropipeline" connector
from app.routers.accounts import router as accounts_router
from app.routers.agreed_changes import router as agreed_changes_router
from app.routers.alert_drafts import router as alert_drafts_router
from app.routers.alert_rules import router as alert_rules_router
from app.routers.alerts import router as alerts_router
from app.routers.build_log import router as build_log_router
from app.routers.business_hours import router as business_hours_router
from app.routers.churn_risk import router as churn_risk_router
from app.routers.cleaning_rules import router as cleaning_rules_router
from app.routers.coach_chat import router as coach_chat_router
from app.routers.coach_notes import router as coach_notes_router
from app.routers.commitments import router as commitments_router
from app.routers.companies import router as companies_router
from app.routers.connections import router as connections_router
from app.routers.engagement import router as engagement_router
from app.routers.enterprise_outliers import router as enterprise_outliers_router
from app.routers.first_read import router as first_read_router
from app.routers.headline_kpi_selection import router as headline_kpi_selection_router
from app.routers.help_offers import router as help_offers_router
from app.routers.help_requests import router as help_requests_router
from app.routers.investor_update import router as investor_update_router
from app.routers.investors import router as investors_router
from app.routers.kpi_changes import router as kpi_changes_router
from app.routers.kpi_goals import router as kpi_goals_router
from app.routers.kpi_trend import router as kpi_trend_router
from app.routers.kpis import router as kpis_router
from app.routers.launch_velocity import router as launch_velocity_router
from app.routers.ledger_kpis import router as ledger_kpis_router
from app.routers.mcp import router as mcp_router
from app.routers.members import router as members_router
from app.routers.metrics_funnel import router as metrics_funnel_router
from app.routers.metrics_retention import router as metrics_retention_router
from app.routers.moves import router as moves_router
from app.routers.oauth_connections import router as oauth_connections_router
from app.routers.portfolio import router as portfolio_router
from app.routers.report_edits import router as report_edits_router
from app.routers.report_recipients import router as report_recipients_router
from app.routers.report_template import router as report_template_router
from app.routers.reports import router as reports_router
from app.routers.setup_progress import router as setup_progress_router
from app.routers.showcase import router as showcase_router
from app.routers.slack_channels import router as slack_channels_router
from app.routers.speed_to_lead import router as speed_to_lead_router
from app.routers.weekly_report_imports import router as weekly_report_imports_router

app = FastAPI(title="Sales Doctor")
app.include_router(accounts_router)
app.include_router(agreed_changes_router)
app.include_router(alerts_router)
app.include_router(alert_drafts_router)
app.include_router(alert_rules_router)
app.include_router(companies_router)
app.include_router(build_log_router)
app.include_router(business_hours_router)
app.include_router(churn_risk_router)
app.include_router(cleaning_rules_router)
app.include_router(coach_chat_router)
app.include_router(coach_notes_router)
app.include_router(commitments_router)
app.include_router(connections_router)
app.include_router(engagement_router)
app.include_router(enterprise_outliers_router)
app.include_router(first_read_router)
app.include_router(headline_kpi_selection_router)
app.include_router(help_offers_router)
app.include_router(help_requests_router)
app.include_router(investor_update_router)
app.include_router(investors_router)
app.include_router(kpi_changes_router)
app.include_router(kpi_goals_router)
app.include_router(kpi_trend_router)
app.include_router(kpis_router)
app.include_router(launch_velocity_router)
app.include_router(ledger_kpis_router)
app.include_router(mcp_router)
app.include_router(members_router)
app.include_router(metrics_funnel_router)
app.include_router(metrics_retention_router)
app.include_router(moves_router)
app.include_router(oauth_connections_router)
app.include_router(portfolio_router)
app.include_router(report_edits_router)
app.include_router(report_recipients_router)
app.include_router(report_template_router)
app.include_router(reports_router)
app.include_router(setup_progress_router)
app.include_router(showcase_router)
app.include_router(slack_channels_router)
app.include_router(speed_to_lead_router)
app.include_router(weekly_report_imports_router)


@app.get("/health")
async def health():
    return {
        "status": "healthy",
        "service": "Sales Doctor",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
