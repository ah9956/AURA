from fastapi import FastAPI

from backend.app.routers.simulation import router as simulation_router

app = FastAPI(title="AURA API", version="0.1.0")
app.include_router(simulation_router)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
