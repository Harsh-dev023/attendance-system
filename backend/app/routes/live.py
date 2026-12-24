import asyncio

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..config import get_settings
from ..database import SessionLocal
from ..security import allowed_group_ids, user_from_token
from ..services.live import broadcaster

router = APIRouter()


@router.websocket("/ws/live")
async def live(ws: WebSocket):
    """The first message must be {"token": "<access token>"}; the server then pushes events."""
    await ws.accept()
    try:
        first = await asyncio.wait_for(ws.receive_json(), timeout=10)
    except Exception:
        await ws.close(code=4401)
        return
    token = str(first.get("token", "")) if isinstance(first, dict) else ""
    with SessionLocal() as db:
        user = user_from_token(db, token, "access", get_settings())
        ok = user is not None and user.role in ("admin", "teacher", "viewer")
        groups = allowed_group_ids(user) if ok else None
    if not ok:
        await ws.close(code=4401)
        return
    broadcaster.add(ws, groups)
    try:
        await ws.send_json({"type": "ready"})
        while True:
            await ws.receive_text()  # keep-alive pings from the client
    except WebSocketDisconnect:
        pass
    finally:
        broadcaster.discard(ws)
