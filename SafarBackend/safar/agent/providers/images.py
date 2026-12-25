"""Image providers: Unsplash -> Pexels -> Wikipedia summary -> Wikimedia Commons -> local SVG."""

import os
from urllib.parse import quote

from .base import ServiceProvider, fetch_json, make_provenance
from .geo import DEFAULT_IMAGE, safe_image_url


class UnsplashImageProvider(ServiceProvider):
    def __init__(self) -> None:
        super().__init__(
            name="unsplash",
            label="Unsplash Photos",
            capability="images",
            tier="live_priced",
            priority=10,
            required_env=("UNSPLASH_ACCESS_KEY",),
            requires_live=True,
            timeout_s=5.0,
        )

    async def query(self, *, place: str, count: int = 5, **_) -> dict | None:
        key = os.getenv("UNSPLASH_ACCESS_KEY", "").strip()
        data = await fetch_json(
            "https://api.unsplash.com/search/photos",
            params={
                "query": f"{place} travel landscape",
                "per_page": count,
                "orientation": "landscape",
            },
            headers={"Authorization": f"Client-ID {key}"},
            http_timeout=self.timeout_s,
            ttl=21600,
        )
        urls: list[str] = []
        credits: list[str] = []
        for item in data.get("results", []):
            url = safe_image_url((item.get("urls") or {}).get("regular"))
            if not url:
                continue
            urls.append(url)
            author = str((item.get("user") or {}).get("name") or "").strip()
            if author and author not in credits:
                credits.append(author)
        if not urls:
            return None
        attribution = (
            f"Photos by {', '.join(credits[:3])} on Unsplash" if credits else "Photos via Unsplash"
        )
        return {
            "images": urls[:count],
            "source": self.label,
            "attribution": attribution,
            "confidence": "verified",
            "provenance": make_provenance(status="open", provider="Unsplash", source=attribution),
        }


class PexelsImageProvider(ServiceProvider):
    def __init__(self) -> None:
        super().__init__(
            name="pexels",
            label="Pexels Photos",
            capability="images",
            tier="live_priced",
            priority=20,
            required_env=("PEXELS_API_KEY",),
            requires_live=True,
            timeout_s=5.0,
        )

    async def query(self, *, place: str, count: int = 5, **_) -> dict | None:
        key = os.getenv("PEXELS_API_KEY", "").strip()
        data = await fetch_json(
            "https://api.pexels.com/v1/search",
            params={"query": f"{place} travel", "per_page": count, "orientation": "landscape"},
            headers={"Authorization": key},
            http_timeout=self.timeout_s,
            ttl=21600,
        )
        urls: list[str] = []
        credits: list[str] = []
        for item in data.get("photos", []):
            url = safe_image_url((item.get("src") or {}).get("large"))
            if not url:
                continue
            urls.append(url)
            author = str(item.get("photographer") or "").strip()
            if author and author not in credits:
                credits.append(author)
        if not urls:
            return None
        attribution = (
            f"Photos by {', '.join(credits[:3])} on Pexels" if credits else "Photos via Pexels"
        )
        return {
            "images": urls[:count],
            "source": self.label,
            "attribution": attribution,
            "confidence": "verified",
            "provenance": make_provenance(status="open", provider="Pexels", source=attribution),
        }


class WikipediaSummaryProvider(ServiceProvider):
    def __init__(self) -> None:
        super().__init__(
            name="wikipedia-summary",
            label="Wikipedia REST Summary",
            capability="images",
            tier="live_open",
            priority=30,
            requires_live=True,
            timeout_s=5.0,
        )

    async def _fetch_summary(self, title: str) -> dict | None:
        encoded = quote(title.strip().replace(" ", "_"))
        try:
            data = await fetch_json(
                f"https://en.wikipedia.org/api/rest_v1/page/summary/{encoded}",
                http_timeout=self.timeout_s,
                ttl=86400,
            )
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    async def query(self, *, place: str, region: str = "", country: str = "", **_) -> dict | None:
        candidates = [place]
        if region and region.lower() != place.lower():
            candidates.append(f"{place}, {region}")
        if country and country.lower() not in (place.lower(), region.lower()):
            candidates.append(f"{place}, {country}")

        data = None
        for candidate in candidates:
            attempt = await self._fetch_summary(candidate)
            if not attempt:
                continue
            if attempt.get("type") == "disambiguation":
                continue
            data = attempt
            break
        if not data:
            return None

        urls = []
        for field in ("originalimage", "thumbnail"):
            url = safe_image_url((data.get(field) or {}).get("source"))
            if url and url not in urls:
                urls.append(url)
        summary = str(data.get("extract") or "").strip()
        if not urls and not summary:
            return None
        return {
            "images": urls,
            "summary": summary[:400],
            "source": self.label,
            "attribution": "Wikipedia / Wikimedia (CC BY-SA)" if urls else "Wikipedia summary",
            "confidence": "verified" if urls else "estimated",
            "provenance": make_provenance(
                status="open",
                provider="Wikipedia",
                source=self.label,
            ),
        }


class WikimediaCommonsImageProvider(ServiceProvider):
    def __init__(self) -> None:
        super().__init__(
            name="wikimedia-commons",
            label="Wikimedia Commons",
            capability="images",
            tier="live_open",
            priority=40,
            requires_live=True,
            timeout_s=6.0,
        )

    async def query(self, *, lat: float, lng: float, count: int = 5, **_) -> dict | None:
        data = await fetch_json(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "geosearch",
                "ggscoord": f"{lat}|{lng}",
                "ggsradius": 8000,
                "ggslimit": min(14, count * 3),
                "ggsnamespace": 6,
                "prop": "imageinfo",
                "iiprop": "url|size|mime",
                "iiurlwidth": 1280,
                "format": "json",
            },
            http_timeout=self.timeout_s,
            ttl=86400,
        )
        pages = (data.get("query") or {}).get("pages") or {}
        urls = []
        for page in pages.values():
            info = (page.get("imageinfo") or [{}])[0]
            mime = str(info.get("mime") or "")
            if not mime.startswith("image/jpeg") and not mime.startswith("image/png"):
                continue
            width, height = int(info.get("width") or 0), int(info.get("height") or 0)
            if width < 500 or height < 300:
                continue
            url = safe_image_url(info.get("thumburl") or info.get("url"))
            if url and url not in urls:
                urls.append(url)
            if len(urls) >= count:
                break
        if not urls:
            return None
        return {
            "images": urls,
            "source": self.label,
            "attribution": "Wikimedia Commons contributors",
            "confidence": "verified",
            "provenance": make_provenance(
                status="open",
                provider="Wikimedia Commons",
                source=self.label,
            ),
        }


class FallbackImageProvider(ServiceProvider):
    def __init__(self) -> None:
        super().__init__(
            name="default-artwork",
            label="Safar default artwork",
            capability="images",
            tier="estimated",
            priority=99,
            requires_live=False,
        )

    async def query(self, **_) -> dict:
        return {
            "images": [DEFAULT_IMAGE],
            "source": self.label,
            "attribution": "Safar fallback artwork",
            "confidence": "sample",
            "provenance": make_provenance(
                status="estimate",
                provider="Safar fallback",
                source=self.label,
                disclaimer="No live photo returned; showing default artwork.",
            ),
        }
