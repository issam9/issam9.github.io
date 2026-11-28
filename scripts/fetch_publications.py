#!/usr/bin/env python3
"""Fetch publications from OpenAlex and generate _publications_list.md for Quarto."""

from __future__ import annotations

import html
import json
import re
import sys
import urllib.error
import urllib.request
from collections import defaultdict
from pathlib import Path

AUTHOR_ID = "A5078022416"
AUTHOR_NAME = "Abderrahmane Issam"
USER_AGENT = "mailto:blog@issam9.github.io"

ROOT = Path(__file__).resolve().parent.parent
OVERRIDES_PATH = ROOT / "publications_overrides.json"
OUTPUT_PATH = ROOT / "_publications_list.md"

# Minor display cleanup for OpenAlex source names
VENUE_CLEANUP = {
    "Interspeech (USB)": "Interspeech",
    "Findings of the Association for Computational Linguistics: ACL (Findings of ACL)": "Findings of ACL",
}


def load_overrides() -> dict:
    if OVERRIDES_PATH.exists():
        return json.loads(OVERRIDES_PATH.read_text(encoding="utf-8"))
    return {"exclude_dois": [], "exclude_ids": [], "extra_links": {}, "manual_publications": []}


def fetch_all_works(author_id: str) -> list[dict]:
    works: list[dict] = []
    page = 1
    while True:
        url = (
            f"https://api.openalex.org/works"
            f"?filter=author.id:{author_id}&per-page=100&page={page}&sort=publication_date:desc"
        )
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        batch = data.get("results", [])
        if not batch:
            break
        works.extend(batch)
        if len(works) >= data.get("meta", {}).get("count", 0):
            break
        page += 1
    return works


def normalize_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (title or "").lower())


def clean_venue(raw: str | None) -> str:
    if not raw:
        return ""
    raw = raw.strip()
    if raw in VENUE_CLEANUP:
        return VENUE_CLEANUP[raw]
    return raw


def extract_venue(work: dict) -> str:
    primary = work.get("primary_location") or {}
    source = (primary.get("source") or {}).get("display_name")
    if source:
        return clean_venue(source)

    raw_primary = primary.get("raw_source_name")
    if raw_primary:
        return clean_venue(raw_primary)

    for loc in work.get("locations", []):
        raw_loc = loc.get("raw_source_name")
        if raw_loc and len(raw_loc) < 160:
            return clean_venue(raw_loc)
        src_name = (loc.get("source") or {}).get("display_name")
        if src_name and "Research Publications" not in src_name:
            return clean_venue(src_name)

    if work.get("type") == "preprint":
        return "Preprint"
    return ""


def is_author_match(name: str) -> bool:
    return name.strip().lower() == AUTHOR_NAME.lower()


def format_authors(work: dict, max_full: int = 8) -> str:
    authors = [
        (a.get("author") or {}).get("display_name", "").strip()
        for a in work.get("authorships", [])
        if (a.get("author") or {}).get("display_name")
    ]
    if not authors:
        return ""

    def fmt(name: str) -> str:
        safe = html.escape(name)
        return f"<strong>{safe}</strong>" if is_author_match(name) else safe

    if len(authors) <= max_full:
        return ", ".join(fmt(a) for a in authors)

    first_three = authors[:3]
    parts = [fmt(a) for a in first_three]
    if not any(is_author_match(a) for a in first_three):
        match = next((a for a in authors if is_author_match(a)), AUTHOR_NAME)
        parts.append("…")
        parts.append(fmt(match))
    parts.append("<em>et al.</em>")
    return ", ".join(parts)


def manual_to_work(entry: dict) -> dict:
    """Convert a manual_publications entry into the OpenAlex-like work structure."""
    year = int(entry["year"])
    return {
        "id": "",
        "title": entry["title"],
        "publication_year": year,
        "publication_date": entry.get("date") or f"{year}-01-01",
        "type": entry.get("type", "conference-paper"),
        "doi": entry.get("doi", ""),
        "authorships": [{"author": {"display_name": name}} for name in entry.get("authors", [])],
        "primary_location": {"source": {"display_name": entry.get("venue", "")}},
        "locations": [],
        "open_access": {},
        "_manual_links": entry.get("links", {}),
    }


