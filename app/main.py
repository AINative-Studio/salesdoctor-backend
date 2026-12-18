from datetime import datetime, timezone

from fastapi import FastAPI

from app.routers.companies import router as companies_router
from app.routers.connections import router as connections_router
from app.routers.members import router as members_router

app = FastAPI(title="Sales Doctor")
app.include_router(companies_router)
app.include_router(connections_router)
app.include_router(members_router)


@app.get("/health")
async def health():
    return {
        "status": "healthy",
        "service": "Sales Doctor",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
