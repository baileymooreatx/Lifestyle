#!/usr/bin/env python3
"""Check Markdown hyperlinks in this repository.

Usage:
    python3 scripts/check_links.py              # internal links only (fast)
    python3 scripts/check_links.py --external   # also check http(s) links
    python3 scripts/check_links.py --external --jobs 24 --timeout 15
    python3 scripts/check_links.py --json       # machine-readable output

Exit codes:
    0  no definite broken links
    1  one or more broken links found

Internal checks cover relative links, anchors in Markdown headings, duplicate
heading anchors (foo, foo-1, ...), images/attachments, and filename case
mismatches that would break on GitHub but not on a case-insensitive filesystem.
External checks treat 401/403/429, 5xx server errors, and network failures as
"blocked/unverified"; 4xx responses (e.g. 404/410) count as broken.
"""

import argparse
import json
import os
import re
import sys
import unicodedata
from urllib.parse import unquote

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

FENCE_RE = re.compile(r"^\s*(```|~~~)")


def md_files():
    out = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        for name in filenames:
            if name.endswith(".md"):
                out.append(os.path.join(dirpath, name))
    return sorted(out)


def strip_inline_code(line):
    return re.sub(r"`+[^`]*`+", "", line)


def find_links(text):
    """Yield (kind, target) for inline Markdown links/images, handling parens."""
    i = 0
    n = len(text)
    while i < n:
        j = text.find("](", i)
        if j == -1:
            break
        k = j - 1
        depth = 0
        while k >= 0:
            c = text[k]
            if c == "]":
                depth += 1
            elif c == "[":
                if depth == 0:
                    break
                depth -= 1
            k -= 1
        if k < 0:
            i = j + 2
            continue
        p = j + 2
        depth = 1
        buf = []
        while p < n and depth > 0:
            c = text[p]
            if c == "(":
                depth += 1
                buf.append(c)
            elif c == ")":
                depth -= 1
                if depth == 0:
                    break
                buf.append(c)
            else:
                buf.append(c)
            p += 1
        if depth != 0:
            i = j + 2
            continue
        raw = "".join(buf).strip()
        m = re.match(r'^(<[^>]*>|\S+)(?:\s+["\'].*["\'])?$', raw, re.S)
        target = m.group(1) if m else raw
        if target.startswith("<") and target.endswith(">"):
            target = target[1:-1]
        kind = "image" if k > 0 and text[k - 1] == "!" else "link"
        yield kind, target
        i = p + 1


def slug_github(text):
    s = text.strip().lower()
    s = re.sub(r"[`*_~]", "", s)
    s = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = "".join(
        ch
        for ch in s
        if ch.isalnum() or ch in " -_" or unicodedata.category(ch).startswith("M")
    )
    return s.replace(" ", "-")


def slug_loose(text):
    out = []
    for ch in text.strip().lower():
        out.append(ch if ch.isalnum() else "-")
    return re.sub(r"-+", "-", "".join(out)).strip("-")


def slug_key(text):
    return "".join(ch for ch in text.lower() if ch.isalnum())


def anchor_set(headings, explicit):
    exact = set()
    keys = set()
    exact_counts = {}
    key_counts = {}

    def add(base_gh, base_loose, base_key):
        bases = [base_gh]
        if base_loose and base_loose != base_gh:
            bases.append(base_loose)
        for base in bases:
            if not base:
                continue
            if base in exact_counts:
                exact_counts[base] += 1
                exact.add("%s-%d" % (base, exact_counts[base]))
            else:
                exact_counts[base] = 0
                exact.add(base)
        if base_key in key_counts:
            key_counts[base_key] += 1
            keys.add("%s-%d" % (base_key, key_counts[base_key]))
        else:
            key_counts[base_key] = 0
            keys.add(base_key)

    for heading in headings:
        add(slug_github(heading), slug_loose(heading), slug_key(heading))
    for anchor in explicit:
        add(anchor.lower(), slug_loose(anchor), slug_key(anchor))
    return exact, keys


def parse_file(path):
    headings = []
    explicit = []
    links = []
    try:
        with open(path, encoding="utf-8") as handle:
            lines = handle.read().splitlines()
    except UnicodeDecodeError:
        with open(path, encoding="utf-8", errors="replace") as handle:
            lines = handle.read().splitlines()

    in_fence = False
    for lineno, line in enumerate(lines, 1):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        heading = re.match(r"^(#{1,6})\s+(.*?)\s*#*\s*$", line)
        if heading:
            headings.append(heading.group(2).strip())
        for match in re.finditer(
            r'<a\s+[^>]*(?:name|id)=["\']([^"\']+)["\']', line, re.I
        ):
            explicit.append(unquote(match.group(1)))
        for kind, target in find_links(strip_inline_code(line)):
            links.append((lineno, kind, target))
    return headings, explicit, links


def case_mismatch(path):
    rel = os.path.relpath(path, ROOT)
    current = ROOT
    for segment in rel.split(os.sep):
        try:
            names = os.listdir(current)
        except OSError:
            return False
        if segment not in names:
            return any(name.lower() == segment.lower() for name in names)
        current = os.path.join(current, segment)
    return False