def extract_links(work: dict, extra_links: dict) -> list[tuple[str, str]]:
    links: list[tuple[str, str]] = []
    seen_urls: set[str] = set()

    if "_manual_links" in work:
        for label, url in work["_manual_links"].items():
            if url and url not in seen_urls:
                links.append((label, url))
                seen_urls.add(url)
        return links

    doi = work.get("doi") or ""
    primary = work.get("primary_location") or {}
    landing = primary.get("landing_page_url") or doi
    oa = work.get("open_access") or {}
    pdf_url = primary.get("pdf_url") or oa.get("oa_url") or ""

    # arXiv works: prefer clean arXiv abstract link + PDF link
    if "arxiv." in doi.lower():
        arxiv_id = doi.lower().split("arxiv.")[-1]
        abs_url = f"https://arxiv.org/abs/{arxiv_id}"
        links.append(("arXiv", abs_url))
        seen_urls.add(abs_url)
        if pdf_url and pdf_url not in seen_urls:
            links.append(("PDF", pdf_url))
            seen_urls.add(pdf_url)
    else:
        if landing:
            links.append(("Paper", landing))
            seen_urls.add(landing)
        if pdf_url and pdf_url not in seen_urls and (
            pdf_url.endswith(".pdf") or "arxiv.org/pdf" in pdf_url or "aclanthology.org" in pdf_url
        ):
            links.append(("PDF", pdf_url))
            seen_urls.add(pdf_url)

    # Custom user-supplied extra links keyed by DOI or short OpenAlex ID
    short_id = (work.get("id") or "").rsplit("/", 1)[-1]
    doi_short = doi.replace("https://doi.org/", "").lower()
    for key in (short_id, doi, doi_short):
        if key in extra_links:
            for label, url in extra_links[key].items():
                if url and url not in seen_urls:
                    links.append((label, url))
                    seen_urls.add(url)

    return links


def should_exclude(work: dict, overrides: dict) -> bool:
    doi = (work.get("doi") or "").lower()
    short_id = (work.get("id") or "").rsplit("/", 1)[-1]

    # Skip noisy ResearchGate dataset/eval uploads by default
    if "10.13140/rg." in doi:
        return True

    excluded_dois = {d.lower().replace("https://doi.org/", "") for d in overrides.get("exclude_dois", [])}
    if doi.replace("https://doi.org/", "") in excluded_dois:
        return True

    if short_id in set(overrides.get("exclude_ids", [])):
        return True

    return False


def deduplicate_works(works: list[dict]) -> list[dict]:
    """Deduplicate identical titles, preferring peer-reviewed versions over preprints."""
    by_title: dict[str, dict] = {}
    order: list[str] = []

    for w in works:
        key = normalize_title(w.get("title") or "")
        if not key:
            continue
        if key not in by_title:
            by_title[key] = w
            order.append(key)
        else:
            existing = by_title[key]
            # Replace preprint with non-preprint if both exist
            if existing.get("type") == "preprint" and w.get("type") != "preprint":
                by_title[key] = w

    return [by_title[k] for k in order]


def render_markdown(works: list[dict], overrides: dict) -> str:
    grouped: dict[int, list[dict]] = defaultdict(list)
    for w in works:
        year = w.get("publication_year")
        if year:
            grouped[int(year)].append(w)

    lines: list[str] = []
    extra_links = overrides.get("extra_links", {})

    for year in sorted(grouped.keys(), reverse=True):
        lines.append(f"## {year}\n")
        for w in grouped[year]:
            title = html.escape((w.get("title") or "Untitled").strip())
            authors_html = format_authors(w)
            venue = html.escape(extract_venue(w))
            links = extract_links(w, extra_links)

            venue_html = f'<div class="pub-venue">{venue}</div>' if venue else ""
            links_html = ""
            if links:
                pills = " ".join(
                    f'<a class="pub-link" href="{html.escape(url, quote=True)}" target="_blank" rel="noopener noreferrer">{html.escape(label)}</a>'
                    for label, url in links
                )
                links_html = f'<div class="pub-links">{pills}</div>'

            lines.append(
                "```{=html}\n"
                '<div class="pub-item">\n'
                f'  <div class="pub-title">{title}</div>\n'
                f'  <div class="pub-authors">{authors_html}</div>\n'
                f"  {venue_html}\n"
                f"  {links_html}\n"
                "</div>\n"
                "```\n"
            )

    return "\n".join(lines).strip() + "\n"


def main() -> int:
    overrides = load_overrides()
    try:
        works = fetch_all_works(AUTHOR_ID)
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        print(f"Warning: failed to fetch from OpenAlex ({exc}).", file=sys.stderr)
        if OUTPUT_PATH.exists():
            print("Keeping existing _publications_list.md.", file=sys.stderr)
            return 0
        return 1

    filtered = [w for w in works if not should_exclude(w, overrides)]
    manual_works = [manual_to_work(m) for m in overrides.get("manual_publications", [])]
    combined = sorted(
        filtered + manual_works,
        key=lambda w: (w.get("publication_year") or 0, w.get("publication_date") or ""),
        reverse=True,
    )
    deduped = deduplicate_works(combined)
    md = render_markdown(deduped, overrides)
    OUTPUT_PATH.write_text(md, encoding="utf-8")
    print(f"Wrote {len(deduped)} publications to {OUTPUT_PATH.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
