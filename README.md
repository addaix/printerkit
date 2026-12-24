# printerkit

Printers and scanners for AI agents, with guardrails: an agent prints only what you asked for, in the amounts you allow.

```bash
pip install printerkit
printerkit printers discover        # register the print queues this computer knows
printerkit status --all             # state, ink levels and alerts, asked of each printer
printerkit ink                      # what is low, the exact bottle or cartridge, and links to buy it
printerkit print ~/report.pdf       # gated: prints only with your yes on record
printerkit install claude           # hooks, skills and the `printer` agent for Claude Code
```

## What it does

- **Several printers per user.** Each registered printer has a short name, aliases ("the canon", "the laser"), and optional overrides of any shared rule (a higher page limit on the laser, every print asking first on the photo printer).
- **Status and ink**, read from the printer itself over IPP, with the print system's cached reading as a fallback when the printer is off.
- **The paper path for manual duplex**: whether sheets land face up is asked of the printer (its output tray, over a read-only IPP Get-Printer-Attributes in pure Python), then read from the queue's files, then learned from a two-sheet test.
- **Buying ink, without buying.** `printerkit ink` lists the low supplies with the exact product code for your printer (the same model takes different bottles in different regions, so the code comes from the printer or its manual, not a fixed table), then direct product links when one is known, or searches at your preferred shops. It never orders anything; the checkout is yours. Set your shops once: `printerkit ink shops --country fr --shop vendor --shop amazon`.
- **Maintenance with the manual's ladder**: nozzle check, cleaning (at most twice), deep cleaning, the 24-hour wait, ink flush. Ink-using actions always need your yes. Direct start through the printer's web page on Canon models; otherwise guided (the page to open and the exact path to click).
- **Manuals**: `printerkit manuals fetch` mirrors the online manual locally, `search` finds the page, `show` returns its words and pictures to quote verbatim; `printerkit updates` is the cheap weekly check (contents pages and firmware; it marks a manual stale and downloads nothing), and `manuals refresh` re-downloads a manual when a problem calls for it.
- **Manual two-sided printing** on one-sided printers: how to turn the stack for your printer's paper path, and the two passes as files.
- **Scanning** over eSCL (AirScan), from the glass or the feeder, to JPEG, PNG or PDF.

## The print guard

Agents misread "print" (on screen or on paper?), retry a command that already worked, or print a 200-page file when you wanted one page. The guard sits between the agent and the printer:

- `print report.pdf` (a printable file named in your own message) goes through; "print the results" (screen output) does not.
- More than `limits.max_pages` pages (20 by default) per request, more than `limits.pages_per_day` (100), copies you didn't state, or a file you didn't name: the agent asks one question, which can carry the rule change ("Reply yes, no, or 'always' to raise the limit to 50").
- The same job twice within ten minutes is refused unless you asked for a repeat ("again", "one more copy") or said yes to a question about it.
- "Stop printing" cancels the agent's queued jobs and pauses printing. Telling the agent off ("I didn't ask you to print that") does the same and proposes the one rule change that would have stopped that print. `printerkit pause` pauses every session; "resume printing" lifts the pause.
- Rules change by asking the agent. A stricter rule applies at once; a looser one applies only when your own message states it ("raise the page limit to 50"), otherwise it asks.
- Other routes (`lp`, `lpr`, `enscript`, office suites, raw IPP or port 9100 uploads) are blocked and pointed to `printerkit print`.

`printerkit rules show` lists every rule with a one-line explanation; `printerkit rules test "print it"` shows what a sentence would do.

What a hook cannot see (a print dialog clicked by a GUI-driving tool, a compiled program, e-mail-to-print) is out of its reach; for those, hold the queue in the print system.

## Agent harnesses

- **Claude Code**: `printerkit install claude` registers the guard on `UserPromptSubmit` and `PreToolUse`, links the skills (`printerkit`, `printerkit-maintenance`, `printerkit-duplex`, `printerkit-manuals`, `printerkit-rules`) and the `printer` subagent. `printerkit doctor` checks the result.
- **Skills only** (any harness that reads Agent Skills): `gh skill install addaix/printerkit`.
- Without a hook, the CLI still refuses every gated action unless the yes is typed in a real terminal.

## Requirements

macOS or Linux with CUPS (`lp`, `lpstat`, `ipptool`) and `curl`. Network discovery uses `dns-sd` (macOS) or `avahi-browse` (Linux). Python 3.10+; `pypdf` counts PDF pages; `Pillow` (the `scan` extra) for scans to PDF.
