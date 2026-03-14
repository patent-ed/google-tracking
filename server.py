from __future__ import annotations

import json
import os
import re
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
from flask import Flask, jsonify, render_template, request
from google.analytics.data_v1beta import BetaAnalyticsDataClient
from google.analytics.data_v1beta.types import DateRange, Dimension, Metric, RunRealtimeReportRequest, RunReportRequest

BASE_DIR = Path(__file__).resolve().parent
SITES_FILE = BASE_DIR / "config" / "sites.json"
DEFAULT_CREDENTIALS_FILE = BASE_DIR / "credentials.json"

# Allow an explicit env var, otherwise default to local credentials.json.
os.environ.setdefault("GOOGLE_APPLICATION_CREDENTIALS", str(DEFAULT_CREDENTIALS_FILE))

app = Flask(__name__)

ORGANIC_CACHE_TTL_SECONDS = 15 * 60
ROBOTS_CACHE_TTL_SECONDS = 60 * 60

organic_cache: dict[str, tuple[float, dict[str, Any]]] = {}
robots_cache: dict[str, tuple[float, dict[str, Any]]] = {}


def ga4_reports_url(property_id: str) -> str:
    return f"https://analytics.google.com/analytics/web/#/p{property_id}/reports/intelligenthome"


def ga4_realtime_url(property_id: str, account_id: str = "", override_url: str = "") -> str:
    if override_url:
        return override_url
    if account_id:
        return f"https://analytics.google.com/analytics/web/#/a{account_id}p{property_id}/realtime/overview?params=_u..nav%3Dmaui"
    return f"https://analytics.google.com/analytics/web/#/p{property_id}/reports/realtimeoverview"


def normalize_domain(value: str) -> str:
    text = str(value).strip().lower()
    if not text:
        return ""
    if "://" not in text:
        text = f"https://{text}"
    parsed = urlparse(text)
    host = parsed.netloc or parsed.path
    return host.split("/")[0].strip()


def infer_domain(site_name: str, site_info: dict[str, str]) -> str:
    explicit = site_info.get("domain", "")
    if explicit:
        return normalize_domain(explicit)
    candidate = normalize_domain(site_name)
    if re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", candidate):
        return candidate
    return ""


def get_cached(cache: dict[str, tuple[float, dict[str, Any]]], key: str, ttl: int) -> dict[str, Any] | None:
    item = cache.get(key)
    if not item:
        return None
    expires_at, payload = item
    if expires_at <= time.time():
        cache.pop(key, None)
        return None
    return payload


def put_cached(cache: dict[str, tuple[float, dict[str, Any]]], key: str, ttl: int, payload: dict[str, Any]) -> dict[str, Any]:
    cache[key] = (time.time() + ttl, payload)
    return payload


def parse_robots_directives(body: str) -> tuple[bool, bool]:
    has_sitemap = bool(re.search(r"(?im)^\s*sitemap\s*:\s*\S+", body))
    ua_star_active = False
    disallow_all = False
    allow_any = False

    for raw_line in body.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        field, value = [x.strip() for x in line.split(":", 1)]
        field_lower = field.lower()
        value_lower = value.lower()

        if field_lower == "user-agent":
            ua_star_active = value_lower == "*"
            continue
        if not ua_star_active:
            continue
        if field_lower == "disallow" and value.strip() == "/":
            disallow_all = True
        if field_lower == "allow" and value.strip():
            allow_any = True

    blocks_all = disallow_all and not allow_any
    return has_sitemap, blocks_all


