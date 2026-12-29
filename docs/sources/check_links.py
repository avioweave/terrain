"""Check that every relative link in the docs resolves to a file (and, for #anchors, to a heading).

Usage: python3 docs/sources/check_links.py [root]   (default root: the repository, found from this file)
Exits 1 and lists broken links if any. External http(s) links are not fetched.
"""
import os
import re
import sys

LINK = re.compile(r"(?<!\!)\[[^\]]*\]\(([^)\s]+)\)")


def slug(heading):
    """GitHub-style anchor for a heading."""
    s = heading.strip().lower()
    s = re.sub(r"[^\w\- ]", "", s)
    return s.replace(" ", "-")


def anchors(path):
    out = set()
    in_code = False
    for line in open(path, encoding="utf-8"):
        if line.startswith("```"):
            in_code = not in_code
        elif not in_code and line.startswith("#"):
            out.add(slug(line.lstrip("#")))
    return out


def main():
    root = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    files = [os.path.join(root, "README.md")]
    for d, _, names in os.walk(os.path.join(root, "docs")):
        files += [os.path.join(d, n) for n in names if n.endswith(".md")]
    bad, n = [], 0
    for f in sorted(files):
        text = open(f, encoding="utf-8").read()
        text = re.sub(r"(?s)```.*?```", "", text)
        for target in LINK.findall(text):
            if re.match(r"^[a-z]+:", target):
                continue
            n += 1
            path, _, frag = target.partition("#")
            dest = os.path.normpath(os.path.join(os.path.dirname(f), path)) if path else f
            if not os.path.exists(dest):
                bad.append(f"{os.path.relpath(f, root)}: missing {target}")
            elif frag and dest.endswith(".md") and frag not in anchors(dest):
                bad.append(f"{os.path.relpath(f, root)}: no heading #{frag} in {os.path.relpath(dest, root)}")
    for b in bad:
        print(b)
    print(f"{n} relative links checked in {len(files)} files, {len(bad)} broken")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
