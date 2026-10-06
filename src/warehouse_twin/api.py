"""HTTP interface for grounded warehouse what-if analysis."""

import httpx
from fastapi import FastAPI, HTTPException
from pydantic import ValidationError

from warehouse_twin.agent import WhatIfRequest, WhatIfResponse, analyze_what_if
from warehouse_twin.config import BASELINE, Scenario
from warehouse_twin.profile import load_profile
from warehouse_twin.simulator import simulate

app = FastAPI(title="Warehouse Fulfillment Digital Twin", version="0.1.0")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/baseline", response_model=Scenario)
def baseline() -> Scenario:
    return BASELINE


@app.post("/simulate")
def run_simulation(scenario: Scenario) -> dict[str, float | int | str]:
    return simulate(scenario, load_profile()).as_dict()


@app.post("/what-if", response_model=WhatIfResponse)
def what_if(request: WhatIfRequest) -> WhatIfResponse:
    try:
        return analyze_what_if(request)
    except (ValueError, ValidationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (RuntimeError, KeyError, httpx.HTTPError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