def check_internal(files):
    data = {}
    anchors = {}
    for path in files:
        headings, explicit, links = parse_file(path)
        data[path] = links
        anchors[path] = anchor_set(headings, explicit)

    broken = []
    checked = 0
    for path in files:
        source = os.path.relpath(path, ROOT)
        for lineno, _kind, target in data[path]:
            if target.startswith(("http://", "https://", "mailto:", "tel:", "ftp://")):
                continue
            if target.startswith("#"):
                pathpart, _, fragment = target.partition("#")
                dest = path
            else:
                pathpart, _, fragment = target.partition("#")
                pathpart = unquote(pathpart)
                if pathpart.startswith("/"):
                    dest = os.path.join(ROOT, pathpart.lstrip("/"))
                else:
                    dest = os.path.normpath(
                        os.path.join(os.path.dirname(path), pathpart)
                    )
            checked += 1

            resolved = None
            if os.path.exists(dest):
                resolved = dest
            elif not os.path.splitext(dest)[1] and os.path.exists(dest + ".md"):
                resolved = dest + ".md"

            if resolved is None:
                broken.append(
                    {"file": source, "line": lineno, "target": target, "reason": "file not found"}
                )
                continue
            if case_mismatch(resolved):
                broken.append(
                    {"file": source, "line": lineno, "target": target, "reason": "case mismatch"}
                )
                continue
            if fragment and os.path.isfile(resolved) and resolved.endswith(".md"):
                fragment = unquote(fragment)
                if resolved not in anchors:
                    anchors[resolved] = anchor_set(*parse_file(resolved)[:2])
                exact, keys = anchors[resolved]
                if fragment.lower() not in exact and slug_key(fragment) not in keys:
                    broken.append(
                        {
                            "file": source,
                            "line": lineno,
                            "target": target,
                            "reason": "anchor not found",
                        }
                    )
    return checked, broken


def external_urls(files):
    urls = {}
    for path in files:
        source = os.path.relpath(path, ROOT)
        for lineno, _kind, target in parse_file(path)[2]:
            if target.startswith(("http://", "https://")):
                urls.setdefault(target, (source, lineno))
    return urls


def check_external(urls, timeout, jobs):
    import ssl
    import urllib.error
    import urllib.request
    from concurrent.futures import ThreadPoolExecutor, as_completed

    user_agent = (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    )
    context = ssl.create_default_context()
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE

    def check(url):
        for method in ("HEAD", "GET"):
            request = urllib.request.Request(
                url,
                method=method,
                headers={
                    "User-Agent": user_agent,
                    "Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
                    "Accept-Language": "en-US,en;q=0.9",
                },
            )
            if method == "GET":
                request.add_header("Range", "bytes=0-0")
            try:
                with urllib.request.urlopen(request, timeout=timeout, context=context) as response:
                    return url, response.status, None
            except urllib.error.HTTPError as exc:
                if method == "HEAD":
                    continue
                return url, exc.code, None
            except Exception as exc:  # noqa: BLE001 - report any network failure
                if method == "HEAD":
                    continue
                return url, None, "%s: %s" % (type(exc).__name__, str(exc)[:200])
        return url, None, "unknown"

    results = []
    with ThreadPoolExecutor(max_workers=jobs) as executor:
        futures = [executor.submit(check, url) for url in urls]
        for future in as_completed(futures):
            results.append(future.result())

    broken = []
    blocked = []
    for url, status, error in results:
        source, lineno = urls[url]
        item = {"url": url, "file": source, "line": lineno, "status": status}
        if status is not None and 200 <= status < 400:
            continue
        if status in (401, 403, 429):
            item["reason"] = "blocked/unverified (HTTP %s)" % status
            blocked.append(item)
        elif status is None:
            item["reason"] = "unverified (%s)" % error
            blocked.append(item)
        elif status >= 500:
            item["reason"] = "unverified (server error HTTP %s)" % status
            blocked.append(item)
        else:
            item["reason"] = "HTTP %s" % status
            broken.append(item)
    broken.sort(key=lambda item: (item["file"], item["line"], item["url"]))
    blocked.sort(key=lambda item: (item["file"], item["line"], item["url"]))
    return broken, blocked


def main():
    parser = argparse.ArgumentParser(description="Check Markdown hyperlinks.")
    parser.add_argument("--external", action="store_true", help="also check http(s) URLs")
    parser.add_argument("--json", action="store_true", help="print JSON")
    parser.add_argument("--timeout", type=float, default=15, help="external timeout (seconds)")
    parser.add_argument("--jobs", type=int, default=24, help="external concurrency")
    args = parser.parse_args()

    files = md_files()
    checked, internal_broken = check_internal(files)

    external_broken = []
    external_blocked = []
    urls = {}
    if args.external:
        urls = external_urls(files)
        try:
            external_broken, external_blocked = check_external(urls, args.timeout, args.jobs)
        except ImportError as exc:
            print("warning: cannot check external URLs: %s" % exc, file=sys.stderr)

    result = {
        "markdown_files": len(files),
        "internal_links_checked": checked,
        "external_urls_checked": len(urls),
        "broken": internal_broken + external_broken,
        "unverified": external_blocked,
    }

    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 1 if result["broken"] else 0

    print("Markdown files: %d" % len(files))
    print("Internal links checked: %d" % checked)
    if args.external:
        print("External URLs checked: %d" % len(urls))

    if result["broken"]:
        print("\nBroken links (%d):" % len(result["broken"]))
        for item in result["broken"]:
            location = item.get("file", "?")
            if item.get("line"):
                location += ":%d" % item["line"]
            target = item.get("target") or item.get("url")
            print("  %s  %s  [%s]" % (location, target, item["reason"]))
    else:
        print("\nNo broken links found.")

    if result["unverified"]:
        print("\nBlocked/unverified (%d):" % len(result["unverified"]))
        for item in result["unverified"]:
            location = "%s:%d" % (item["file"], item["line"])
            print("  %s  %s  [%s]" % (location, item["url"], item["reason"]))

    return 1 if result["broken"] else 0


if __name__ == "__main__":
    sys.exit(main())
