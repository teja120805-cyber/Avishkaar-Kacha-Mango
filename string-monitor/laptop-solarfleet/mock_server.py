"""
Stand-in SolarFleet receiver with its own page, for testing (or as a backup on demo day if
wiring edge_ingest.py into the real SolarFleet is not finished).

    pip install fastapi uvicorn
    python3 mock_server.py            -> http://localhost:8000/edge
"""
import os

import uvicorn
from fastapi import FastAPI
from fastapi.responses import FileResponse

from edge_ingest import router

app = FastAPI(title="SolarFleet edge receiver (stand-in)")
app.include_router(router)
HERE = os.path.dirname(os.path.abspath(__file__))


@app.get("/edge")
def edge_page():
    return FileResponse(os.path.join(HERE, "edge_page.html"))


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
