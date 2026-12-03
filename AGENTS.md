# Project instructions

This repository is a Markdown knowledge base of health and lifestyle notes.

- Keep internal links relative and valid. After adding, moving, or renaming a
  note, run `python3 scripts/check_links.py` (add `--external` to also verify
  external URLs).
- Preserve the DocToc `<!-- START doctoc ... -->` / `<!-- END doctoc ... -->`
  blocks. Regenerate them instead of editing the TOC by hand.
- Never rename or move a note without updating every inbound link.
- Keep edits focused; don't rewrite unrelated content.
- Preserve citations and source links when editing.
- Follow the existing folder structure and filename style of the surrounding
  notes.
