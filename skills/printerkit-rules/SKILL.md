---
name: printerkit-rules
description: Explain a refused print, change the user's print rules when they ask (page limit, daily budget, printable file types, words that mean paper, per-printer overrides, ask-every-time), and handle the user's displeasure after a print ("I didn't ask you to print that", "stop printing", "just print it!"). Use whenever `printerkit` refused or asked, the user asks why something did or didn't print, asks to change a limit or rule, or complains about a print.
---

# printerkit-rules

## The rules

`printerkit rules show [--printer NAME]` lists them with one line of explanation each. The main ones:

| Rule | Default | Meaning |
|---|---|---|
| `mode` | `enforce` | `ask_always`: every print asks; `deny_all`: nothing prints |
| `trigger.mode` | `printable_target` | "print report.pdf" is enough; `explicit_device` needs "printer" or "paper" in the message |
| `trigger.printable_extensions` | pdf, docx, png, jpg… | file types a "print FILE" may send without a question |
| `trigger.paper_nouns` | letter, invoice, photo… | words that mean paper on their own |
| `inference.enabled` | on | "print it / these" with no offer on record: prints when exactly one file was named, offered or just made and it is short; asks which when several; asks to confirm when none; asks when another two-sided run is unfinished |
| `inference.max_pages` | 10 | a longer file is confirmed, never inferred |
| `limits.max_pages` | 20 | printed pages (× copies) per request before asking |
| `limits.pages_per_day` | 100 | across sessions |
| `maintenance.by_name_is_yes_up_to_tier` | 0 | every ink-using maintenance action asks |

Each printer can override any rule: `--printer NAME` on `rules set`.

## Changing a rule because the user asked

Run one command, with the user's words:

```bash
printerkit rules set limits.max_pages 50 --because "raise the page limit to 50"
printerkit rules set limits.max_pages 60 --printer laser --because "..."
printerkit rules add-extension epub --because "..."
printerkit rules set mode ask_always --because "always ask me before printing"
```

A stricter change applies at once. A looser one applies at once only when the user's own message states it (the value and a rule word); otherwise the command is refused with a question to relay ("Change your print rules: … ? Reply yes or no"), and the user's yes lets the same command through. Never edit the rules files yourself. `printerkit rules log` shows every change and the words behind it.

## A refused print

Relay the one sentence the refusal gave you, as the last line, and stop. Its "always" option is the rule change; if the user answers "always", the guard applies it.

`printerkit rules test "print the results"` shows what a sentence would do, to explain a refusal.

## The user is unhappy that something printed

The guard has already cancelled the session's unfinished jobs and paused printing; it tells you the facts and one proposed change. Reply in at most three sentences: apologise once, say why it printed in plain words (from `printerkit explain`), and offer exactly the proposed change. Do not print anything until they say "resume printing".

## "Just print it!"

The yes goes through. After it prints, offer once the change that would have avoided the question ("raise your page limit from 20 to 50?"), then drop it if they decline.
