"""Optional Telegram & Discord Webhook Notification Dispatcher for Signals & $10K Bot Events."""

from __future__ import annotations

import json
import logging
import os
import threading
import urllib.request
from typing import Any, Dict, Tuple

from .database import get_settings

logger = logging.getLogger(__name__)


def _post_json(url: str, payload: Dict[str, Any], timeout: float = 6.0) -> Tuple[bool, str]:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "application/json", "User-Agent": "EarningsEdge-Alerts/1.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 300, f"HTTP {resp.status}"
    except Exception as exc:
        logger.debug("Webhook alert delivery failed: %s", exc)
        return False, str(exc)


def _resolve_channels() -> Dict[str, str]:
    try:
        st = get_settings()
    except Exception:
        st = {}
    tg_token = (os.environ.get("TELEGRAM_BOT_TOKEN") or st.get("telegram_bot_token") or "").strip()
    tg_chat = (os.environ.get("TELEGRAM_CHAT_ID") or st.get("telegram_chat_id") or "").strip()
    discord_url = (os.environ.get("DISCORD_WEBHOOK_URL") or st.get("discord_webhook_url") or "").strip()
    enabled = bool(st.get("alerts_enabled", False) or tg_token or discord_url)
    return {
        "enabled": "1" if enabled else "",
        "tg_token": tg_token,
        "tg_chat": tg_chat,
        "discord_url": discord_url,
    }


def send_push_alert(title: str, body: str, force: bool = False) -> Dict[str, Any]:
    """Send non-blocking alert to configured Telegram/Discord channels when enabled."""
    cfg = _resolve_channels()
    if not force and not cfg["enabled"]:
        return {"sent": False, "reason": "Alerts not configured"}

    has_tg = bool(cfg["tg_token"] and cfg["tg_chat"])
    has_dc = bool(cfg["discord_url"])
    if not has_tg and not has_dc:
        return {"sent": False, "reason": "No Telegram or Discord credentials configured"}

    text_msg = f"*{title}*\n{body}".strip()
    results: Dict[str, Any] = {"sent": True, "channels": []}

    def _dispatch() -> None:
        if has_tg:
            tg_url = f"https://api.telegram.org/bot{cfg['tg_token']}/sendMessage"
            _post_json(tg_url, {"chat_id": cfg["tg_chat"], "text": f"{title}\n\n{body}", "disable_web_page_preview": True})
        if has_dc:
            _post_json(cfg["discord_url"], {"content": f"**{title}**\n{body}"})

    if force:
        if has_tg:
            ok, msg = _post_json(
                f"https://api.telegram.org/bot{cfg['tg_token']}/sendMessage",
                {"chat_id": cfg["tg_chat"], "text": f"{title}\n\n{body}", "disable_web_page_preview": True},
            )
            results["channels"].append({"telegram": ok, "detail": msg})
        if has_dc:
            ok, msg = _post_json(cfg["discord_url"], {"content": f"**{title}**\n{body}"})
            results["channels"].append({"discord": ok, "detail": msg})
        return results

    threading.Thread(target=_dispatch, name="PushAlertThread", daemon=True).start()
    results["queued"] = True
    return results