def fetch_robots_check(domain: str) -> dict[str, Any]:
    if not domain:
        return {
            "status": "unknown",
            "robots_url": "",
            "has_sitemap": False,
            "blocks_all": False,
            "recommendation": "Set a valid domain to run robots checks.",
        }

    cached = get_cached(robots_cache, domain, ROBOTS_CACHE_TTL_SECONDS)
    if cached:
        return cached

    candidates = [f"https://{domain}/robots.txt", f"http://{domain}/robots.txt"]
    headers = {"User-Agent": "Mozilla/5.0 (compatible; LocalSEOHealth/1.0)"}
    last_error = ""

    for url in candidates:
        try:
            response = requests.get(url, timeout=5, allow_redirects=True, headers=headers)
            status = response.status_code
            final_url = str(response.url)

            if status == 200:
                has_sitemap, blocks_all = parse_robots_directives(response.text)
                recommendation = ""
                if blocks_all:
                    recommendation = "robots.txt currently blocks all crawling for User-agent: *"
                elif not has_sitemap:
                    recommendation = "Add a Sitemap: line in robots.txt to help discovery."

                return put_cached(
                    robots_cache,
                    domain,
                    ROBOTS_CACHE_TTL_SECONDS,
                    {
                        "status": "blocked" if blocks_all else "ok",
                        "status_code": status,
                        "robots_url": final_url,
                        "has_sitemap": has_sitemap,
                        "blocks_all": blocks_all,
                        "recommendation": recommendation,
                    },
                )

            if status in {401, 403}:
                return put_cached(
                    robots_cache,
                    domain,
                    ROBOTS_CACHE_TTL_SECONDS,
                    {
                        "status": "blocked",
                        "status_code": status,
                        "robots_url": final_url,
                        "has_sitemap": False,
                        "blocks_all": False,
                        "recommendation": "robots.txt is not publicly reachable.",
                    },
                )

            if status == 404:
                return put_cached(
                    robots_cache,
                    domain,
                    ROBOTS_CACHE_TTL_SECONDS,
                    {
                        "status": "missing",
                        "status_code": status,
                        "robots_url": final_url,
                        "has_sitemap": False,
                        "blocks_all": False,
                        "recommendation": "Create /robots.txt and include a Sitemap: entry.",
                    },
                )
        except requests.RequestException as exc:
            last_error = str(exc)

    return put_cached(
        robots_cache,
        domain,
        ROBOTS_CACHE_TTL_SECONDS,
        {
            "status": "error",
            "status_code": 0,
            "robots_url": candidates[0],
            "has_sitemap": False,
            "blocks_all": False,
            "recommendation": "Could not fetch robots.txt from this host.",
            "error": last_error,
        },
    )


def load_sites() -> dict[str, dict[str, str]]:
    if not SITES_FILE.exists():
        return {}
    try:
        raw = json.loads(SITES_FILE.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            normalized: dict[str, dict[str, str]] = {}
            for name, value in raw.items():
                site_name = str(name)
                if isinstance(value, str):
                    normalized[site_name] = {"property_id": value}
                    continue
                if isinstance(value, dict):
                    property_id = value.get("property_id") or value.get("propertyId")
                    if not property_id:
                        continue
                    site_entry = {"property_id": str(property_id)}
                    if value.get("domain"):
                        site_entry["domain"] = str(value["domain"])
                    if value.get("account_id") or value.get("accountId"):
                        site_entry["account_id"] = str(value.get("account_id") or value.get("accountId"))
                    if value.get("logo_url"):
                        site_entry["logo_url"] = str(value["logo_url"])
                    if value.get("realtime_url") or value.get("realtimeUrl"):
                        site_entry["realtime_url"] = str(value.get("realtime_url") or value.get("realtimeUrl"))
                    normalized[site_name] = site_entry
            return normalized
    except json.JSONDecodeError:
        pass
    return {}


def fetch_site_stats(client: BetaAnalyticsDataClient, property_id: str, days: int = 30) -> dict[str, Any]:
    request = RunReportRequest(
        property=f"properties/{property_id}",
        date_ranges=[DateRange(start_date=f"{days}daysAgo", end_date="today")],
        dimensions=[Dimension(name="date")],
        metrics=[Metric(name="activeUsers")],
    )
    response = client.run_report(request)

    rows = sorted(response.rows, key=lambda row: row.dimension_values[0].value)
    dates: list[str] = []
    users: list[int] = []

    for row in rows:
        raw_date = row.dimension_values[0].value  # YYYYMMDD
        formatted_date = f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:]}"
        dates.append(formatted_date)
        users.append(int(row.metric_values[0].value))

    return {"dates": dates, "users": users}


