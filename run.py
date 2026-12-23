from __future__ import annotations

import os

import uvicorn

from organiser.api import create_app

if __name__ == "__main__":
    host = os.environ.get("KEPT_HOST", "127.0.0.1")
    port = int(os.environ.get("KEPT_PORT", "8000"))
    uvicorn.run(create_app(), host=host, port=port, log_level="info")
