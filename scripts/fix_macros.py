#!/usr/bin/env python3
"""
Fix unknown macros (tip, note) in already-migrated Confluence pages.

Scans all Confluence.* spaces in XWiki and replaces:
  {{tip}}...{{/tip}}   → {{success}}...{{/success}}
  {{note}}...{{/note}} → {{warning}}...{{/warning}}
"""
import os
import re
import sys
from xml.etree import ElementTree as ET

import httpx

XWIKI_URL = os.environ.get("XWIKI_EXTERNAL_URL", "http://localhost:8085")
XWIKI_USER = os.environ.get("XWIKI_ADMIN_USER", "mpauli")
XWIKI_PASSWORD = os.environ.get("XWIKI_ADMIN_PASSWORD", "")

MACRO_MAP = {
    "tip": "success",
    "note": "warning",
}

NS = {"xwiki": "http://www.xwiki.org"}


def get_confluence_spaces(client: httpx.Client) -> list[str]:
    """List all Confluence.* spaces."""
    resp = client.get(
        f"{XWIKI_URL}/rest/wikis/xwiki/spaces",
        headers={"Accept": "application/json"},
    )
    resp.raise_for_status()
    spaces = []
    for space in resp.json().get("spaces", []):
        name = space.get("name", "")
        if name.startswith("Confluence."):
            spaces.append(name)
    return spaces


def get_pages_in_space(client: httpx.Client, space: str) -> list[str]:
    """List all page names in a space."""
    resp = client.get(
        f"{XWIKI_URL}/rest/wikis/xwiki/spaces/{space}/pages",
        headers={"Accept": "application/json"},
    )
    resp.raise_for_status()
    return [p.get("name", "") for p in resp.json().get("pageSummaries", [])]


def get_page_content(client: httpx.Client, space: str, page: str) -> str | None:
    """Get page content as XML string."""
    resp = client.get(
        f"{XWIKI_URL}/rest/wikis/xwiki/spaces/{space}/pages/{page}",
        headers={"Accept": "application/xml"},
    )
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return resp.text


def fix_content(content: str) -> tuple[str, list[str]]:
    """Replace unknown macros. Returns (fixed_content, list_of_changes)."""
    changes = []
    for old_macro, new_macro in MACRO_MAP.items():
        pattern_open = re.compile(rf"\{{\{{{old_macro}\}}\}}", re.IGNORECASE)
        pattern_close = re.compile(rf"\{{\{{/{old_macro}\}}\}}", re.IGNORECASE)

        if pattern_open.search(content):
            content = pattern_open.sub(f"{{{{{new_macro}}}}}", content)
            content = pattern_close.sub(f"{{{{/{new_macro}}}}}", content)
            changes.append(f"{old_macro} → {new_macro}")
    return content, changes


def update_page(client: httpx.Client, space: str, page: str, xml_text: str):
    """PUT updated page XML back to XWiki."""
    resp = client.put(
        f"{XWIKI_URL}/rest/wikis/xwiki/spaces/{space}/pages/{page}",
        content=xml_text.encode("utf-8"),
        headers={"Content-Type": "application/xml"},
    )
    resp.raise_for_status()


def main():
    if not XWIKI_PASSWORD:
        print("Error: XWIKI_ADMIN_PASSWORD not set", file=sys.stderr)
        sys.exit(1)

    client = httpx.Client(timeout=30, auth=(XWIKI_USER, XWIKI_PASSWORD))

    print("Scanning Confluence.* spaces for unknown macros...")
    spaces = get_confluence_spaces(client)
    print(f"Found {len(spaces)} Confluence spaces")

    total_fixed = 0
    for space in sorted(spaces):
        pages = get_pages_in_space(client, space)
        for page_name in pages:
            xml_text = get_page_content(client, space, page_name)
            if not xml_text:
                continue

            # Parse XML to extract content
            try:
                root = ET.fromstring(xml_text)
            except ET.ParseError:
                continue

            content_elem = root.find("xwiki:content", NS)
            if content_elem is None or not content_elem.text:
                continue

            fixed_content, changes = fix_content(content_elem.text)
            if not changes:
                continue

            # Update content in XML
            content_elem.text = fixed_content
            updated_xml = ET.tostring(root, encoding="unicode")

            update_page(client, space, page_name, updated_xml)
            total_fixed += 1
            print(f"  FIXED {space}/{page_name}: {', '.join(changes)}")

    print(f"\nDone. Fixed {total_fixed} pages.")


if __name__ == "__main__":
    main()