def fetch_realtime_active_users(client: BetaAnalyticsDataClient, property_id: str) -> int:
    request = RunRealtimeReportRequest(
        property=f"properties/{property_id}",
        metrics=[Metric(name="activeUsers")],
    )
    response = client.run_realtime_report(request)

    if response.rows:
        return int(response.rows[0].metric_values[0].value)
    if response.totals:
        return int(response.totals[0].metric_values[0].value)
    return 0


def fetch_realtime_country_snapshot(client: BetaAnalyticsDataClient, property_id: str) -> dict[str, Any]:
    request = RunRealtimeReportRequest(
        property=f"properties/{property_id}",
        dimensions=[Dimension(name="country")],
        metrics=[Metric(name="activeUsers")],
        limit=100,
    )
    response = client.run_realtime_report(request)

    countries: list[dict[str, Any]] = []
    total = 0
    for row in response.rows:
        country = row.dimension_values[0].value.strip()
        active_users = int(float(row.metric_values[0].value))
        if not country or active_users <= 0:
            continue
        countries.append({"country": country, "active_users": active_users})
        total += active_users

    countries.sort(key=lambda item: item["active_users"], reverse=True)
    if response.totals:
        total = int(float(response.totals[0].metric_values[0].value))

    return {"active_users": total, "countries": countries}


def fetch_channel_sessions(client: BetaAnalyticsDataClient, property_id: str, start_date: str, end_date: str) -> tuple[int, int]:
    request = RunReportRequest(
        property=f"properties/{property_id}",
        date_ranges=[DateRange(start_date=start_date, end_date=end_date)],
        dimensions=[Dimension(name="sessionDefaultChannelGroup")],
        metrics=[Metric(name="sessions")],
    )
    response = client.run_report(request)

    organic_sessions = 0
    total_sessions = 0
    for row in response.rows:
        channel = row.dimension_values[0].value.strip().lower()
        sessions = int(float(row.metric_values[0].value))
        total_sessions += sessions
        if channel == "organic search":
            organic_sessions += sessions

    return organic_sessions, total_sessions


def fetch_organic_search_stats(client: BetaAnalyticsDataClient, property_id: str) -> dict[str, Any]:
    cached = get_cached(organic_cache, property_id, ORGANIC_CACHE_TTL_SECONDS)
    if cached:
        return cached

    organic_7d, _ = fetch_channel_sessions(client, property_id, "7daysAgo", "today")
    organic_30d, total_30d = fetch_channel_sessions(client, property_id, "30daysAgo", "today")
    organic_share_30d = (organic_30d / total_30d * 100) if total_30d > 0 else 0.0

    if organic_7d > 0:
        sanity = "ok"
    elif organic_30d > 0:
        sanity = "low"
    else:
        sanity = "none"

    return put_cached(
        organic_cache,
        property_id,
        ORGANIC_CACHE_TTL_SECONDS,
        {
            "organic_sessions_7d": organic_7d,
            "organic_sessions_30d": organic_30d,
            "total_sessions_30d": total_30d,
            "organic_share_30d": round(organic_share_30d, 2),
            "search_sanity": sanity,
            "is_searched_7d": organic_7d > 0,
        },
    )


@app.route("/")
def home() -> str:
    return render_template("index.html")


