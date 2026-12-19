#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Check Markdown docs in the repo: relative links, code-fence balance, language switchers."""
import os
import re
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
errors = []
md_count = 0
for dp, _, fs in os.walk(ROOT):
    if ".git" in dp or "node_modules" in dp:
        continue
    for fn in fs:
        if not fn.endswith(".md"):
            continue
        md_count += 1
        p = os.path.join(dp, fn)
        rel = os.path.relpath(p, ROOT).replace("\\", "/")
        txt = open(p, encoding="utf-8").read()
        for m in re.finditer(r"\[[^\]]+\]\(([^)\s]+)\)", txt):
            target = m.group(1)
            if target.startswith(("http://", "https://", "#", "mailto:")):
                continue
            path_part = target.split("#")[0]
            if not path_part:
                continue
            q = os.path.normpath(os.path.join(os.path.dirname(p), path_part))
            if not os.path.exists(q):
                errors.append("%s: broken link %s" % (rel, target))
        if len(re.findall(r"^```", txt, re.M)) % 2:
            errors.append("%s: unbalanced code fences" % rel)

for name, needle in [
    ("README.md", "🌐 **Русский** | [English](README.en.md) | [हिन्दी](README.hi.md)"),
    ("README.en.md", "🌐 [Русский](README.md) | **English** | [हिन्दी](README.hi.md)"),
    ("README.hi.md", "🌐 [Русский](README.md) | [English](README.en.md) | **हिन्दी**"),
]:
    p = os.path.join(ROOT, name)
    if not os.path.exists(p) or needle not in open(p, encoding="utf-8").read():
        errors.append("%s: language switcher missing or changed" % name)

print("checked %d markdown files" % md_count)
if errors:
    print("\n".join(errors))
    sys.exit(1)
print("OK: links and code fences are valid")
