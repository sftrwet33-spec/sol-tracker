"""
webhook_server.py — принимает POST от Helius, шлёт алерты в Telegram.
Запускай параллельно с bot.py:
    python bot.py &
    python webhook_server.py
"""

import os
import asyncio
import logging
import json
from aiohttp import web
from dotenv import load_dotenv

load_dotenv()

CHAT_ID       = int(os.getenv("CHAT_ID", "0"))
PORT          = int(os.getenv("PORT", "8080"))
SECRET        = os.getenv("WEBHOOK_SECRET", "")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ── Import bot helpers ─────────────────────────────────────────────────────────
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "bot"))
from bot import build_app, send_alert, get_wallets

# ── Global app instance ────────────────────────────────────────────────────────
_tg_app = None

async def get_tg_app():
    global _tg_app
    if _tg_app is None:
        _tg_app = build_app()
        await _tg_app.initialize()
    return _tg_app

# ══════════════════════════════════════════════════════════════════════════════
# Helius webhook endpoint
# ══════════════════════════════════════════════════════════════════════════════

async def handle_helius(request: web.Request) -> web.Response:
    # optional secret check
    if SECRET and request.headers.get("Authorization") != f"Bearer {SECRET}":
        return web.Response(status=401, text="Unauthorized")

    try:
        body = await request.json()
    except Exception:
        return web.Response(status=400, text="Bad JSON")

    logger.info("Received %d events from Helius", len(body))

    wallets = get_wallets()
    app     = await get_tg_app()

    # Helius sends a list of enhanced transactions
    for tx in body:
        involved = set()

        # collect all addresses mentioned in this tx
        for nt in (tx.get("nativeTransfers") or []):
            involved.add(nt.get("fromUserAccount", ""))
            involved.add(nt.get("toUserAccount",   ""))
        for tt in (tx.get("tokenTransfers") or []):
            involved.add(tt.get("fromUserAccount", ""))
            involved.add(tt.get("toUserAccount",   ""))
        if tx.get("feePayer"):
            involved.add(tx["feePayer"])

        # match against tracked wallets
        for key, w in wallets.items():
            if w["address"] in involved:
                asyncio.create_task(
                    send_alert(app, CHAT_ID, key, tx)
                )

    return web.Response(status=200, text="OK")

# ── Health check ───────────────────────────────────────────────────────────────

async def handle_health(request: web.Request) -> web.Response:
    wallets = get_wallets()
    return web.json_response({
        "status":  "ok",
        "wallets": len(wallets),
        "tracked": [w["address"] for w in wallets.values()],
    })

# ══════════════════════════════════════════════════════════════════════════════
# Main
# ══════════════════════════════════════════════════════════════════════════════

async def main():
    app = web.Application()
    app.router.add_post("/helius",  handle_helius)
    app.router.add_get("/health",   handle_health)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()

    logger.info("Webhook server started on port %d", PORT)
    await asyncio.Event().wait()   # run forever

if __name__ == "__main__":
    asyncio.run(main())