@app.route("/api/stats")
def get_stats():
    force_refresh = str(request.args.get("force", "")).strip().lower() in {"1", "true", "yes", "y", "on"}
    if force_refresh:
        robots_cache.clear()
        organic_cache.clear()

    sites = load_sites()
    if not sites:
        return jsonify(
            {
                "sites": {},
                "combined": {"dates": [], "users": []},
                "error": "No sites configured. Create config/sites.json from config/sites.example.json.",
            }
        )

    client = BetaAnalyticsDataClient()
    all_sites: dict[str, Any] = {}
    combined_map: dict[str, int] = defaultdict(int)
    combined_realtime = 0
    combined_realtime_countries: dict[str, int] = defaultdict(int)
    combined_organic_7d = 0
    combined_organic_30d = 0
    sites_with_organic_7d = 0
    robots_issues = 0

    for site_name, site_info in sites.items():
        property_id = site_info["property_id"]
        domain = infer_domain(site_name, site_info)
        robots = fetch_robots_check(domain)
        if robots["status"] in {"blocked", "missing", "error"}:
            robots_issues += 1

        site_meta = {
            "property_id": property_id,
            "domain": domain,
            "logo_url": site_info.get("logo_url", ""),
            "analytics_url": ga4_reports_url(property_id),
            "realtime_url": ga4_realtime_url(
                property_id,
                site_info.get("account_id", ""),
                site_info.get("realtime_url", ""),
            ),
            "robots": robots,
            "realtime_countries": [],
            "organic_sessions_7d": 0,
            "organic_sessions_30d": 0,
            "total_sessions_30d": 0,
            "organic_share_30d": 0.0,
            "search_sanity": "unknown",
            "is_searched_7d": False,
        }
        try:
            site_data = fetch_site_stats(client, property_id, days=30)
            for idx, date in enumerate(site_data["dates"]):
                combined_map[date] += site_data["users"][idx]
            try:
                realtime = fetch_realtime_country_snapshot(client, property_id)
                site_meta["realtime_active_users"] = int(realtime["active_users"])
                site_meta["realtime_countries"] = realtime["countries"]
                combined_realtime += int(site_meta["realtime_active_users"])
                for country_item in realtime["countries"]:
                    combined_realtime_countries[country_item["country"]] += int(country_item["active_users"])
            except Exception as exc:  # pragma: no cover
                site_meta["realtime_error"] = str(exc)

            try:
                organic = fetch_organic_search_stats(client, property_id)
                site_meta.update(organic)
                combined_organic_7d += int(organic["organic_sessions_7d"])
                combined_organic_30d += int(organic["organic_sessions_30d"])
                if organic["is_searched_7d"]:
                    sites_with_organic_7d += 1
            except Exception as exc:  # pragma: no cover
                site_meta["organic_error"] = str(exc)

            all_sites[site_name] = {**site_data, "meta": site_meta}
        except Exception as exc:  # pragma: no cover
            all_sites[site_name] = {"error": str(exc), "meta": site_meta}

    combined_dates = sorted(combined_map.keys())
    combined_users = [combined_map[d] for d in combined_dates]
    combined_geo = [
        {"country": country, "active_users": active_users}
        for country, active_users in sorted(
            combined_realtime_countries.items(),
            key=lambda item: item[1],
            reverse=True,
        )
        if active_users > 0
    ]

    return jsonify(
        {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "sites": all_sites,
            "combined": {
                "dates": combined_dates,
                "users": combined_users,
                "realtime_active_users": combined_realtime,
                "realtime_countries": combined_geo,
                "organic_sessions_7d": combined_organic_7d,
                "organic_sessions_30d": combined_organic_30d,
                "sites_with_organic_7d": sites_with_organic_7d,
                "robots_issues": robots_issues,
            },
            "data_notes": {
                "daily_series": "GA4 standard report (can lag).",
                "realtime": "Active users in the last 30 minutes.",
                "seo": "Organic Search comes from GA4 channel grouping; robots checks use public /robots.txt.",
                "cache": "Manual refresh can force live robots/SEO re-check.",
            },
            "cache_bypassed": force_refresh,
        }
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="127.0.0.1", port=port, debug=True)
