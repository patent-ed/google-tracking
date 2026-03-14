from __future__ import annotations

import json
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
SITES_FILE = BASE_DIR / "config" / "sites.json"


def prompt_required(message: str) -> str:
    while True:
        value = input(message).strip()
        if value:
            return value
        print("This field is required.")


def prompt_optional(message: str) -> str:
    return input(message).strip()


def prompt_site_count() -> int:
    while True:
        raw = input("How many GA4 sites do you want to track? ").strip()
        try:
            count = int(raw)
        except ValueError:
            print("Enter a whole number, for example 3.")
            continue
        if count <= 0:
            print("Enter a number greater than zero.")
            continue
        return count


def prompt_yes_no(message: str, default: bool = False) -> bool:
    suffix = " [Y/n]: " if default else " [y/N]: "
    while True:
        raw = input(f"{message}{suffix}").strip().lower()
        if not raw:
            return default
        if raw in {"y", "yes"}:
            return True
        if raw in {"n", "no"}:
            return False
        print("Please answer y or n.")


def build_sites_config() -> dict[str, object]:
    print("Local GA4 site setup")
    print("This writes config/sites.json for this Mac only.")
    print()

    count = prompt_site_count()
    sites: dict[str, object] = {}

    for index in range(1, count + 1):
        print()
        print(f"Site {index} of {count}")
        name = prompt_required("Display name or domain: ")
        property_id = prompt_required("GA4 Property ID (numbers only): ")
        domain = prompt_optional("Domain (optional, for robots/logo lookup): ")
        account_id = prompt_optional("GA account ID (optional, enables exact realtime GA4 URL): ")
        realtime_url = prompt_optional("Exact realtime GA4 URL (optional, overrides account ID): ")
        logo_url = prompt_optional("Custom logo URL (optional): ")

        site_entry: dict[str, str] = {"property_id": property_id}
        if domain:
            site_entry["domain"] = domain
        if account_id:
            site_entry["account_id"] = account_id
        if realtime_url:
            site_entry["realtime_url"] = realtime_url
        if logo_url:
            site_entry["logo_url"] = logo_url

        if len(site_entry) == 1:
            sites[name] = property_id
        else:
            sites[name] = site_entry

    return sites


def main() -> int:
    SITES_FILE.parent.mkdir(parents=True, exist_ok=True)

    if SITES_FILE.exists():
        overwrite = prompt_yes_no("config/sites.json already exists. Replace it?", default=False)
        if not overwrite:
            print("Leaving existing config/sites.json in place.")
            return 0

    sites = build_sites_config()
    SITES_FILE.write_text(json.dumps(sites, indent=2) + "\n", encoding="utf-8")

    print()
    print(f"Wrote {SITES_FILE}")
    print("You can edit it later with edit_sites.command.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
