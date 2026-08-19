#!/usr/bin/env python3
"""Local backend: search official JustWatch listings. No user API key."""
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent
JW = "https://apis.justwatch.com/graphql"
IMG = "https://images.justwatch.com"
SITE = "https://www.justwatch.com"
PORT = int(os.environ.get("PORT", "8787"))

QUERY = """
query GetSearchTitles(
  $searchTitlesFilter: TitleFilter!,
  $country: Country!,
  $language: Language!,
  $first: Int!,
  $formatPoster: ImageFormat,
  $formatOfferIcon: ImageFormat,
  $profile: PosterProfile,
  $filter: OfferFilter!
) {
  popularTitles(
    country: $country
    filter: $searchTitlesFilter
    first: $first
    sortBy: POPULAR
    sortRandomSeed: 0
  ) {
    edges { node {
      id objectId objectType
      content(country: $country, language: $language) {
        title fullPath originalReleaseYear originalReleaseDate runtime shortDescription
        genres { shortName }
        posterUrl(profile: $profile, format: $formatPoster)
      }
      offers(country: $country, platform: WEB, filter: $filter) {
        monetizationType presentationType standardWebURL
        retailPrice(language: $language) retailPriceValue currency
        package { id packageId clearName technicalName icon(profile: S100, format: $formatOfferIcon) }
      }
    } }
  }
}
"""

GROUP = {
    "FREE": "Free",
    "ADS": "Free with ads",
    "FLATRATE": "Subscription",
    "FLATRATE_AND_BUY": "Subscription",
    "CINEMA": "Cinema",
    "RENT": "Rent",
    "BUY": "Buy",
}


def jw_search(title, country, count=16):
    body = {
        "operationName": "GetSearchTitles",
        "variables": {
            "first": count,
            "searchTitlesFilter": {"searchQuery": title, "objectTypes": ["MOVIE"]},
            "language": "en",
            "country": country.upper(),
            "formatPoster": "JPG",
            "formatOfferIcon": "PNG",
            "profile": "S718",
            "filter": {"bestOnly": True},
        },
        "query": QUERY,
    }
    req = Request(
        JW,
        data=json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            "User-Agent": "WhereToWatch/1.0",
            "Referer": "https://www.justwatch.com/",
        },
        method="POST",
    )
    with urlopen(req, timeout=25) as r:
        return json.loads(r.read().decode())


def parse_movies(raw):
    edges = (((raw.get("data") or {}).get("popularTitles") or {}).get("edges")) or []
    out = []
    for edge in edges:
        node = edge.get("node") or {}
        content = node.get("content") or {}
        poster = content.get("posterUrl")
        offers = []
        seen = set()
        for o in node.get("offers") or []:
            pkg = o.get("package") or {}
            name = pkg.get("clearName") or ""
            kind = o.get("monetizationType") or ""
            key = (name, kind)
            if not name or key in seen:
                continue
            seen.add(key)
            icon = pkg.get("icon")
            offers.append(
                {
                    "name": name,
                    "type": kind,
                    "group": GROUP.get(kind, kind.title() or "Other"),
                    "url": o.get("standardWebURL") or (SITE + (content.get("fullPath") or "")),
                    "price": o.get("retailPrice"),
                    "icon": (IMG + icon) if icon else "",
                }
            )
        out.append(
            {
                "id": node.get("id") or str(node.get("objectId") or ""),
                "title": content.get("title") or "",
                "year": content.get("originalReleaseYear"),
                "runtime": content.get("runtime"),
                "overview": content.get("shortDescription") or "",
                "genres": [g.get("shortName") for g in (content.get("genres") or []) if g],
                "poster": (IMG + poster) if poster else "",
                "page": SITE + (content.get("fullPath") or ""),
                "offers": offers,
            }
        )
    return out


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        print("[%s] %s" % (self.log_date_time_string(), format % args))

    def _cors(self, code=200, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def do_OPTIONS(self):
        self._cors()

    def do_GET(self):
        u = urlparse(self.path)
        qs = parse_qs(u.query)
        if u.path in ("/", "/index.html"):
            data = (ROOT / "index.html").read_bytes()
            self._cors(200, "text/html; charset=utf-8")
            self.wfile.write(data)
            return
        if u.path == "/api/health":
            self._cors()
            self.wfile.write(b'{"ok":true}')
            return
        if u.path in ("/api/search", "/api/trending"):
            q = (qs.get("q") or qs.get("query") or [""])[0].strip()
            region = ((qs.get("region") or ["US"])[0] or "US").upper()[:2]
            try:
                movies = parse_movies(jw_search(q, region, 16 if q else 20))
            except HTTPError as e:
                self._cors(502)
                self.wfile.write(json.dumps({"error": "JustWatch HTTP %s" % e.code}).encode())
                return
            except (URLError, TimeoutError, ValueError, KeyError) as e:
                self._cors(502)
                self.wfile.write(json.dumps({"error": str(e)}).encode())
                return
            self._cors()
            self.wfile.write(json.dumps({"results": movies, "region": region}).encode())
            return
        self._cors(404)
        self.wfile.write(b'{"error":"not found"}')


if __name__ == "__main__":
    httpd = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    print("Where to Watch API http://127.0.0.1:%s" % PORT)
    httpd.serve_forever()
