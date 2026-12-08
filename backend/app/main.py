from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import migrate
from .config import CORS_ORIGINS, HTTPS, STATIC_DIR
from .db import Base, SessionLocal, engine
from .hub import hub
from .routers import admin, auth, dashboard, device, monitoring, security, ward
from .security import user_from_token

Base.metadata.create_all(engine)
migrate.run()

app = FastAPI(title="TrustICU", description="Research prototype. Not a medical device.")
app.add_middleware(
    CORSMiddleware, allow_origins=CORS_ORIGINS, allow_credentials=True, allow_methods=["*"], allow_headers=["*"]
)
app.include_router(auth.router)
app.include_router(ward.router)
app.include_router(dashboard.router)
app.include_router(admin.router)
app.include_router(monitoring.router)
app.include_router(device.router)
app.include_router(security.router)

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self' ws: wss:; "
    "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    """Browser-side protections: no framing (clickjacking), no MIME sniffing, a strict content policy,
    no caching of API answers that hold patient data, and HSTS when served over HTTPS."""
    response = await call_next(request)
    h = response.headers
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("X-Frame-Options", "DENY")
    h.setdefault("Referrer-Policy", "no-referrer")
    h.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    path = request.url.path
    if not path.startswith(("/docs", "/redoc")):
        h.setdefault("Content-Security-Policy", CSP)
    if path.startswith("/api/"):
        h.setdefault("Cache-Control", "no-store")
    if HTTPS:
        h.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return response


@app.get("/api/health")
def health():
    return {"ok": True}


@app.websocket("/ws")
async def live(ws: WebSocket, token: str):
    with SessionLocal() as db:
        user = user_from_token(token, db)
        hospital_id = user.hospital_id if user else None
    if hospital_id is None:
        await ws.close(code=4401)
        return
    await ws.accept()
    hub.add(hospital_id, ws)
    try:
        while True:
            await ws.receive_text()  # keep-alive pings from the browser
    except WebSocketDisconnect:
        pass
    finally:
        hub.remove(hospital_id, ws)


# Serve the built dashboard too, when it is there (the one-click Windows start uses this; in
# development Vite serves it, and in Docker nginx does).
if (STATIC_DIR / "index.html").exists():
    app.mount("/assets", StaticFiles(directory=STATIC_DIR / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def dashboard_page(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "Not found")
        file = (STATIC_DIR / path).resolve()
        if path and file.is_file() and file.is_relative_to(STATIC_DIR.resolve()):
            return FileResponse(file)
        return FileResponse(STATIC_DIR / "index.html")  # client-side routes
