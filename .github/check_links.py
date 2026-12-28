"""Check the links between the pages of the repository.

Every relative link and image of a Markdown file must name a file that is in
the repository, and an anchor must name a heading of that page. A link to
another site is not opened: the check needs no network and gives the same
answer each time.
"""

import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parent.parent
LINK = re.compile(r"\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)|(?:src|href|srcset)=\"([^\"]+)\"")
REFERENCE = re.compile(r"^\[[^\]]+\]:\s*(\S+)", re.MULTILINE)
FENCE = re.compile(r"^(```|~~~).*?^\1\s*$", re.MULTILINE | re.DOTALL)
CODE = re.compile(r"`[^`\n]*`")
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*$", re.MULTILINE)


def anchors(text):
    """Return the anchors that GitHub gives to the headings of a page."""
    found = {}
    for heading in HEADING.findall(FENCE.sub("", text)):
        title = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading)
        slug = re.sub(r"[^\w\- ]", "", title.lower()).replace(" ", "-")
        count = found.get(slug, 0)
        found[slug] = count + 1
        if count:
            found[f"{slug}-{count}"] = 1
    named = re.findall(r"(?:id|name)=\"([^\"]+)\"", text)
    return set(found) | set(named)


def main():
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT, check=True, capture_output=True, text=True,
    ).stdout.split("\0")
    files = {name for name in listed if name and (ROOT / name).exists()}
    folders = {str(parent) for name in files for parent in Path(name).parents}
    pages = {name: (ROOT / name).read_text(encoding="utf-8") for name in files if name.endswith(".md")}
    problems, checked = [], 0
    for page, text in sorted(pages.items()):
        body = CODE.sub("", FENCE.sub("", text))
        links = [first or second for first, second in LINK.findall(body)] + REFERENCE.findall(body)
        for link in links:
            if re.match(r"[a-z][a-z0-9+.-]*:|//", link, re.IGNORECASE):
                continue
            checked += 1
            path, _, anchor = unquote(link).partition("#")
            target = page
            if path:
                try:
                    target = str((ROOT / page).parent.joinpath(path).resolve().relative_to(ROOT))
                except ValueError:
                    problems.append(f"{page}: {link} leaves the repository")
                    continue
            if target not in files and target not in folders:
                problems.append(f"{page}: {link} does not exist")
            elif anchor and target in pages and anchor not in anchors(pages[target]):
                problems.append(f"{page}: {link} names no heading")
    print("\n".join(problems) or f"{checked} links in {len(pages)} pages are right.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
