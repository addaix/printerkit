---
name: printerkit-duplex
description: Print both sides of the paper on a one-sided printer (manual duplex): work out how to turn the stack for this printer's paper path, split the document into two passes, and walk the user through the reload one step at a time with pictures. Use on "print both sides", "print double-sided", "recto verso", "my printer has no duplex", "the back pages came out upside down / in the wrong order".
---

# printerkit-duplex

**When to show the pictures (the user's standing preference).** "Help me print this double-sided / two-sided / duplex" means *assist me*: show the step pictures **inline in the chat** with `SendUserFile` (`display: "render"`, one call with the step images in order), not only as a link, and walk through the steps in words too. "Print this two-sided" (no "help me") gets the words, plus one question: "Want the pictures for the steps?". Whenever the user asks for images, put them inline; a link is an extra, never a substitute.

**Make the first pass printable in one word.** After you split the file, end that reply with `printerkit offer PASS1.pdf` (the guard lets a later "print" or "go" send an offered file; it refuses "these" or "them" for a file that was never offered). Offer pass 2 the same way after the user's "done". Do not retry a refused print.

The full method, with the reasoning, the symptom table and the image catalogue, is in [reference.md](reference.md). The short path:

1. **Does the printer duplex by itself?** `printerkit status` and the IPP `sides-supported` say so; if it does, print with `--sides two-sided-long-edge` and stop here.
2. **Plan**: `printerkit duplex plan --pages N [--binding long|short] [--printer NAME]`. It reads the printer's paper path from its profile (`paper_path`, for example `rear_feed_inkjet` for a rear-tray inkjet such as the Canon G3020) and returns the move (keep, book flip, calendar flip or spin 180°), the order of each pass, what to do with an odd last page, and one picture per step. It also reads whether the queue prints last page first (`driver_order`, from `lpoptions` and the PPD's `*DefaultOutputOrder`; `--driver-order` overrides) and returns `top_page_when_held`: tell the user which page they will see on top when they hold pass 1 to read it, from that field, never from a guess. A driver that reverses every job is left as it is (one-sided prints stay collated); the pass files are written to account for it.
3. **Split**: `printerkit duplex split /abs/path/doc.pdf` writes `pass1.pdf` and `pass2.pdf` in the order the plan needs.
4. **Pass 1**: print `pass1.pdf` with `printerkit print` (the guard counts both passes as the user's one request; the second pass is released by the user's "done" or "continue" after they reload, never on a timer).
5. **Reload**: show the step pictures one at a time and wait for the user's "done".
6. **Pass 2**: print `pass2.pdf`. After the first sheet, ask the user to check it; if it is wrong, map the symptom with the reference's section 9, re-plan, and do not let a long job continue.

For a printer whose paper path is not known yet, ask the user for the corner-mark test (one sheet, marked by hand, fed once; the reference's section 4 explains it), then store the result: `printerkit printers set NAME paper_path ARCHETYPE`.

Long or important jobs: suggest the 4-page test first.
