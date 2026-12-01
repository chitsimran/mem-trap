"""Run: uv run python -m infra.llm_proxy  (listens on 0.0.0.0:8787)."""
import os
from pathlib import Path

import uvicorn
from dotenv import load_dotenv

from .app import ProxySettings, create_app


def main() -> None:
    load_dotenv(Path(".env"))
    s = ProxySettings(
        gemini_api_key=os.environ.get("GEMINI_API_KEY", ""),
        rpm=float(os.environ.get("PROXY_RPM", "12")),
        rpd=int(os.environ.get("PROXY_RPD", "480")),
        models=(os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite"),),
    )
    if not s.gemini_api_key:
        print("WARNING: GEMINI_API_KEY not set in .env; only cache hits and ollama/* will work.")
    uvicorn.run(create_app(s), host="0.0.0.0", port=int(os.environ.get("PROXY_PORT", "8787")))


if __name__ == "__main__":
    main()
