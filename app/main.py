from datetime import datetime, timezone

from fastapi import FastAPI

app = FastAPI(title="Sales Doctor")


@app.get("/health")
async def health():
    return {
        "status": "healthy",
        "service": "Sales Doctor",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
