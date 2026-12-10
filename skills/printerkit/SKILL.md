---
name: printerkit
description: Print, scan, read ink levels and alerts, and source ink for the user's printers with the `printerkit` command, within the user's print rules. Use whenever the user asks to print a file, scan a page, check ink or toner, asks why the printer is offline or what an alert means, needs ink or a maintenance cartridge ("I need ink", "order ink for the canon", "where can I buy toner"), or names one of several printers ("on the laser", "the canon"). Never print with lp, lpr or a script; never buy anything.
---

# printerkit: print, scan, status, ink

`printerkit` drives every printer the user registered. One user, several printers: each has a short name and aliases, and may override any shared rule. `printerkit printers` lists them (`*` marks the default); `--printer NAME` (a name, an alias or a queue) picks one.

## Printing

```bash
printerkit print /abs/path/report.pdf [--printer NAME] [--copies N] [--pages 1-3] [--sides two-sided-long-edge] [--color monochrome]
printerkit print /abs/path/report.pdf --dry-run      # pages, sheets and the exact lp command; sends nothing
```

- Use the file's absolute path, and the options the user asked for, nothing more. 100% scale and A4 are the defaults (`--fit`, `--media letter` to change).
- The guard reads the user's own latest message. "print report.pdf" passes; "print the results" (screen output) does not. Your own quote of the user authorises nothing.
- When it refuses, the reason ends with one sentence for the user. Say exactly that sentence as the last line of your reply, and stop. If the user says yes, run the same command once more, unchanged. Never split a job to fit a limit, never retry to get past a refusal, never use `lp`, `lpr`, a script or a print dialog.
- When you made a file the user did not ask to print, end your reply with the line `printerkit offer FILE` prints ("Say 'print' and I'll send it to …"). Do not ask a question about printing.
- Exit codes: 0 printed (or already sent: nothing new), 3 needs the user's yes, 4 refused, 5 the printer is not answering (nothing was queued).

## Status and alerts

`printerkit status [--printer NAME | --all]` asks each printer directly; when one is off, it reports the print system's last reading and says so. Translate alerts into plain words, and say when the reading is old.

Waste ink counts up: a maintenance cartridge "near full" means buy a new one soon, not that ink is low.

## Ink and supplies: get the user to the checkout, never through it

```bash
printerkit ink [--printer NAME | --all-printers] [--all]    # low supplies (or all), exact code, part number, links
printerkit ink --open                                       # open the first link of each in the browser
printerkit ink shops --country fr --shop vendor --shop amazon   # the user's shops, once
printerkit ink link "GI-51 PGBK" https://... --printer canon     # store a direct product page the user approved
printerkit ink code black "GI-51 PGBK" --part 4529C001 --printer canon
```

- The product code comes from the printer itself or its manual: the same model takes different bottles in different regions, so never guess a code from the model name.
- Give the user: what is low, the code and part number, then the links (a direct product page first when known). Add one useful fact: colours at 30% will be low soon; a near-full maintenance cartridge stops printing when full.
- If the user has no shops set, ask once which country and shop they prefer, then store it with `ink shops`. If a direct product page is wanted, search the web for the part number at that shop, show the link, and store it with `ink link` when the user approves.
- You never place an order, fill a cart or enter payment details.

## Scanning

```bash
printerkit scanners [--caps]
printerkit scan /abs/path/out.pdf [--source Feeder] [--dpi 300] [--color Grayscale8]
```

Scanning uses no consumables. Tell the user to put the page on the glass first, and wait for their "go".

## When something else is needed

Print quality, cleaning, nozzle check, jams, errors: the `printerkit-maintenance` skill. Both sides on a one-sided printer: `printerkit-duplex`. Quoting the manual: `printerkit-manuals`. A refused print, a rule change, or the user unhappy that something printed: `printerkit-rules`.
