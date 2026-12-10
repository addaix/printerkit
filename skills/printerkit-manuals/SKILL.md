---
name: printerkit-manuals
description: Fetch, refresh, search and quote a printer's own manual with `printerkit manuals`, returning the manual's exact words and its pictures, so manual operations (refilling ink, clearing a jam, replacing a cartridge, panel settings, error codes) are guided from the source and not from memory. Use on "where's the manual", "what does the manual say about", "how do I refill / replace / reset", "what does error 1688 mean", "show me the picture", and before guiding any step done by hand.
---

# printerkit-manuals

```bash
printerkit manuals list                                   # manuals stored, with dates
printerkit manuals fetch --printer NAME                   # mirror the online manual locally (polite, resumable)
printerkit manuals refresh                                # check every stored manual for changes; prints what changed
printerkit manuals search refill ink --printer NAME       # best pages for the words
printerkit manuals show /abs/path/to/page.html            # the page's own text and its pictures (local files)
```

- **Quote, don't paraphrase.** For a step done by hand, give the manual's sentence verbatim, one step at a time, and show the picture that goes with it (the `images` list from `show`, local files you can read or hand to the user).
- Say which page you quote (its title), so the user can open it.
- If the manual is not stored, fetch it first. Canon's online manuals are mirrored from the vendor's site; other vendors' manuals can be fetched from a URL (`--source url`).
- Manuals change: `refresh` compares against the last fetch and reports new, changed and removed pages. A weekly refresh is a good schedule.
- When the manual and the printer disagree (an option not on the panel), believe the printer and say so.
