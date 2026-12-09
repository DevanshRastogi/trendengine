"""Instagram API with Instagram Login: publish reels, images and carousels; refresh tokens; read insights."""

from __future__ import annotations

import time
from typing import Callable

from ..core.config import Settings, secret
from ..core.http import Http, HttpError

GRAPH = "https://graph.instagram.com"
INSIGHT_METRICS = ["views", "reach", "saved", "shares", "likes", "comments"]


class InstagramNotConfigured(RuntimeError):
    pass


class PublishError(RuntimeError):
    pass


class Instagram:
    def __init__(self, http: Http, settings: Settings, sleep: Callable[[float], None] = time.sleep):
        self.http = http
        self.cfg = settings.publishing
        self.sleep = sleep

    @property
    def base(self) -> str:
        return f"{GRAPH}/{self.cfg.graph_version}"

    def _token(self) -> str:
        tok = secret("IG_ACCESS_TOKEN")
        if not tok:
            raise InstagramNotConfigured("IG_ACCESS_TOKEN not set")
        return tok

    def _user(self) -> str:
        return secret("IG_USER_ID") or "me"

    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token()}"}

    def me(self) -> dict:
        return self.http.get_json(f"{self.base}/me", params={"fields": "user_id,username,account_type"},
                                  headers=self._auth())

    def ping(self) -> str:
        me = self.me()
        return f"ok (@{me.get('username')}, {me.get('account_type', '?')}, user_id {me.get('user_id')})"

    # ---- publishing ----------------------------------------------------------------------
    def _container(self, **params: str) -> str:
        data = self.http.post_json(f"{self.base}/{self._user()}/media", data=params, headers=self._auth())
        return data["id"]

    def _wait(self, container_id: str) -> None:
        waited = 0.0
        while waited <= self.cfg.container_timeout_seconds:
            data = self.http.get_json(f"{self.base}/{container_id}", params={"fields": "status_code,status"},
                                      headers=self._auth())
            code = data.get("status_code")
            if code in ("FINISHED", "PUBLISHED"):
                return
            if code in ("ERROR", "EXPIRED"):
                raise PublishError(f"container {container_id} {code}: {data.get('status', '')}")
            self.sleep(self.cfg.container_poll_seconds)
            waited += self.cfg.container_poll_seconds
        raise PublishError(f"container {container_id} still processing after {self.cfg.container_timeout_seconds}s")

    def _publish(self, container_id: str) -> tuple[str, str]:
        data = self.http.post_json(f"{self.base}/{self._user()}/media_publish", data={"creation_id": container_id},
                                   headers=self._auth())
        media_id = data["id"]
        try:
            link = self.http.get_json(f"{self.base}/{media_id}", params={"fields": "permalink"},
                                      headers=self._auth()).get("permalink", "")
        except HttpError:
            link = ""
        return media_id, link

    def publish(self, fmt: str, media_urls: list[str], caption: str) -> tuple[str, str]:
        """Returns (media_id, permalink). Raises PublishError with a readable reason."""
        if not media_urls:
            raise PublishError("no Final media attached")
        fmt = (fmt or "Reel").lower()
        caption = caption[:2200]
        if fmt == "reel":
            cid = self._container(media_type="REELS", video_url=media_urls[0], caption=caption,
                                  share_to_feed="true")
        elif fmt == "image" or len(media_urls) == 1:
            cid = self._container(image_url=media_urls[0], caption=caption)
        else:
            if len(media_urls) > 10:
                raise PublishError("carousels take at most 10 items")
            children = []
            for url in media_urls:
                is_video = url.split("?")[0].lower().endswith((".mp4", ".mov"))
                params = {"is_carousel_item": "true",
                          **({"media_type": "VIDEO", "video_url": url} if is_video else {"image_url": url})}
                child = self._container(**params)
                self._wait(child)
                children.append(child)
            cid = self._container(media_type="CAROUSEL", children=",".join(children), caption=caption)
        self._wait(cid)
        return self._publish(cid)

    # ---- token + insights ------------------------------------------------------------------
    def refresh_token(self) -> str:
        data = self.http.get_json(f"{GRAPH}/refresh_access_token",
                                  params={"grant_type": "ig_refresh_token", "access_token": self._token()})
        return data["access_token"]

    def insights(self, media_id: str) -> dict[str, float]:
        out: dict[str, float] = {}
        # request metrics one by one: an unsupported metric fails the whole call
        for metric in INSIGHT_METRICS:
            try:
                data = self.http.get_json(f"{self.base}/{media_id}/insights", params={"metric": metric},
                                          headers=self._auth())
            except HttpError:
                continue
            for item in data.get("data", []):
                values = item.get("values") or [{}]
                out[item["name"]] = float(values[0].get("value", 0) or 0)
        # Notion column names
        rename = {"saved": "saves"}
        return {rename.get(k, k): v for k, v in out.items()}
