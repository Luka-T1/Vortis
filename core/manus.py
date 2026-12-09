from __future__ import annotations

import threading
import time
from typing import Callable

from core import models

POLL = 4.0
LIMIT = 90 * 60.0
CARRY_ON = ("Carry on on your own without further questions. Pick sensible defaults and list them in "
            "the report.")


class ManusError(RuntimeError):
    pass


def config() -> dict:
    cfg = models.settings().get("manus") or {}
    return {"base_url": str(cfg.get("base_url") or models.DEFAULTS["manus"]["base_url"]).rstrip("/"),
            "api_key": str(cfg.get("api_key") or models.secret("MANUS_API_KEY")).strip(),
            "profile": str(cfg.get("profile") or "standard")}


class Manus:
    def __init__(self, key: str = "", base: str = "", profile: str = "", poll: float = POLL,
                 limit: float = LIMIT, http=None, sleep: Callable[[float], None] = time.sleep):
        cfg = config()
        self.key = key or cfg["api_key"]
        self.base = (base or cfg["base_url"]).rstrip("/")
        self.profile = profile if profile in ("lite", "standard", "max") else cfg["profile"]
        self.poll = poll
        self.limit = limit
        self._http = http
        self._sleep = sleep

    def client(self):
        if self._http is None:
            import httpx

            self._http = httpx.Client(timeout=30)
        return self._http

    def call(self, method: str, query: dict | None = None, body: dict | None = None) -> dict:
        headers = {"x-manus-api-key": self.key}
        url = f"{self.base}/{method}"
        if body is not None:
            r = self.client().post(url, headers={**headers, "content-type": "application/json"}, json=body)
        else:
            r = self.client().get(url, headers=headers, params=query or {})
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code >= 400 or (isinstance(data, dict) and data.get("ok") is False):
            err = (data.get("error") or {}).get("message") if isinstance(data, dict) else ""
            raise ManusError(f"Manus {method}: {err or f'HTTP {r.status_code}'}")
        return data if isinstance(data, dict) else {}

    def run(self, prompt: str, title: str = "", on_event: Callable[[str, str], None] | None = None,
            cancel: threading.Event | None = None) -> dict:
        if not self.key:
            raise ManusError("no Manus key: add MANUS_API_KEY to ~/.vortis/cloud-keys.env")
        note = on_event or (lambda kind, text: None)
        with models.TRACKER.run("manus", self.profile, (title or prompt)[:40]):
            started = self.call("task.create", body={
                "message": {"content": [{"type": "text", "text": prompt}]},
                "agent_profile": self.profile, "interactive_mode": False,
                "title": (title or prompt.split("\n")[0])[:80]})
            task_id = str(started.get("task_id") or "")
            if not task_id:
                raise ManusError("Manus did not return a task id")
            url = str(started.get("task_url") or "")
            note("started", url or task_id)
            return self._follow(task_id, url, note, cancel)

    def _follow(self, task_id: str, url: str, note, cancel) -> dict:
        began = time.monotonic()
        seen: set[str] = set()
        last_id = ""
        text = ""
        status = ""
        nudged = False
        while time.monotonic() - began < self.limit:
            if cancel is not None and cancel.is_set():
                self.stop(task_id)
                raise ManusError("cancelled")
            cursor = ""
            waiting = {}
            while True:
                query = {"task_id": task_id, "order": "asc", "limit": "200", "verbose": "true"}
                if cursor:
                    query["cursor"] = cursor
                elif last_id:
                    query["start_event_id"] = last_id
                page = self.call("task.listMessages", query=query)
                for msg in page.get("messages") or []:
                    mid = str(msg.get("id") or "")
                    if mid in seen:
                        continue
                    seen.add(mid)
                    last_id = mid or last_id
                    kind = msg.get("type")
                    if kind == "status_update":
                        upd = msg.get("status_update") or {}
                        status = upd.get("agent_status") or status
                        detail = upd.get("status_detail") or {}
                        waiting = {"type": detail.get("waiting_for_event_type") or "",
                                   "text": detail.get("waiting_description") or ""} if status == "waiting" else {}
                    elif kind == "assistant_message":
                        content = (msg.get("assistant_message") or {}).get("content") or ""
                        if content:
                            text = content
                            note("progress", content[:200])
                    elif kind == "error_message":
                        raise ManusError("Manus: " + str((msg.get("error_message") or {}).get("content") or "error"))
                cursor = str(page.get("next_cursor") or "") if page.get("has_more") else ""
                if not cursor:
                    break
            if status == "stopped":
                return {"text": text, "url": url, "task_id": task_id}
            if status == "error":
                raise ManusError(text or "Manus reported an error")
            if status == "waiting":
                question = not waiting.get("type") or "askuser" in waiting["type"].lower()
                if not question:
                    raise ManusError(f"Manus waits for an approval in its app: {waiting.get('text') or waiting['type']}")
                if nudged:
                    raise ManusError(f"Manus asks: {waiting.get('text') or text}")
                nudged = True
                self.call("task.sendMessage", body={"task_id": task_id,
                                                    "message": {"content": [{"type": "text", "text": CARRY_ON}]}})
                status = "running"
            self._sleep(self.poll)
        self.stop(task_id)
        raise ManusError("Manus took longer than the limit")

    def stop(self, task_id: str) -> None:
        try:
            self.call("task.stop", body={"task_id": task_id})
        except Exception:
            pass
