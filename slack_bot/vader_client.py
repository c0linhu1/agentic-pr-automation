"""The Slack bot's only way to reach Vader: its HTTP API on localhost.
The bot has no GitHub token and no model server address; everything goes through Vader."""
import httpx


class VaderUnavailable(Exception):
    """Vader isn't running or can't be reached."""


class VaderError(Exception):
    """Vader refused the request; the message is safe to show to the user."""


class VaderClient:
    def __init__(self, url: str, api_key: str):
        # 60s: /reviews/pr waits while Vader fetches the PR from GitHub.
        self._http = httpx.Client(base_url=url.rstrip("/"), headers={"X-Vader-Key": api_key}, timeout=60)

    def _call(self, method: str, path: str, **kwargs) -> dict:
        try:
            r = self._http.request(method, path, **kwargs)
        except httpx.TransportError as e:
            raise VaderUnavailable(str(e)) from None
        try:
            body = r.json()
        except ValueError:
            body = None
        if r.status_code >= 400:
            raise VaderError(str(body.get("detail", r.text) if isinstance(body, dict) else r.text))
        if not isinstance(body, dict):  # anything the bot can't read is an error it can show, not a crash
            raise VaderError(f"Vader sent a reply the bot can't read (HTTP {r.status_code})")
        return body

    def status(self) -> dict:
        return self._call("GET", "/status")

    def control(self, action: str) -> dict:
        return self._call("POST", "/control", json={"action": action})

    def automation(self, enabled: bool) -> dict:
        return self._call("POST", "/automation", json={"enabled": enabled})

    def models(self) -> dict:
        return self._call("GET", "/models")

    def switch_model(self, name: str) -> dict:
        return self._call("POST", "/model", json={"name": name})

    def submit(self, text: str, validators: list[str] | None, reply_to: dict) -> dict:
        return self._call("POST", "/reviews", json={"text": text, "validators": validators, "reply_to": reply_to})

    def submit_pr(self, ref: str, validators: list[str] | None, reply_to: dict, dry: bool = False) -> dict:
        return self._call("POST", "/reviews/pr",
                          json={"ref": ref, "validators": validators, "reply_to": reply_to, "dry": dry})

    def ask_pr(self, ref: str, question: str, reply_to: dict) -> dict:
        return self._call("POST", "/questions/pr", json={"ref": ref, "question": question, "reply_to": reply_to})

    def cancel(self, target: str, by: str) -> dict:
        return self._call("POST", "/reviews/cancel", json={"target": target, "by": by})

    def recent(self, ref: str = "", limit: int = 5) -> dict:
        return self._call("GET", "/recent", params={"ref": ref, "limit": limit})

    def merge(self, ref: str, by: str, confirm: str | None = None) -> dict:
        return self._call("POST", "/merge", json={"ref": ref, "by": by, "confirm": confirm})

    def set_reply_to(self, review_id: str, reply_to: dict) -> None:
        self._call("POST", f"/reviews/{review_id}/reply-to", json={"reply_to": reply_to})

    def events(self, since: int) -> dict:
        return self._call("GET", "/events", params={"since": since})
