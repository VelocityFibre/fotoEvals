"""
DR Dashboard Server

Serves the DR Photo Verification Dashboard with:
- Static HTML/JS frontend
- REST API for sessions and photos
- WebSocket for real-time updates

Usage:
    python apps/dr-dashboard/server.py [--port 8080] [--host 0.0.0.0]

Endpoints:
    /                       - Dashboard UI
    /api/v1/dr-dashboard/*  - REST API
    /ws                     - WebSocket for real-time updates
"""

import os
import sys
import argparse
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root))

# Load environment variables from .env file
from dotenv import load_dotenv
load_dotenv(project_root / ".env")

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
import uvicorn
from loguru import logger

# Import the dashboard routes
from api.v1.dr_dashboard.routes import router as dr_dashboard_router

# Create app
app = FastAPI(
    title="DR Photo Verification Dashboard",
    description="Real-time monitoring for Telegram bot photo submissions",
    version="1.0.0",
)

# CORS middleware for development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount API routes
app.include_router(dr_dashboard_router, prefix="/api/v1")

# Static files directory
STATIC_DIR = Path(__file__).parent


@app.get("/", response_class=HTMLResponse)
async def serve_dashboard():
    """Serve the dashboard HTML."""
    index_path = STATIC_DIR / "index.html"
    if index_path.exists():
        return FileResponse(index_path)
    return HTMLResponse("<h1>Dashboard not found</h1>", status_code=404)


@app.get("/app-download", response_class=HTMLResponse)
async def serve_download_page():
    """Serve the APK download page."""
    download_path = STATIC_DIR / "download.html"
    if download_path.exists():
        return FileResponse(download_path)
    return HTMLResponse("<h1>Download page not found</h1>", status_code=404)


@app.get("/apk/{filename}")
async def serve_apk(filename: str):
    """Serve APK files with proper MIME type."""
    apk_path = STATIC_DIR / "apk" / filename
    if apk_path.exists() and filename.endswith('.apk'):
        return FileResponse(
            apk_path,
            media_type="application/vnd.android.package-archive",
            filename=filename
        )
    return HTMLResponse("<h1>APK not found</h1>", status_code=404)


@app.get("/api/v1/app-versions")
async def get_app_versions():
    """Return available app versions."""
    import json
    versions_path = STATIC_DIR / "apk" / "versions.json"
    if versions_path.exists():
        with open(versions_path) as f:
            return json.load(f)
    # Default fallback
    return {
        "versions": [
            {
                "version": "1.0.0",
                "date": "2025-12-16",
                "size": "15.2 MB",
                "filename": "veloqa-v1.0.0.apk",
                "latest": True
            }
        ]
    }


@app.get("/health")
async def health_check():
    """Health check endpoint."""
    return {"status": "healthy", "service": "dr-dashboard"}


def main():
    parser = argparse.ArgumentParser(description="DR Dashboard Server")
    parser.add_argument("--port", type=int, default=8080, help="Port to run on")
    parser.add_argument("--host", type=str, default="0.0.0.0", help="Host to bind to")
    parser.add_argument("--reload", action="store_true", help="Enable auto-reload")
    args = parser.parse_args()

    logger.info(f"Starting DR Dashboard on http://{args.host}:{args.port}")
    logger.info(f"Dashboard UI: http://localhost:{args.port}/")
    logger.info(f"API Docs: http://localhost:{args.port}/docs")

    uvicorn.run(
        "apps.dr-dashboard.server:app" if args.reload else app,
        host=args.host,
        port=args.port,
        reload=args.reload,
    )


if __name__ == "__main__":
    main()
