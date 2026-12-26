---
name: printerkit-maintenance
description: Diagnose print-quality problems and run or guide printer maintenance (nozzle check, print-head cleaning, deep cleaning, ink flush, head alignment, roller cleaning) with `printerkit maintain`, following the maker's ladder and asking before anything that uses ink or paper. Use on "prints are streaky / faded / missing lines / wrong colours", "clean the print head", "run a nozzle check", "the printer shows error X", "paper jam", "how do I refill the ink", "reset the ink level".
---

# printerkit-maintenance

## The ladder (follow it in order)

1. **Nozzle check**: prints one pattern. Ask the user to look at it and say which blocks have gaps or are missing.
2. **Cleaning**: if the pattern has gaps. At most two cleanings in a row, each followed by a nozzle check.
3. **Deep cleaning**: if two cleanings did not fix it. Uses more ink. Not twice within 24 hours.
4. **Wait**: switch the printer off, leave it plugged in, for 24 hours (that is the manual's wording for Canon MegaTank models), then deep cleaning once more.
5. **Ink flush** (Canon; "power cleaning" or "system cleaning" elsewhere): last resort. Uses a great amount of ink and fills the waste-ink cartridge. Check the ink is above the lower line first.
6. Then: support or repair.

`printerkit maintain next --after cleaning` gives the next step. `--after nozzle_check` works too: it goes by the cleanings before it. It counts only what this tool started itself on that printer in the last three days. A cleaning the user started (at the printer, or on its web page after `guided`) is not seen: ask how many there were in those three days (older ones are taken to be for another problem), and say it: `--after cleaning --times 2`. Of deep cleanings, count the first in that time, and then only those that came 24 hours or more after the one before: three in one day are `--after deep_cleaning --times 1`. After an ink flush, say `--after ink_flush`. When the answer has a `first`, tell the user that before the step. `printerkit maintain how ACTION` gives where to start it (web page path, panel path), its cost, and where in the manual that is stated.

## Starting an action

```bash
printerkit maintain list                      # actions, tiers, costs
printerkit maintain nozzle_check [--printer NAME]
printerkit maintain guided cleaning           # opens the printer's web page and gives the path to click
```

- Every action that uses paper or ink asks the user first; ink flush needs a reply that names it ("yes, ink flush"). A complaint ("it's streaky") is never an order: propose the next rung and let the guard ask.
- On Canon printers registered with their host, the action can start directly once the web page has been probed (`printerkit maintain probe`). Otherwise use `guided`: the user clicks, you tell them exactly where.
- The printer's web page may need its administrator password (often the serial number on the printer's label). The user stores it once in the keychain; never ask them to type it into the chat.

## Things done by hand

Refilling, clearing a jam, cleaning rollers, replacing the maintenance cartridge, resetting the ink-level counter on the panel: find the manual page (`printerkit manuals search "refill ink"`), then give the user the manual's own words one step at a time, with its picture (`printerkit manuals show PAGE` returns both). After a refill on an ink-tank printer, the level counter must be reset on the printer's panel or the levels shown stay wrong.

## Alerts

`printerkit status` translates the printer's state reasons. Ink levels on tank printers are estimates; say so. A maintenance (waste-ink) cartridge near full means order one now (`printerkit ink`).
