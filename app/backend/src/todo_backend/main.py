"""The FastAPI application and its health endpoints."""

import os
from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel


class Health(BaseModel):
    """Answer of a health check that passed."""

    status: Literal["ok"] = "ok"


class BuildStatus(BaseModel):
    """Identity of the running build."""

    commit: str


app = FastAPI(title="To-do API", version="0.1.0")


@app.get("/livez")
async def report_process_is_alive() -> Health:
    """Report that the process runs, without checking anything it depends on."""
    return Health()


@app.get("/readyz")
async def report_ready_for_requests() -> Health:
    """Report that the backend can handle requests."""
    # Check the database here once the backend has one.
    return Health()


@app.get("/status")
async def report_running_build() -> BuildStatus:
    """Report the commit that the running build was made from."""
    return BuildStatus(commit=os.environ.get("BUILD_COMMIT", "unknown"))
