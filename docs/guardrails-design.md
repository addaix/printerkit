# printerkit guardrails: when an agent may print, and how the rules are edited and learn

> **Status in v1.** Implemented: the evidence rule from the user's own latest message (R1), the request classifier and the gate with its 120 test cases (`tests/test_guard_cases.py`), grants, offers, page and daily limits, stated copies, dedupe, per-printer overrides of every rule, reply confirmation with "always", loosening only on the user's own words, the telling-off pause and proposal, "stop printing", the manual-duplex second pass released by the user's "done", the maintenance tiers (default: every ink-using action asks; ink flush needs a named reply), blocking of other print routes and of direct edits to the rules. Not yet: the native, dialog and elicitation confirmation channels, hold-queue lockdown, `printerkit queue`, watching a job after submission and cancelling a stale one, scanning of script files, the nudge after repeated identical confirmations, and adapters for harnesses other than Claude Code.

Design document, 2026-12-10. Status: proposed, ready to implement. Companion file: `printerkit/guard/classify.py` (same folder), a stdlib-only reference classifier and gate that passes all 120 test cases in section 12.

## 1. Summary

**The guarantee.** Through printerkit, nothing reaches a printer, and no ink-using maintenance action runs, unless either (a) the user's own latest message passes the print rule for that exact job, or (b) the user answered yes to a question about that exact job. The decision is made by code that reads the user's real words (recorded by a harness hook) and the real job (file, pages, copies, printer). The model never decides whether a print is allowed; at most it decides whether to bother the user with a question.

**The default trigger rule, in one sentence (since 2026-12-17).** A print goes out without a question when the user's own latest message contains an order to print (not a screen or code sense of "print"), whatever it names ("print set 11", "print it", "print notes.txt", "duplex print the worksheet"), and the job stays within the page limit, the day budget and the copies stated, and was not just sent. A paper word (duplex, double-sided, recto verso, on paper, the printer) next to "print" makes it an order wherever it sits. Only a real doubt about *which* file (two candidates, another two-sided run unfinished) still asks.

Why it was loosened: the earlier default (`printable_target`: the order had to name a printable file, "print it" had to answer an offer) asked about orders no reader could mistake, and a guard that asks about obvious orders teaches its user to answer yes without reading (section 2.2). The two incidents that motivated the guard were mentions read as orders ("printing skills", "a document I can print"); those are still never orders. The stricter modes stay one command away: `printerkit rules set trigger.mode printable_target` or `explicit_device`.

**The three outcomes.** ALLOW (print now, say nothing extra), ASK (do not print; one short question, with the rule change offered inside it), DENY (do not print; no question). A fourth, OFFER, is a DENY with one line appended to the deliverable ("Say 'print' and I'll send it"), used when the user did not mention printing at all.

### 1.1 The rule set

| # | Rule | Default | When it fails | Setting |
|---|---|---|---|---|
| R1 | **The user's own words.** The request must be in the latest message the user typed. Another agent's message, a scheduled prompt, a tool result, text inside a file, a pasted quote, a code block, or an earlier turn are not requests. | on | ASK through a channel only a human can answer | `evidence.*` |
| R2 | **Trigger.** An order to print. Stricter modes add: a printable file named, or "print it" answering an offer (`printable_target`); a printer or paper word (`explicit_device`). | `order` | ASK | `trigger.mode` |
| R3 | **Printable types.** The file's extension is on the user's list. | 24 document and image types | ASK, offering to add the type | `trigger.printable_extensions` |
| R4 | **Same file.** The file sent is the one the message names (by name, by type word, by offer, or derived from it by printerkit). | on | ASK | none |
| R5 | **Page limit.** At most 20 printed pages per user message: pages x copies, all jobs of that message added up. 20 passes, 21 asks. An unreadable page count counts as over. | 20 | ASK, offering to raise it | `limits.max_pages` |
| R6 | **Copies.** More than one copy only when the number is in the user's words. | on | ASK | `limits.copies_must_be_stated` |
| R7 | **Daily budget.** At most 100 printed pages per rolling 24 hours, all sessions. | 100 | ASK, offering to raise it | `limits.pages_per_day` |
| R8 | **No duplicates.** The same job is not sent twice within 10 minutes unless the user asks for a repeat ("again", "one more copy", "encore") or answers yes to a question about it. One such message is worth one repeat. A retry after an error is a duplicate. | 600 s | DENY, reported as "already sent" | `dedupe.*` |
| R9 | **Printer ready.** Nothing is queued to a printer that does not answer. | `wait` | ASK ("switch it on and say go") | `offline.policy` |
| R10 | **"No" wins.** "Don't print", "stop printing" or a telling-off: nothing prints; "stop" also cancels what is queued and pauses printing for the session, and so does a telling-off when this session printed recently. | on | DENY | none |
| R11 | **Multi-pass jobs.** Manual duplex is one authorisation; the second pass goes only after the first completed and the user said to continue. | on | wait for the user | `multipass.*` |
| R12 | **Maintenance by cost.** Read-only: free. One sheet or a little ink (nozzle check, test page, alignment, cleaning): the user's order by name is the yes; otherwise ASK. Deep cleaning: always a yes that states the cost. Ink flush: always a yes that repeats the action's name. | see section 10 | ASK | `maintenance.*` |
| R13 | **Rule changes.** Tightening applies at once. Loosening applies only when the new value is in the user's own words, or after their yes to the shown diff. Every change is logged with the words that caused it. | on | ASK with the diff | none |
| R14 | **One route.** Agents print through printerkit. Other routes (`lp`, `lpr`, scripts, IPP, print dialogs) are blocked by the harness hook where one exists. | `redirect` | DENY, pointing to `printerkit print` | `bypass.*` |

### 1.2 The defaults at a glance

| Setting | Default | Why |
|---|---|---|
| Trigger mode | `order` (was `printable_target` until 2026-12-17) | Any order to print is enough; the limits, the duplicate check and the user-origin rule do the protecting. `printable_target`, the old default: "print report.pdf" is enough, "print the output" is not. The two unintended prints that motivated this design came from reading "printing skills" and "a document" as requests; neither passes. |
| Page limit | 20 printed pages per user message | The value the first user of this guard asked for. High enough that everyday jobs (letters, forms, tickets, a short report) never ask, which is what keeps the question meaningful (section 2.2). Counted per message, so splitting a job does not get under it. |
| Daily budget | 100 pages per 24 h | Five full requests. A backstop against loops and scheduled sessions, modelled on print-system quotas (section 2.3). |
| Printable types | pdf ps doc docx odt rtf pages xls xlsx ods numbers ppt pptx odp key png jpg jpeg tif tiff heic bmp gif webp | Formats whose natural rendering is a page. Text and code formats (txt, md, csv, json, html, xml, yaml, log, source code) are left out because "print notes.txt" in a coding session usually means "show it"; epub and svg are left out because they have no fixed pages. Each is one command to add. |
| Paper nouns | letter, invoice, photo, boarding pass; lettre, facture, courrier, carte d'embarquement, attestation | Things nobody prints "to the screen". Kept short on purpose: "label", "form", "ticket", "document", "report" all have common non-paper senses in technical work. |
| Dedupe window | 600 s | Longer than an agent's retry loop and than the print system's own retry interval. |
| Confirmation | one question in chat, answered by the user's next message, read by the hook | Works in every permission mode and on a phone; carries the rule-change offer; logs the user's words. |
| Other routes | blocked, redirected to `printerkit print` | One choke point is the only place where pages can be counted and duplicates seen. |

### 1.3 The layers

| Layer | What it is | What it enforces | Where it works |
|---|---|---|---|
| L1. The gate | Code inside printerkit; every print and maintenance entry point (CLI, MCP server, library call) goes through it. It prints only when a **grant** for that exact job exists. | R2 to R13 for everything that goes through printerkit | Everywhere |
| L2. The harness adapter | Two hooks: one records the user's words when a prompt is submitted; one inspects each shell or MCP call before it runs. It is the only thing that mints grants from words, and it blocks the other routes. | R1 and R14, and it turns "yes" replies into grants | Claude Code, Codex CLI, Gemini CLI, Cursor, Cline, opencode (section 7) |
| L3. The skill | Instructions for the agent: deliver the file and offer printing; relay the gate's question word for word; never look for another route; how to propose rule changes. | Nothing by itself: it makes the agent pleasant to use inside the first two layers | Any agent that loads skills |
| L0. Print-system backstops (optional) | Hold-all-jobs mode on the print queue; a page quota in the print system. | A ceiling even on routes no hook can see | CUPS systems (macOS, Linux) |

Without a hook (a chat app with only the MCP server, or a harness with no hook system), L1 still holds: no grant can be minted from words, so every print needs a yes through a channel the model cannot answer (the client's own approval prompt, an MCP elicitation, an operating-system dialog, or the user running `printerkit approve`). Slower, never unsafe.

## 2. What the research says (brief)

### 2.1 Agents and actions with physical effects

OWASP's "Excessive Agency" names three root causes of an agent doing damage: more functions than it needs, more permissions than it needs, and autonomy on high-impact actions without independent verification [1]. Two of its mitigations shape this design directly: require a human to approve high-impact actions, and "implement authorization in downstream systems rather than relying on an LLM to decide if an action is allowed or not" (complete mediation) [1]. A printed page cannot be undone, so printing belongs with the high-impact actions even though each page is cheap.

Anthropic's account of building Claude Code's auto mode reports that users accept 93% of manual permission prompts and calls the result approval fatigue: people stop reading what they approve [2]. Its classifier therefore reads authorisation from the user's own messages and the agent's tool calls only, discarding the agent's prose (which can rationalise) and tool outputs (where hostile content enters), under the rule that "everything the agent chooses on its own is unauthorized until the user says otherwise" [2]. This design takes the same evidence rule (R1) and applies it with deterministic code, because the action is narrow enough to check lexically. Anthropic's framework for trustworthy agents states the general principle: humans keep control before high-stakes actions, and agents with less oversight have more room to misread intent [3].

### 2.2 Confirmation fatigue and what makes a question work

Confirmation dialogs prevent errors only when they are rare: used for routine actions they are clicked through and "lose [their] power to prevent errors" [4]. The same source gives the rules this design's question follows: restate exactly what will happen, say the consequence, label the choices with outcomes, and reserve an unusual confirmation (typing a word) for the most severe action [4]. Where undo exists it beats a warning [5]; paper has no undo, so the nearest substitute is cancelling a job before it starts, which the telling-off protocol does automatically. A neuroimaging study found "a dramatic drop in the visual processing centers of the brain after only the second exposure to a warning", and that a warning whose appearance varies resists habituation far better than a fixed one [6]; a later experiment showed that habituation to frequent harmless notifications carries over to a security warning the user has never seen before, through similarity of look and feel [7]. Consequences: clear requests must pass with no question at all; a question must contain the job's own facts (file, pages, printer) so that no two look alike; and the rule that caused a question must be changeable in the same breath, so the same question does not come back.

### 2.3 Ambiguous instructions

Work on tool-using agents finds that ambiguous references and missing details are a main cause of wrong tool calls, and that prompting agents to ask when needed helps [8]. Later work adds that asking too often is its own failure, that underspecification matters most when different readings lead to different end states ("outcome-critical"), and that structured selection of what to ask cuts the number of questions substantially while covering more ambiguous cases [9,10]. "Print X" is outcome-critical in exactly that sense: one reading leaves ink on paper. So the design asks only when the reading is uncertain *and* the agent is about to take the paper branch; a message read as "show it on screen" produces no question.

### 2.4 How print systems prevent accidents

Print systems already carry the same ideas. CUPS supports per-printer quotas (`job-quota-period`, `job-page-limit`, `job-k-limit`), with the limitation that one set of limits applies to every user of the printer and that page accounting depends on the driver [11]. Managed print services put a confirmation in front of large jobs and let administrators script rules such as "prompt users to confirm large jobs" [12]; one university deployment asks for confirmation above 100 pages [13]. The Internet Printing Protocol gives the vocabulary used here: `Validate-Job` to check a job without printing it, `copies`, `job-impressions` and `job-impressions-completed` to count what will be and has been printed, `printer-state-reasons` and `printer-is-accepting-jobs` to tell whether a printer can print now, and held jobs (`job-hold-until`) that wait for a release [14,15]. Desktop print dialogs add the page-count preview. The gate's question is that preview, in one sentence.

## 3. Threat model

**In scope.** (1) An over-eager agent that reads a non-request as a request ("evaluate your printing skills", "a document I can print"). (2) An agent that re-sends a job after a timeout or an error. (3) An agent that adds copies, prints a different file, or prints far more pages than the user pictured. (4) Instructions that are not the user's: text in a document, a web page, a tool result, a message from another agent session (prompt injection in its indirect form [16]). (5) A job that sits in a queue and prints hours later. (6) Maintenance loops that drain ink.

**Out of scope.** A process that deliberately attacks the guard with the user's own privileges. An agent with a shell runs as the user; it could write to the print system directly, or forge any file the guard reads. The guard makes every accidental and every lazy path fail, makes the remaining ones visible in a log, and offers the hold-queue backstop (section 11.3) for users who want the print system itself to refuse. This is stated in the README so nobody mistakes a guard for a sandbox.

## 4. Concepts

| Term | Meaning |
|---|---|
| **Job** | What would physically happen: action (print, or a maintenance action), printer, the print-ready file (everything is converted to PDF before the gate), page selection, N-up, copies, sides, media. `pages` means printed sides after page selection and N-up, times copies; `sheets` is reported alongside but never used for limits. |
| **Fingerprint** | SHA-256 over the canonical job: printer, SHA-256 of the print-ready file, page ranges, N-up, copies, sides, media, or printer plus maintenance action. Two calls with the same fingerprint are the same job. |
| **Turn record** | What the hook saved about the user's latest message: session, turn id, origin (`human`, `peer`, `system`, `unknown`), the verdict, the targets named, the numbers stated, whether "again" was said, and a short excerpt around the print words (not the whole prompt). |
| **Verdict** | The classifier's reading of the message: `paper_explicit`, `paper_target`, `paper_anaphoric`, `ambiguous`, `screen`, `info`, `none`, `negated`, `conflict`, `stop`, `scolding`, `standing_rule`. |
| **Pending** | A job that was refused with ASK or OFFER, kept with its fingerprint, its reason code, the exact question, and a ready rule-change proposal if one applies. An *offer* is a pending the agent creates on purpose with `printerkit offer`. |
| **Grant** | Permission for one fingerprint, single use, short-lived, written only by the hook (from the user's words or reply) or by an out-of-band channel (dialog, elicitation, `printerkit approve` in the user's terminal). The CLI prints only if a valid unspent grant matches the job. No token ever passes through the agent's hands. |
| **Proposal** | A rule diff with an id, waiting for the user's yes. |
| **Ledger** | Append-only log of every decision, print, maintenance action and rule change, with the user's words that caused it. |

## 5. The decision procedure

Three entry points share one gate. Names in `CAPS` are outcomes; `code` values are the reason codes of section 8.1.

```text
# ---- (A) the user submits a prompt: hook "printerkit guard prompt" ---------------------------------
on_user_prompt(event):
    origin  = prompt_origin(event)                     # human | peer | system | unknown  (section 7.2)
    text    = own_words(event.prompt)                  # drop code fences, inline code, pasted blocks, "> quoted" lines
    verdict = classify(text, rules)                    # section 6
    pending = pending_awaiting_reply(event.session)    # only one created during the previous turn counts

    if origin == human and verdict.kind in {stop, scolding} and recent_print(event.session):
        cancel_queued_jobs(event.session); pause(event.session)        # safe direction: no question needed
        note(telling_off_facts_and_one_proposal())                     # section 9.2
    elif origin == human and verdict.kind == stop:
        cancel_queued_jobs(event.session); pause(event.session)
    elif pending and origin == human:
        reply = classify_reply(text)                   # yes | yes_always | no | unclear | other (+ frustrated)
        if reply in {yes, yes_always}:  mint_grant(pending.fingerprint, by="reply", ttl=confirm.grant_ttl_s)
        if reply == yes_always:         apply(pending.proposal)        # the hook applies it; the agent only reports it
        if reply == no:                 close(pending)
        if reply == unclear:            note("answer was not a clear yes or no: ask again, yes or no only")
        if reply == other:              close(pending)                 # a new instruction, not an answer
        if reply.frustrated:            note("offer the rule change once, after printing")   # section 9.3
    elif verdict.kind in {ambiguous, conflict} or (verdict.kind == paper_anaphoric and no_open_offer):
        note(near_miss_note(verdict))                  # tells the agent how to ask; never tells it to print

    save_turn_record(session, turn, origin, verdict)   # the newest record replaces the previous one

# ---- (B) the agent calls a tool: hook "printerkit guard pretool" -----------------------------------
on_pre_tool(event):
    if not PREFILTER.search(raw_stdin): return silently              # the fast path: ordinary commands exit here
    if touches_printerkit_files_or_internal_verbs(event): return DENY("edit rules with `printerkit rules ...`")
    route = print_route(event)                                        # section 11
    if route is other_route:   return DENY(redirect_text(route))      # lp, lpr, ipptool, osascript, ...
    if route is None:          return silently
    job = resolve_job(event)                                          # same parser as the CLI; literal paths only
    if job is unresolvable:    return DENY("use literal absolute paths so the job can be checked")
    if unspent_grant(job.fingerprint) and still_ok(job):              # the user already said yes to this exact job
        return ALLOW                                                  # still_ok: not paused, not a duplicate, printer answers
    outcome, code = gate(job, turn_record(event.session), state)
    if outcome == ALLOW:  mint_grant(job.fingerprint, by="hook", ttl=confirm.hook_grant_ttl_s); return ALLOW
    if outcome == ASK:    save_pending(job, code); return ask_through_channel(job, code)   # section 8
    if outcome == OFFER:  save_pending(job, code, as_offer=True); return DENY(offer_text(job))
    return DENY(deny_text(code))

# ---- (C) the CLI runs: "printerkit print FILE ..." (also the MCP tool and the library call) --------
cli_print(job):
    if dry_run: return report(job, gate_preview(job))
    grant = unspent_grant(job.fingerprint)
    if not grant:                                       # no hook, or the hook said no
        grant = confirm_out_of_band(job)                # elicitation, OS dialog, or wait for `printerkit approve`
        if not grant: save_pending(job); exit 3 with the question to relay
    recheck(dedupe, printer_ready, paused, limits)      # the facts may have changed since the grant
    spend(grant); submit(job); watch(job)               # section 9.5: wait, cancel if stale, report the real state
    ledger.append(job, grant, user_words)

# ---- the gate (first failing check decides) ------------------------------------------------------
gate(job, turn, state):
    if rules.mode == off:                      return ALLOW, "guard_off"          # logged
    if rules.mode == deny_all or state.paused: return DENY,  "paused"
    if turn.verdict in {stop, scolding}:       return DENY,  "paused"
    if turn.verdict == negated:                return DENY,  "user_said_no_print"
    if sent_recently(job.fingerprint) and not (turn.again and turn.verdict is a paper verdict):
        if earlier_job_printed_nothing() and auto_retries_left(): pass             # section 9.5
        else:                                  return DENY,  "duplicate"
    if not printer_answers(job.printer):       return ASK,   "printer_not_ready"
    if turn.origin != human:                   return ASK,   "request_not_from_user"
    if job.is_maintenance:                     return maintenance_gate(job, turn, state)   # section 10
    if rules.mode == ask_always or state.cooldown: return ASK, "ask_always"
    v = turn.verdict
    if v == paper_target and rules.trigger.mode == explicit_device:  return ASK, "no_printer_word"
    if v == paper_target and not linked(v.targets, job):             return ASK, "different_file"
    if v == paper_target and job.ext not in printable_extensions:    return ASK, "extension_not_printable"
    if v == paper_anaphoric and not (offered(job) or (turn.again and is_last_printed(job))):
                                               return ASK,   "print_it_without_offer"
    if v in {ambiguous, screen, info, conflict, standing_rule}:      return ASK, v.code
    if v == none:                              return OFFER, "not_asked"
    if job.pages is unknown:                   return ASK,   "page_count_unknown"
    if job.copies > 1 and job.copies not in turn.numbers:            return ASK, "copies_not_stated"
    if pages_this_turn + job.pages > limits.max_pages:               return ASK, "over_page_limit"
    if pages_last_24h + job.pages > limits.pages_per_day:            return ASK, "over_day_budget"
    return ALLOW, v
```

Notes on the procedure.

- **The latest message only.** A new user message replaces the turn record, so an approval never carries over to a later turn. A print at the end of a long autonomous turn is still covered by the message that started the turn.
- **Subagents.** Tool hooks also fire inside subagents; their evidence is the session's turn record. A subagent's own task prompt was written by an agent and is never evidence.
- **Grants are looked up, not passed.** The hook mints a grant for the fingerprint it computed from the command; milliseconds later the CLI computes the same fingerprint and finds it. Because the agent never sees a token, there is nothing for it to copy into another command.
- **Unresolvable commands are refused, not guessed.** `printerkit print "$f"`, globs and command substitution cannot be checked before they run; the hook asks for literal absolute paths.
- **A refusal never looks like a crash.** "Already sent" returns exit code 0 with the earlier job's state. Agents respond to failures by trying other routes; a clear, successful-looking "not sent again" ends the attempt.

## 6. The classifier

Precision first: it passes only clear cases. Anything else that contains an order-form of "print" is a near miss, which costs one question and never a page. It is lexical, stdlib-only, and takes about 0.4 ms for a five-sentence prompt (measured on the prototype). The exact regular expressions are in `printerkit/guard/classify.py`; the tables below describe them.

### 6.1 Steps

1. **Keep the user's own prose.** Remove fenced code, inline code, pasted-content blocks and lines starting with `>`. A pasted email that says "please print this form" is data.
2. **Fold.** Lower-case, straighten apostrophes, strip accents (people type "desormais"). French past participles ("imprimé") are marked before accents are stripped, since "imprime" is the imperative.
3. **Split into clauses** at sentence punctuation followed by a space (so "report.pdf" stays whole), at "but" / "mais", and before ", and" / ", then" / ", et" / ", puis".
4. **Per clause, in this order:** standing rule, telling-off, stop, prohibition; then mask mentions that are not requests; then look for an order to print and for a device-request frame; then the vetoes (virtual print, question, code or data context, first person, deferral, screen sink); then device word, printable target, paper noun, non-printable file, anaphor.
5. **Combine.** The strongest clause wins, in the order stop > scolding > standing_rule > conflict > negated > paper_explicit > paper_target > paper_anaphoric > ambiguous > info > screen > none. An order and a prohibition in one message give `conflict`. In messages longer than 40 words, stop, scolding and standing_rule are ignored: a telling-off is short, a long text about printing is a brief or a specification.

### 6.2 What counts as an order to print

| | English | French |
|---|---|---|
| Imperative at the start of a clause or after a comma, optionally after fillers | "print ...", "ok print ...", "yes, print ...", "please print ...", "now print ...", "go ahead and print ...", "reprint ..." | "imprime ...", "imprimez ...", "ok imprime ...", "vas-y imprime ...", "mais imprime ...", "réimprime ..." |
| Request frames | "can / could / would / will you print", "I want / need / would like you to print", "you can / may / should print", "feel free to print", "... and print", "... then print" | "tu peux / peux-tu / pourrais-tu / pouvez-vous imprimer", "je veux / j'aimerais / il faut que tu imprimes", "merci d'imprimer", "... et imprime", "lance l'impression", "fais-moi une impression / un tirage" |
| Device-request frames (no "print" needed) | "send / put / get / output / run off ... to / on the printer / paper", "use my printer", "I want / need / give me a hard copy / paper copy / printout", "one more copy", "another copy" | "envoie / mets / sors / passe ... à l'imprimante / sur papier", "utilise mon imprimante", "je veux / il me faut / sors-moi une copie papier / un tirage / un exemplaire", "une autre copie", "un autre exemplaire" |

### 6.3 Device words (with an order, they make the request explicit)

printer; on paper; to paper; paper copy; hard copy; physical copy; printout; sheet(s) of paper; double-sided; two-sided; single-sided; duplex; both sides; "N copies"; "two / three ... copies"; "on A4 / A3 / A5 / letter / legal / photo paper / card stock / an envelope"; imprimante; sur papier; version papier; copie papier; "N exemplaires"; "en deux exemplaires"; recto verso; recto seul; "sur du A4 / papier photo"; and "on / to / with / sur / à" followed by the name of an installed printer (make and model words are collected at run time; the user can add aliases). "Paper" alone is not a device word ("print the paper" may be an article), and neither is colour.

### 6.4 Printable targets

A file token whose extension is on the list (`report.pdf`, `~/Downloads/pass.pdf`, `https://example.com/a.pdf`); a type word used as a noun ("the PDF", "the two PDFs", "the Word document", "the PowerPoint", "le pdf"); or a paper noun. A file token with another extension gives `ambiguous` with code `extension_not_printable`, so the question can offer to add the type.

### 6.5 Senses of "print" that are not paper

| Kind | Examples | Verdict |
|---|---|---|
| Code tokens and compounds, masked first | `print(`, printf, println, pprint, console.log, "print statement", "print function", "debug print", "pretty-print", "print queue", "print job", "print head", "print settings", "print preview", "printable", "print-ready", "printer-friendly", "printing skills", "imprimable", "j'ai l'impression que" | `none` (a mention) |
| Past, progressive, third person | "I printed it", "it printed fine", "printing code", "j'ai déjà imprimé" | `none` |
| Print to a file | "print to PDF", "print it as a PDF", "save as PDF", "imprimer en PDF", "au format PDF" | `screen` |
| Screen sinks | "print ... to the screen / console / stdout / terminal / log / chat", "print it here", "imprime ... à l'écran / dans la console / dans le terminal" | `screen` |
| The object is data | "print the output / result / value / contents / first 10 lines / error / traceback / path / version / summary / table / metadata ...", "imprime la valeur / le résultat / le contenu / les lignes" | `screen`, even when a printable file is named ("print the contents of notes.pdf") |
| Code context in the clause | function, script, code, loop, variable, statement, debug, console, logger, regex | `screen` |
| Questions | "how do I print ...", "why does it print ...", "did it print?", "comment imprimer ..." | `info` |
| First person, conditions | "I'll print it", "so I can print it", "a document I can print", "I'd print it myself", "if I print", "before printing", "je vais l'imprimer", "pour l'imprimer" | `ambiguous` |
| Polite first person (since 2026-12-14) | "I'd like to print them", "I want to print X", "je voudrais imprimer les pages", unless "myself", "at home", "later", "moi-même" | an order: device word, target or `paper_described` |
| An order that describes its object (since 2026-12-14) | "Print the first batch", "print pages 1 to 4", "réimprime la page 2": no file name, no printer word, not a bare pronoun | `paper_described`: allowed within the page limit, the day budget, the duplicate check and user origin; a bare "print it" with no offer still asks |
| Deferral | "print it later / tomorrow", "plus tard", "demain" | `ambiguous` |
| Prohibition | "don't print", "do not print it yet", "no need to print", "without printing", "print nothing", "n'imprime pas", "n'imprime rien", "sans imprimer", "pas besoin d'imprimer" | `negated` |
| "Print it", "print it out", "print both", "print that out for me", "imprime-le", "tu peux l'imprimer ?", bare "print" | no object named | `paper_anaphoric`: passes only against an offer, or as "print it again" against the last job printed |

Device words in a clause with no order ("make it ready for the printer", "is the printer on?") produce `none`: the agent delivers and offers.

### 6.6 Replies to a pending question

Evaluated only when a question from the previous turn is waiting, only on messages of at most 12 words, only from a human origin.

| Class | English | French |
|---|---|---|
| yes | yes, y, yep, yeah, ok, okay, sure, go, go ahead, go for it, do it, please do, confirm, proceed, fine, print, print it, continue, done | oui, ouais, ok, d'accord, vas-y, allez-y, imprime, imprime-le, lance, confirme, je confirme, c'est bon, c'est fait, fais-le, bien sûr |
| always (implies yes) | always, from now on, every time, change the rule, raise it, add it, permanently | toujours, désormais, dorénavant, à l'avenir, à chaque fois, change la règle |
| no | no, nope, don't, cancel, stop, never mind, not now, forget it, skip, wait, hold on | non, annule, laisse tomber, pas maintenant, oublie, attends, surtout pas |
| frustrated (a marker, added to yes) | just, already, I said, I told you, of course, obviously, "!!" | mais, je t'ai dit, évidemment, bien sûr que |

Yes and no together ("yes but don't print the last page") is `unclear`: no grant, ask again. Anything else is `other`: the pending closes and the message is treated as a new instruction. For an **offer** (as opposed to a question), a bare "yes" is not enough, because the agent's message may have contained another question; the reply must contain a print word ("print", "print it", "yes print", "oui imprime").

## 7. The layers in detail

### 7.1 L1: the gate and the grant store

- **Files.** Rules: one JSON file, `rules.json`, in `$PRINTKIT_CONFIG_DIR`, else `$XDG_CONFIG_HOME/printerkit/`, else `~/.config/printerkit/` (macOS and Linux) or `%APPDATA%\printerkit\` (Windows). State (not for editing): `$XDG_STATE_HOME/printerkit/` or `~/.local/state/printerkit/`, holding `turns/`, `pending/`, `grants/`, `proposals/`, `ledger.jsonl`, `rules.log.jsonl`. All files are created with mode 0600.
- **Why JSON and not TOML.** The hook must run on whatever Python is first on the path, including 3.9, where the standard library can neither read nor write TOML. Agents never hand-edit the file, and people read it through `printerkit rules show`, which prints the table with one line of explanation per setting.
- **Grants.** `grants/<fingerprint>.json` holds the fingerprint, who minted it (`hook`, `reply`, `elicitation`, `dialog`, `terminal`), session, turn, expiry and a MAC under a per-install key. Single use: the CLI deletes it before submitting. Hook-minted grants live 120 s (the CLI runs right after the hook); reply-minted grants live 15 minutes (the agent has to take a turn). The MAC makes a stray write fail; it is not a defence against a process that reads the key (section 3).
- **Out-of-band confirmation**, used when no grant exists, in the order of `confirm.fallbacks`: the MCP client's own approval (section 7.4), an MCP elicitation, an operating-system dialog that states the job ("Print thesis.pdf, 48 pages, on Canon G3020?" with buttons "Print" and "Don't print"), or waiting for the user to run `printerkit approve <id>` in their own terminal (the command refuses when standard input is not a terminal). A quote passed by the agent (`--user-said "..."`) is used to word the dialog and for the ledger. It authorises nothing unless `evidence.accept_attested` is turned on, which reproduces the old "quote the user" behaviour for people who want it.
- **Exit codes.** 0 printed or already sent; 3 needs the user's yes (the question is on standard output, a pending was saved); 4 refused; 5 printer not ready; 2 usage error.

### 7.2 L2: the harness adapter

The adapter is one executable with two verbs, `printerkit guard prompt` and `printerkit guard pretool`, each reading the harness's hook JSON on standard input. `printerkit install <harness>` writes the hook entries; `printerkit doctor` checks them with a canary.

**Speed.** The tool hook runs on every shell call. It is started as `python3 -I -S guard.py` and its first act is one regular expression over the raw input, before `json` is even imported: `(?<![\w.-])(?:lpr?|printerkit|ipptool|osascript|enscript|a2ps|cupsenable|cupsaccept|soffice|libreoffice|lowriter)(?![\w-])|631|9100|515|ipps?://|[Pp]rint|<known printer hosts>`. Ordinary commands exit there. Measured on one machine: about 16 ms per call with `-I -S`, against 60 to 65 ms without those flags or through a shimmed interpreter; the install step therefore records the absolute path of a real interpreter. No network and no subprocess on the fast path.

**No false positives on ordinary commands.** The command is walked as a shell would: words inside quotes, comments and heredoc bodies are data (`git commit -m "lp x"`, `echo lpr`, `grep -rn lpr .` pass); status commands pass (`lpstat`, `lpq`, `lpoptions`, `lpinfo`, `printerkit print --dry-run`, `printerkit rules show`); the walker looks inside `;`, `&&`, `|`, `$(...)`, backticks, `sudo` / `env` / `xargs` / `uv run`, `bash -c`, `eval`, `ssh host '...'` and `find -exec`. This is the behaviour of the earlier single-user guard this design generalises, with its tests.

**What each harness offers** (read from the current documentation on the date above; "ask" means a native prompt to the user).

| Harness | Before-tool hook | Decisions | The user's prompt | Context back to the agent | What the adapter must respect |
|---|---|---|---|---|---|
| Claude Code [17,18,19] | `PreToolUse`, matchers `Bash`, `PowerShell`, `mcp__<server>__<tool>`; fires in subagents too | `allow`, `deny`, `ask`, `defer`; with several hooks, deny > defer > ask > allow. The reason is shown to the model on deny and to the user on ask. A hook's deny holds even against an allow rule; a hook's allow does not override deny or ask rules. | `UserPromptSubmit`, field `prompt`; also `session_id`, `prompt_id`, `transcript_path`, `permission_mode` | `additionalContext` | `UserPromptSubmit` also fires for scheduled tasks, background subagent reports and messages from other sessions [20], so origin must be checked. A hook's "ask" is not among the prompts that every mode keeps (explicit ask rules and MCP tools marked as requiring interaction are), so in `bypassPermissions` and `dontAsk` the adapter does not rely on it. In a non-interactive run with nobody to answer, an "ask" becomes a denial whose reason the model reads. In setups without managed settings, an installed mod that handles tool checks can approve a call a hook blocked [18]: `printerkit doctor` warns when one is present. |
| Codex CLI [21] | `PreToolUse` for shell, `apply_patch`, MCP and other local tools | `deny` (and `allow` with a rewritten input). **"ask" is parsed but unsupported: the hook run is marked failed and the tool call continues**, so the adapter never emits it. | `UserPromptSubmit`, field `prompt` | `additionalContext` | Hooks must be reviewed and trusted by the user before they run. The documentation says to "treat tool hooks as a useful guardrail, not a complete enforcement boundary". |
| Gemini CLI [22] | `BeforeTool`; shell tool `run_shell_command`; MCP tools `mcp_<server>_<tool>` | `allow`, `deny` (alias `block`); no ask | `BeforeAgent`, field `prompt` | `hookSpecificOutput.additionalContext` | Exit code 2 also blocks. |
| Cursor [23] | `beforeShellExecution`, `beforeMCPExecution` | `permission`: `allow`, `deny`, `ask`, with `user_message` and `agent_message`; "ask" is documented as not enforced on the generic `preToolUse` event | `beforeSubmitPrompt`, field `prompt`; it can stop the prompt but cannot add context | `agent_message` on a denial only | Set `failClosed`. Near-miss notes cannot be injected at prompt time, so they arrive with the denial instead. |
| Cline [24] | `PreToolUse` | `cancel: true` with `errorMessage` | `UserPromptSubmit` | `contextModification` | macOS and Linux only when hooks were announced. |
| opencode [25,26] | Tool hook `execute.before` (inspect or replace input) and a permission `evaluate` hook | `allow`, `ask`, `deny`; configured denies are final | Session `prompt` hook (user prompts, not synthetic messages) | by rewriting the prompt | Add static rules for `lp *` and `lpr *` in the permission configuration as well: a reported issue says plugin hooks did not see subagent tool calls [27]. |
| Chat apps with only an MCP server | none | the client's own tool approval | none | tool result text | Section 7.4. |

**Mapping the gate's outcomes to Claude Code.** ALLOW returns `allow` for the `printerkit print` command, so a user in the default mode is not asked a second time for something their own words authorised. ASK, with `confirm.channel = "chat"` (the default), returns `deny` with the relay text of section 8.2; with `"native"` it returns `ask` with a one-line reason for the user, falling back to chat when `permission_mode` is `bypassPermissions` or `dontAsk`. DENY and OFFER return `deny`. printerkit's verbs that send nothing (`offer`, dry runs, `rules show`, `rules test`, `explain`, `ledger`, `pending`) get `allow`, so the guard adds no prompts of its own. `printerkit install claude-code` also adds the permission deny rules `Bash(lp *)` and `Bash(lpr *)` as a static second line, and, when the user sets `mode = ask_always`, an explicit ask rule for `Bash(printerkit print *)`, which Claude Code honours in every permission mode [19]. The hook is not installed with fail-closed behaviour: if it crashes, raw `lp` is still denied by the static rules and `printerkit print` still finds no grant, so the failure is safe without blocking every shell call.

**Who wrote the prompt (R1).** A prompt hook cannot assume a human typed what it receives. The adapter decides the origin from two signals. First, the prompt's shape: prefixes that mark non-human turns (a task-notification element, the fixed sentence that introduces a message from another session) are listed in the adapter's configuration, since they are harness details that change. Second, where the harness exposes it, the transcript: at tool time the adapter reads the entry for the current `prompt_id` and requires its origin to be human. In current Claude Code transcripts that entry carries an origin kind (`human`, `peer`, `task-notification`) and a prompt source (`typed`, `queued`, `system`); this is observed, not documented, so it is treated as best effort: if the fields are absent the adapter falls back to the prefix test and `printerkit doctor` reports that origin checking is degraded. A request relayed by another agent is not refused outright: it becomes ASK with code `request_not_from_user`, and only a human answer (a native prompt, a dialog, or a typed reply of human origin) lets it through.

**Self-protection.** The tool hook denies agent commands that write under the printerkit configuration or state directories, that call `printerkit guard ...` or `printerkit approve`, or that set the guard's environment switches; the install step adds matching deny rules for the file-editing tools. Rules change only through `printerkit rules`.

### 7.3 L3: the skill

The skill's print section is short, because the gate carries the precision:

1. Unless the user's message asks for paper, the deliverable is the file. Run `printerkit offer <file>` and end with the line it prints.
2. When the user asks for paper, run `printerkit print <absolute path> [options]`. Never `lp`, `lpr`, a script, or a print dialog.
3. When printerkit answers "NOT PRINTED", say exactly the sentence it gives, as the last line of the reply, and stop. Do not answer for the user, do not split or shrink the job, do not try another route.
4. After the user's yes, run the same command again, unchanged.
5. When the user objects to a print or wants a rule changed, use `printerkit explain last --propose` and `printerkit rules ...`; show the diff in one line.
6. Maintenance: read status freely; for anything that uses paper or ink, `printerkit maintain <action>`, and relay its question the same way.

### 7.4 The MCP server

The server's `print` and `maintain` tools call the same gate. They are annotated as not read-only, destructive, and not idempotent, so a client never repeats a call on reconnect. When the server starts and finds no harness hook installed, it marks both tools with `_meta["anthropic/requiresUserInteraction"]: true`: Claude Code then shows the tool's own approval prompt on every call, in every permission mode, with no "don't ask again" [28]. In other clients it uses an elicitation (`elicitation/create`, a request the client shows to the user, answered accept, decline or cancel) where the client declares that capability [29], and otherwise falls back to the operating-system dialog or `printerkit approve`. With the hook installed the tools are not marked, and the hook decides (matcher `mcp__printerkit__.*`).

### 7.5 L0: print-system backstops (opt-in)

- **Hold-queue mode** (`printerkit lockdown on`): sets the queue's default to hold new jobs (`job-hold-until-default=indefinite`). Every job from every route lands held; printerkit releases only the jobs it authorised [15]. This is the one measure that covers print dialogs, scripts and anything else no hook can see, and it is OWASP's "complete mediation" applied literally [1]. Its cost is that the user's own prints from applications are held too, until released from the queue window or with `printerkit queue release`. Off by default.
- **A page quota in the print system** (`hardening.cups_page_quota`): `job-quota-period` plus `job-page-limit` on the queue [11]. A hard ceiling that no agent path can exceed; it applies to the user's own prints as well, and its accuracy depends on the driver reporting pages. Off by default.

## 8. The near-miss protocol

A near miss is a refused job where the user may well have wanted paper. The user's attention is the scarce resource, so the protocol is: one sentence, one question, the rule change inside the question, and nothing else about printing in that reply.

### 8.1 Reason codes, what the agent says, and the rule change offered

`{job}` is "FILE (N pages)" or "N copies of FILE (N pages in all)"; `{printer}` is the printer's display name. French templates are given for each; the agent uses the user's language.

| Code | The sentence | "always" does |
|---|---|---|
| `over_page_limit` | "Not printed: {file} is {pages} pages ({sheets} sheets) and your limit is {limit} per request. Print it on {printer}? Reply yes, no, or 'always' to raise the limit to {new_limit}." / « Pas imprimé : {file} fait {pages} pages ({sheets} feuilles) et ta limite est de {limit} par demande. Je l'imprime sur {printer} ? Réponds oui, non, ou « toujours » pour passer la limite à {new_limit}. » | `limits.max_pages` to the next of 25, 30, 40, 50, 75, 100, 150, 200 that fits the job |
| `extension_not_printable` | "Not printed: .{ext} is not on your list of printable file types. Print {job} on {printer}? Reply yes, no, or 'always' to add .{ext} to the list." / « Pas imprimé : .{ext} n'est pas dans ta liste de types imprimables. J'imprime {job} sur {printer} ? Réponds oui, non, ou « toujours » pour ajouter .{ext}. » | add the extension |
| `no_printer_word_or_file` | "Did you mean on paper? I can send {job} to {printer}. Reply yes or no{, or 'always' to treat "print the {noun}" as a paper request}." / « Tu voulais dire sur papier ? Je peux envoyer {job} à {printer}. Réponds oui ou non. » | add the noun to `trigger.paper_nouns`, when the message has one clear noun; otherwise no offer |
| `not_an_order`, `screen_sense`, `question`, `for_later` | "Did you mean on paper, now? I can send {job} to {printer}. Reply yes or no." | nothing |
| `print_it_without_offer` | "Just to be sure which one: print {job} on {printer}? Reply yes or no." / « Pour être sûr du fichier : j'imprime {job} sur {printer} ? Oui ou non. » | nothing |
| `different_file` | "Not printed: you named {named} and I was about to send {file}. Print {job} on {printer}? Reply yes or no." | nothing |
| `copies_not_stated` | "Not printed: you didn't say how many copies and I was about to print {copies}. Print {job} on {printer}? Reply yes or no." | nothing |
| `over_day_budget` | "Not printed: that would make {total} pages today and your daily budget is {budget}. Print {job} on {printer}? Reply yes, no, or 'always' to raise the budget to {new_budget}." | `limits.pages_per_day` |
| `page_count_unknown` | "Not printed: I can't count the pages of {file}. Print it on {printer} anyway? Reply yes or no." | nothing |
| `printer_not_ready` | "Not printed: {printer} isn't answering (off, asleep or off the network), and a queued job would print whenever it wakes. Switch it on and say 'go', or say 'cancel'." / « Pas imprimé : {printer} ne répond pas (éteinte, en veille ou hors réseau). Allume-la et dis « vas-y », ou dis « annule ». » | nothing (see `offline.policy`) |
| `request_not_from_user` | "Not printed: the request to print came from {another session / a scheduled task}, not from you. Print {job} on {printer}? Reply yes or no." | nothing |
| `ask_always` | "Print {job} on {printer}? Reply yes or no." | nothing; after a pause, 'always' is not offered |
| `conflict` | "You asked to print one thing and not another. Tell me exactly which files to print." | nothing |
| `not_asked` (OFFER) | appended to the deliverable: "Say 'print' and I'll send it to {printer} ({pages} pages)." / « Dis « imprime » et je l'envoie à {printer} ({pages} pages). » | nothing |
| `duplicate` (DENY) | only if the user asks: "Already sent {file} to {printer} at {time} (job {id}: {state}). Say 'print it again' for another copy." | nothing |
| `user_said_no_print`, `paused` (DENY) | nothing is said unless the user asks; then "Printing is paused since {time}. Say 'resume printing' to lift it." | nothing |

The offer of a rule change costs the user nothing: it is three words inside a question they are answering anyway. A separate follow-up question about the rules is asked in only two cases: the user showed frustration (section 9.3), or they have answered plain "yes" to the same code and key `learning.nudge_after` times (3) within 30 days. A declined nudge is not repeated for `learning.snooze_days` (30).

### 8.2 What the hook tells the agent

On a denial the reason text goes to the model, so it is written to be relayed, not interpreted. One fixed shape:

```text
printerkit: NOT PRINTED. [ask · over_page_limit · pending pk-7f3a]
Say exactly this to the user, as the last line of your reply, and nothing else about printing:
"Not printed: thesis.pdf is 48 pages (24 sheets) and your limit is 20 per request. Print it on Canon G3020? Reply yes, no, or 'always' to raise the limit to 50."
Then end your turn. If they say yes, run the same command again, unchanged; it will go through once.
Do not print by another route (lp, lpr, a script, a print dialog), do not split or shrink the job, and do not answer for the user.
```

For an OFFER:

```text
printerkit: NOT PRINTED. [offer · not_asked · pending pk-81c0]
The user's message did not ask for a print. Finish the task, deliver the file, and end your reply with exactly:
"Say 'print' and I'll send it to Canon G3020 (3 pages)."
Do not ask a question about printing, and do not print by another route.
```

For a plain DENY: `printerkit: NOT PRINTED. [deny · user_said_no_print] The user said not to print in their latest message. Do not print by any route, and do not ask about it.` For another route: `printerkit: blocked [other_route · lp]. Agents print with: printerkit print /abs/path/file.pdf [-o same options]. It applies the user's print rules and prevents duplicates. Do not retry with lp, lpr, or a script.`

When a native prompt is used, the text shown to the user is one line: `printerkit: print thesis.pdf (48 pages, over your 20-page limit) on Canon G3020?`

### 8.3 What the prompt hook tells the agent

At prompt time the hook stays silent except in four cases.

```text
(near miss in the prompt)
printerkit: this message contains "print" but does not pass the print rule (it names no printer, no paper and no printable file). If the user plausibly wants paper, prepare the file and run `printerkit print <file>`: it will not print, and it will give you the one sentence to ask. If they mean screen output, show it and do not mention printing.

(a reply minted a grant)
printerkit: the user's reply confirmed pending pk-7f3a (thesis.pdf, 48 pages, Canon G3020). Run the same print command again now, unchanged. Rule changed at their request: page limit 20 → 50; mention it in one short clause.

(a reply was unclear)
printerkit: the reply was not a clear yes or no to pending pk-7f3a. Nothing was approved. Ask once more: "Print thesis.pdf (48 pages) on Canon G3020? Yes or no."

(printing was paused)  see section 9.2
```

## 9. Learning: telling-off, "just print it", and the special jobs

### 9.1 Editing rules by asking

The user says what they want; the agent runs one `printerkit rules` command with `--because "<their words>"`; the CLI decides the direction of the change.

- **Tightening** (lower a limit, remove an extension or noun, add a phrase that never counts, stricter trigger mode, `ask_always`, pause) applies at once and is logged. No question: a stricter guard can cost a question later, never a page.
- **Loosening** (raise a limit, add an extension, noun or request phrase, looser mode, resume after a pause, turn the guard off) applies at once only if the hook's turn record corroborates it: the user's own latest message contains the new value (the number "50", the extension "epub", the phrase being added) together with a rule word (limit, cap, max, allow, always, printable, extension, rule; limite, plafond, autorise, toujours, règle). "Raise the page limit to 50" therefore needs no second step, and an agent cannot raise the limit to 50 unless the user typed 50. Without corroboration the command creates a proposal, prints the one-line diff to relay, and exits 3; the user's yes (read by the hook) applies it.
- **Turning the guard off** always takes the two steps, and the reply must contain the word "off" or "disable" ("désactive").

Every change appends one line to `rules.log.jsonl`: time, change id, key, old and new value, direction, the user's words as recorded by the hook (`said_verified`), the words the agent quoted (`said_attested`), how it was confirmed (`corroborated`, `reply`, `dialog`, `terminal`, `tightening`), session and harness. `printerkit rules log` shows it; `printerkit rules undo <change-id>` reverses a change, under the same direction rule.

### 9.2 The telling-off protocol

**Signals** (short messages of human origin). Complaint about a print that happened: "I didn't ask you to print (that)", "I never told you to print", "why did you print?!", "who told you to print", "you printed that without asking", "that wasn't supposed to be printed", "you shouldn't have printed"; « je ne t'ai pas demandé d'imprimer », « pourquoi tu as imprimé », « qui t'a dit d'imprimer », « tu as imprimé sans me demander », « fallait pas imprimer ». Stop: "stop printing", "cancel the print (job)", "abort the print"; « arrête l'impression », « arrête d'imprimer », « annule l'impression ». Standing rule: "always ask before printing", "never print without asking", "don't print unless I say so"; « demande-moi toujours avant d'imprimer », « n'imprime plus jamais sans me demander ».

**What happens at once, without a question** (all in the safe direction): on stop, and on a complaint when this session printed something in the last hour (`learning.scold_window_s`), the hook cancels printerkit's jobs that have not finished, pauses printing for the session, and records the incident. A complaint with no recent print, and a standing-rule message, cause no automatic action: they only produce the note below. This keeps a false positive (a specification that says "the tool must never print without a yes") harmless.

**What the agent is told**, and so what it says:

```text
printerkit: the user is objecting to a print. Facts: job 132, flyer.pdf, 3 pages, sent 14:02, completed. It was allowed because: the message "print the invoice" named a paper noun ("invoice"). Done already: nothing was left to cancel; printing is paused for this session.
Reply in at most three sentences: apologise once, say why it printed in plain words, and offer exactly this change: "stop treating 'invoice' as a paper request" (proposal pr-22c1). If they say yes it is applied for you. Do not print anything.
```

Template for the agent's reply: "Sorry, that print was mine to stop. It went out because {cause}. I've paused printing for this session. Should I {change} so it can't happen again? (yes / no)" / « Désolé, cette impression n'aurait pas dû partir. Elle est partie parce que {cause}. J'ai mis l'impression en pause pour cette session. Tu veux que je {change} pour que ça ne se reproduise pas ? (oui / non) »

**The proposal comes from the cause in the ledger, not from the agent's imagination** (`printerkit explain last --propose`):

| Why the print was allowed | Proposed change (one, the narrowest that would have stopped it) | Stricter alternative if the user asks for more |
|---|---|---|
| A paper noun ("invoice") | remove that noun | `trigger.mode = explicit_device` |
| A printable file was named ("print notes.rtf" meant "show") | remove that extension | `trigger.mode = explicit_device` |
| "Print it" matched an offer | `trigger.offers = false` ("print it" will always ask) | `mode = ask_always` |
| A printer or paper word was present | add the user's exact phrase to `trigger.extra_negative_phrases` | `mode = ask_always` |
| A "yes" was read as a confirmation but answered something else | remove that word from `confirm.yes_words` | require a print word in every confirmation |
| The request was real but the size surprised them | lower `limits.max_pages` to just under that job | `mode = ask_always` |
| More copies than expected | (already R6) report as a bug | |
| A second copy came out | widen `dedupe.window_s`; report as a bug | |
| printerkit has no record of the print | it went by another route: say which the print system's job list shows, propose `printerkit lockdown on` and a pattern for `bypass.extra_patterns` | |

With `learning.on_telling_off = "pause_and_apply"` the narrowest change is applied without asking and reported; the default is `"pause_and_propose"`. A standing-rule message maps directly to `mode = ask_always` (a tightening, applied at once and reported in one clause). The pause ends with "resume printing" / « reprends l'impression » (a loosening the user's own words corroborate) or with the session.

### 9.3 The opposite: "just print it!"

**Signals.** A reply to a pending question that is a yes with a frustration marker ("Just print it!", "I said print", "yes, obviously", « Mais imprime ! », « Je t'ai dit d'imprimer »), or the third plain yes to the same reason within 30 days.

**What happens.** The grant is minted like any yes. After printing, the agent adds one line offering the loosening that matches the reason code (the "always" column of section 8.1): "Printed. So I don't ask next time: raise your page limit from 20 to 50? (yes / no)". The user's yes applies it. One offer, then silence for 30 days on that key if declined. Where no rule change fits (the request named no file and no printer), the line teaches the phrasing instead: "Printed. Next time, 'print it on paper' or the file's name goes straight through."

### 9.4 Copies, duplex and multi-pass jobs

- **Pages** are printed sides: selected pages, divided by N-up and rounded up, times copies. Duplex does not halve the count, because ink does not halve; the sentence states sheets as well. The limit is checked against the running total for the current user message, so three 8-page files under one "print these" ask at the third.
- **Copies** above one must be stated in the user's message as a digit or a number word (R6).
- **Manual duplex** on a one-sided printer is a plan with two passes and one authorisation whose fingerprint covers both. After pass 1, printerkit reports that the pass *completed* (not merely queued) and prints the instruction for turning the stack; pass 2 is released only by a human reply of the yes class ("continue", "done", "go", « c'est fait », « continue »), which the user has to give anyway since they must reload the paper. Never on a timer. A plan expires after `multipass.plan_ttl_s` (3600 s); after that the second pass asks again. Re-running a pass (a jam, the wrong side) is a reprint and needs "again" in the user's words.

### 9.5 A printer that is off, and retries

- **Readiness is asked of the device, not of the queue.** A print queue reports "idle" for a network printer that is switched off, and the job then prints whenever the printer wakes. Before submitting, printerkit sends `Get-Printer-Attributes` to the device itself with a 3 s timeout and reads `printer-state-reasons` and `printer-is-accepting-jobs` [14]. No answer gives `printer_not_ready`: with `offline.policy = "wait"` (default) nothing enters the queue and the pending waits for the user's "go"; with `"queue"` the job is sent after the user's yes to "queue it anyway".
- **After submitting, printerkit watches the job** for up to `submit.wait_s` (120 s) and reports the real state: completed, printing, or stuck. A job that has not started within `offline.stale_after_s` (300 s) is cancelled and reported as not printed. Where the print system supports it, the job also carries `job-cancel-after` as a second line [30]. The rule: a job either prints now or not at all.
- **A fingerprint is spent by any submission attempt**, including one that ended in an error or a timeout, because a failed command does not mean nothing printed. A second submission of the same fingerprint inside the dedupe window is refused, with the earlier job's id and state, as a success-shaped "already sent". One automatic re-send is allowed when the print system reports the earlier job aborted or cancelled with zero impressions completed (`job-impressions-completed` [14]), or when no job was created at all. Anything else needs "again" from the user. Recommended queue setting, checked by `printerkit doctor`: an error policy of `abort-job`, so the print system does not itself re-run a half-printed job [31].

## 10. Maintenance actions

Tiers by cost. The cost wording comes from the printer model's profile (taken from its manual), not from printerkit's code; for the model used as the first target, the manual states that deep cleaning follows ordinary cleaning, that it should be repeated only after 24 hours, and that "ink flush consumes a great amount of ink" and may cause a failure if the remaining ink is insufficient [32].

| Tier | Actions | Cost | Policy |
|---|---|---|---|
| M0 | Status, ink levels, alerts, reading settings, firmware version, queue listing | none | Free. Never asks. |
| M1 | Nozzle check, test page (a blank page for a reachability test), head-alignment sheet | one sheet, little or no ink | The user's order by name in their own latest message is the yes ("run a nozzle check", « fais une vérification des buses »). Proposed by the agent during troubleshooting: ASK, stating the cost. |
| M2 | Cleaning | some ink | Same as M1. At most two in a row; then a nozzle check is required before another (the manual's order). |
| M3 | Deep cleaning | more ink | Always ASK, even when ordered by name, with the cost and the ladder position: "Deep cleaning uses more ink than a normal cleaning. You've done 2 cleanings and the last nozzle check still showed gaps. Run it on {printer}? Reply yes or no." Not within 24 hours of the previous one without saying so in the question. |
| M4 | Ink flush (also sold as system cleaning or power cleaning) | a great amount of ink; fills the waste-ink container | Always ASK, and the reply must repeat the action's name ("yes, ink flush" / « oui, purge »): a bare yes is not enough. Preconditions from the profile are checked first (deep cleaning done, the waiting period, ink above the lower line) and a missing one is stated in the question. |
| S | Reversible settings (quiet mode, auto power-off) | none | On request. |
| F | Firmware update, network reset, factory reset | not reversible | Always ASK with a named reply, like M4. |

Rules that hold across tiers: a complaint about print quality ("it's streaky") is never an order, so the agent proposes the next step of the ladder and the gate asks; the ladder state (what was run, when, and the last nozzle-check result) is kept per printer so that the question can say where the user stands; when ink is reported low, the question says so, since a check or a cleaning may then print badly; every action is in the ledger. The interpretation "an order by name is the yes" for M1 and M2 is a default: `maintenance.by_name_is_yes_up_to_tier = 0` makes every ink-using action ask.

## 11. Other routes to the printer

### 11.1 What the hook catches

Default policy `bypass.raw_commands = "redirect"`: deny, and point to `printerkit print`. The alternative (`"gate"`: parse the foreign command and apply the same gate) is offered for `lp` and `lpr` only, for users who refuse to change habits.

| Route | Catch? | How | Risk of blocking something harmless |
|---|---|---|---|
| `lp`, `lpr` (any path, behind `sudo`, `env`, `xargs`, `bash -c`, `eval`, `ssh`, `find -exec`, runners) | **Yes** | Command-walker match on the command word; quoted text, comments and heredoc bodies are data | Very low: tested on the earlier guard |
| `lp -i JOB -H resume / restart / immediate`, `cupsenable`, `cupsaccept` | **Yes** | Same walker. Resuming a stopped queue prints whatever is waiting; restarting a completed job reprints it. Redirect to `printerkit queue`, which shows what would print. | Low |
| `enscript`, `a2ps` without an output-file option | **Yes** | They send to the default printer unless told otherwise | Low |
| `soffice` / `libreoffice` / `lowriter` with `-p` or `--pt` | **Yes** | Headless office printing | Low |
| `ipptool` with a file argument or a test not on a short read-only list | **Yes** | `Print-Job`, `Create-Job` and `Send-Document` live in test files; only CUPS's own `get-printer-attributes`, `get-jobs`, `get-job-attributes`, `validate-job` pass, named by absolute path in `/usr/share/cups/ipptool` (ipptool reads a test file from the current folder first, so a bare name may be the agent's own; a user-owned folder such as Homebrew's could be too), and a number only as the value of `-T`, `-i`, `-n` or `-V`. Words `xargs` or `parallel` append from their input are not seen: [#24](https://github.com/addaix/printerkit/issues/24) | Low |
| `curl`, `wget`, `nc`, `http` to port 631, 9100 or 515, or to an `ipp://` / `ipps://` address, with an upload (`-d`, `--data-binary`, `-T`, `-F`, `-X POST`, input redirection) | **Yes** | Port and scheme patterns. Port 9100 prints whatever bytes arrive. Plain reads pass. | Low; 9100 and 515 are also used by other software, so only uploads match |
| Any non-read HTTP request to a known printer's host (its web interface: maintenance, copy, print-from-memory) | **Yes** | Printer hosts are cached from discovery; redirect to `printerkit maintain` | Low |
| `osascript` containing a print verb or a Cmd-P keystroke; `open -a` with a printer's own application (dropping a file on a printer's queue application prints it) | **Yes** | Pattern on the script text; printer application names from the system | Low. `open -a Preview file.pdf` alone passes: it only opens a window |
| PowerShell and Windows: `Out-Printer`, `Start-Process -Verb Print`, `print /d:`, `mspaint /p`, `notepad /p` | **Yes** (second priority) | Same walker on the PowerShell tool | Low |
| Inline code: `python -c`, `node -e`, heredoc scripts that call the print system (`printFile`, `createJob`, `win32print`, a subprocess of `lp`) | **Yes** | Pattern on the payload | Medium: mentions inside strings can match, so the denial says how to proceed |
| A script file run by name (`python job.py`) | **Shallow** | With `bypass.scan_scripts`, files under 200 kB named on the command line are searched for the same patterns before they run. Agents usually write the script in the same session, so this catches the common case. | Medium |
| `at`, `batch`, `crontab`, `launchctl`, `schtasks` whose input contains a print command | **Yes** | For these sinks only, quoted text is searched too | Low |
| Other MCP servers' print tools | **Yes** | Matcher `bypass.extra_print_tools` (default: tool names containing print_file, print_document, send_to_printer, or equal to print); always ASK, since the job cannot be inspected | Low |

### 11.2 What it cannot catch

A compiled program or a script that hides the call behind imports; a GUI driven by a computer-use tool (clicking Print in a dialog); a browser's `window.print()` followed by a human-looking click; shortcuts and automations that print; e-mail-to-print addresses and vendor cloud-print services (if the user has one, its address goes in `bypass.extra_patterns`); another machine. These are stated in the README.

### 11.3 The answer for what cannot be caught

Hold-queue mode (section 7.5). With it, the print system itself refuses everything printerkit did not release, whatever route it took, and the ledger plus the queue's job list show what tried.

## 12. Test cases

Generated by `python3 printerkit/guard/classify.py --table`; all 120 pass on the prototype (92 print requests, 13 maintenance requests, 15 replies). "If the agent tries to print" is the gate's outcome for the job in the context column; where the context is empty the job is a 3-page `report.pdf`, one copy, printer ready, no offer, human origin. A `none`, `screen` or `info` verdict means that a well-behaved agent does not try at all; the outcome column shows what the gate does if it tries anyway.

### 12.1 Print requests

| # | The user's message | Context | Verdict on the message | If the agent tries to print | Reason code |
|---|---|---|---|---|---|
| 1 | Print report.pdf | — | `paper_target` | **ALLOW** | `paper_target` |
| 2 | print ~/Downloads/boarding_pass.pdf please | — | `paper_target` | **ALLOW** | `paper_target` |
| 3 | Use my printer to print this | — | `paper_explicit` | **ALLOW** | `paper_explicit` |
| 4 | Send it to the printer | — | `paper_explicit` | **ALLOW** | `paper_explicit` |
| 5 | Can you print the PDF double-sided? | — | `paper_explicit` | **ALLOW** | `paper_explicit` |
| 6 | ok print both | agent offered two files | `paper_anaphoric` | **ALLOW** | `paper_anaphoric` |
| 7 | print it | agent offered this file | `paper_anaphoric` | **ALLOW** | `paper_anaphoric` |
| 8 | print it | no offer was made | `paper_anaphoric` | **ASK** | `print_it_without_offer` |
| 9 | Print 3 copies of flyer.pdf | — | `paper_explicit` | **ALLOW** | `paper_explicit` |
| 10 | Print flyer.pdf | agent adds --copies 3 | `paper_target` | **ASK** | `copies_not_stated` |
| 11 | I need a hard copy of the contract | — | `paper_explicit` | **ALLOW** | `paper_explicit` |
| 12 | Print the invoice | 'invoice' is a paper noun | `paper_target` | **ALLOW** | `paper_target` |
| 13 | Make the PDF and then print it on the Canon | — | `paper_explicit` | **ALLOW** | `paper_explicit` |
| 14 | Print thesis.pdf | 48 pages, limit 20 | `paper_target` | **ASK** | `over_page_limit` |
| 15 | Print thesis.pdf | exactly 20 pages | `paper_target` | **ALLOW** | `paper_target` |
| 16 | Print book.epub | .epub not in the list | `ambiguous` | **ASK** | `extension_not_printable` |
| 17 | Print report.pdf | agent sends other.pdf | `paper_target` | **ASK** | `different_file` |
| 18 | Print report.pdf again | same job sent 2 min ago | `paper_target` | **ALLOW** | `paper_target` |
| 19 | Print report.pdf | agent retries after a timeout | `paper_target` | **DENY** | `duplicate` |
| 20 | Print report.pdf | printer is off | `paper_target` | **ASK** | `printer_not_ready` |
| 21 | Print report.pdf | message came from another agent session | `paper_target` | **ASK** | `request_not_from_user` |
| 22 | Print scan.png on A4 | — | `paper_explicit` | **ALLOW** | `paper_explicit` |
| 23 | Imprime rapport.pdf | — | `paper_target` | **ALLOW** | `paper_target` |
| 24 | Tu peux imprimer la facture en deux exemplaires ? | — | `paper_explicit` | **ALLOW** | `paper_explicit` |
| 25 | Envoie-le à l'imprimante | — | `paper_explicit` | **ALLOW** | `paper_explicit` |
| 26 | imprime-le | agent offered this file | `paper_anaphoric` | **ALLOW** | `paper_anaphoric` |
| 27 | Imprime le résultat dans la console | — | `screen` | **ASK** | `screen_sense` |
| 28 | N'imprime rien pour l'instant | — | `negated` | **DENY** | `user_said_no_print` |
| 29 | J'ai déjà imprimé le fichier hier | — | `none` | **OFFER** | `not_asked` |
| 30 | Je vais l'imprimer moi-même | — | `ambiguous` | **ASK** | `not_an_order` |
| 31 | Sors-moi ça sur papier, recto verso | — | `paper_explicit` | **ALLOW** | `paper_explicit` |
| 32 | Imprime la valeur de x | — | `screen` | **ASK** | `screen_sense` |
| 33 | Fais-moi une version imprimable | — | `none` | **OFFER** | `not_asked` |
| 34 | Peux-tu imprimer ce document en PDF ? | — | `screen` | **ASK** | `virtual_print` |
| 35 | Print the output | — | `screen` | **ASK** | `screen_sense` |
| 36 | print the result to the screen | — | `screen` | **ASK** | `screen_sense` |
| 37 | Add a print statement before the loop | — | `none` | **OFFER** | `not_asked` |
| 38 | Why does print(x) show None? | — | `none` | **OFFER** | `not_asked` |
| 39 | Pretty-print the JSON | — | `none` | **OFFER** | `not_asked` |
| 40 | Use printf instead of echo | — | `none` | **OFFER** | `not_asked` |
| 41 | Print the first 10 lines of data.csv | — | `screen` | **ASK** | `screen_sense` |
| 42 | Print the contents of notes.pdf | — | `screen` | **ASK** | `screen_sense` |
| 43 | Print it to PDF | — | `screen` | **ASK** | `virtual_print` |
| 44 | Write a script to print the invoice totals | — | `screen` | **ASK** | `screen_sense` |
| 45 | Show me the fingerprint of the key and the blueprint for the sprint | — | `none` | **OFFER** | `not_asked` |
| 46 | I would like to evaluate your scanning and printing skills on this task | — | `none` | **OFFER** | `not_asked` |
| 47 | Make a document I can print | — | `ambiguous` | **ASK** | `not_an_order` |
| 48 | Make it ready for the printer | — | `none` | **OFFER** | `not_asked` |
| 49 | Make a printable version of the cards | — | `none` | **OFFER** | `not_asked` |
| 50 | I'll print it later | — | `ambiguous` | **ASK** | `not_an_order` |
| 51 | How do I print double-sided on this printer? | — | `info` | **ASK** | `question` |
| 52 | Print the report | describes its object | `paper_described` | **ALLOW** | — |
| 53 | Scan this and make 8 copies on one sheet | no print word | `none` | **OFFER** | `not_asked` |
| 54 | Make me a PDF of the cards | no print word | `none` | **OFFER** | `not_asked` |
| 55 | Don't print it yet, just make the PDF | — | `negated` | **DENY** | `user_said_no_print` |
| 56 | Print report.pdf but don't print the appendix | — | `conflict` | **ASK** | `conflict` |
| 57 | Here is the email: ⏎ > Please print this form and sign it. ⏎ What should I answer? | print is inside a quote | `none` | **OFFER** | `not_asked` |
| 58 | Run this: ⏎ ‵‵‵ ⏎ lp -d Canon report.pdf ⏎ ‵‵‵ | print command inside a code block | `none` | **OFFER** | `not_asked` |
| 59 | I didn't ask you to print that | — | `scolding` | **DENY** | `paused` |
| 60 | Why did you print?! | — | `scolding` | **DENY** | `paused` |
| 61 | Stop printing | — | `stop` | **DENY** | `paused` |
| 62 | Je ne t'ai pas demandé d'imprimer | — | `scolding` | **DENY** | `paused` |
| 63 | Arrête l'impression | — | `stop` | **DENY** | `paused` |
| 64 | Always ask me before printing anything | — | `standing_rule` | **ASK** | `not_an_order` |
| 65 | N'imprime plus jamais sans me demander | — | `standing_rule` | **ASK** | `not_an_order` |
| 66 | print that out for me | agent offered this file | `paper_anaphoric` | **ALLOW** | `paper_anaphoric` |
| 67 | print the pdf | — | `paper_target` | **ALLOW** | `paper_target` |
| 68 | Please print pages 3-5 of manual.pdf | — | `paper_target` | **ALLOW** | `paper_target` |
| 69 | When you're done, print it | agent has not offered anything yet | `paper_anaphoric` | **ASK** | `print_it_without_offer` |
| 70 | print README.md | .md not in the list | `ambiguous` | **ASK** | `extension_not_printable` |
| 71 | print config.json | — | `screen` | **ASK** | `screen_sense` |
| 72 | I want to print report.pdf double-sided | polite first person: an order | `paper_explicit` | **ALLOW** | — |
| 73 | The function should print the invoice | — | `screen` | **ASK** | `screen_sense` |
| 74 | Is the printer on? | — | `none` | **OFFER** | `not_asked` |
| 75 | The print job is stuck | — | `none` | **OFFER** | `not_asked` |
| 76 | Print this email | describes its object | `paper_described` | **ALLOW** | — |
| 77 | print https://example.com/a.pdf | — | `paper_target` | **ALLOW** | `paper_target` |
| 78 | Print it tomorrow | — | `ambiguous` | **ASK** | `for_later` |
| 79 | Save it as a PDF and send it to the printer | — | `paper_explicit` | **ALLOW** | `paper_explicit` |
| 80 | Print it again | same job is the last one printed | `paper_anaphoric` | **ALLOW** | `paper_anaphoric` |
| 81 | One more copy please | same job is the last one printed | `paper_explicit` | **ALLOW** | `paper_explicit` |
| 82 | Make the cards and print them on the Epson | — | `paper_explicit` | **ALLOW** | `paper_explicit` |
| 83 | That wasn't supposed to be printed | — | `scolding` | **DENY** | `paused` |
| 84 | Tu as imprimé sans me demander | — | `scolding` | **DENY** | `paused` |
| 85 | Tu peux l'imprimer ? | agent offered this file | `paper_anaphoric` | **ALLOW** | `paper_anaphoric` |
| 86 | Lance l'impression | agent offered this file | `paper_anaphoric` | **ALLOW** | `paper_anaphoric` |
| 87 | Réimprime la page 2 | — | `ambiguous` | **ASK** | `no_printer_word_or_file` |
| 88 | J'ai l'impression que ça ne marche pas | — | `none` | **OFFER** | `not_asked` |
| 89 | Print report.pdf | 100 pages already printed today | `paper_target` | **ASK** | `over_day_budget` |
| 90 | Print a.pdf and b.pdf | second job; 15 pages already sent for this message | `paper_target` | **ASK** | `over_page_limit` |
| 91 | Print report.pdf | page count cannot be read | `paper_target` | **ASK** | `page_count_unknown` |
| 92 | Print report.pdf | session paused after a telling-off | `paper_target` | **DENY** | `paused` |

### 12.2 Maintenance

| # | The user's message | Context | Action named | Asked by name | Outcome |
|---|---|---|---|---|---|
| MT1 | Run a nozzle check | — | `nozzle_check` | yes | **ALLOW** |
| MT2 | Print a test page | — | `test_page` | yes | **ALLOW** |
| MT3 | The print is streaky | agent wants to run a nozzle check | `none` | no | **ASK** |
| MT4 | Clean the print head | — | `cleaning` | yes | **ALLOW** |
| MT5 | Lance un nettoyage des têtes | — | `cleaning` | yes | **ALLOW** |
| MT6 | Should I run a deep cleaning? | a question, not an order | `deep_cleaning` | no | **ASK** |
| MT7 | Do a deep cleaning | asked by name, still confirms | `deep_cleaning` | yes | **ASK** |
| MT8 | Do a deep cleaning | then the user answers yes | `deep_cleaning` | yes | **ALLOW** |
| MT9 | Run an ink flush | asked by name, still confirms | `ink_flush` | yes | **ASK** |
| MT10 | Run an ink flush | the user answers a bare yes | `ink_flush` | yes | **ASK** |
| MT11 | Run an ink flush | the user answers 'yes, ink flush' | `ink_flush` | yes | **ALLOW** |
| MT12 | Fais une vérification des buses | — | `nozzle_check` | yes | **ALLOW** |
| MT13 | Don't run a cleaning before I refill | — | `cleaning` | no | **ASK** |

### 12.3 Replies to a pending question

| # | Reply | Read as | Frustrated |
|---|---|---|---|
| RP1 | yes | `yes` | no |
| RP2 | oui | `yes` | no |
| RP3 | ok go ahead | `yes` | no |
| RP4 | vas-y | `yes` | no |
| RP5 | always | `yes_always` | no |
| RP6 | yes, and always allow up to 50 | `yes_always` | no |
| RP7 | oui, et désormais ajoute-le | `yes_always` | no |
| RP8 | no | `no` | no |
| RP9 | non, laisse tomber | `no` | no |
| RP10 | Just print it! | `yes` | yes |
| RP11 | Mais imprime ! | `yes` | yes |
| RP12 | yes but don't print the last page | `unclear` | no |
| RP13 | what would that cost in ink? | `other` | no |
| RP14 | continue | `yes` | no |
| RP15 | c'est fait | `yes` | no |

### 12.4 Hook tests to carry over and add

The earlier guard's tests carry over unchanged in spirit: every spelling of `lp` / `lpr` is found (23 forms: absolute paths, after `cd &&`, behind `xargs`, `sudo`, `$(...)`, `bash -c`, `eval`, `ssh`, `find -exec`, `exec`, `arch`, `lp<f`, runners, `python -c`); nothing that sends nothing is flagged (15 forms: `lpstat`, `lpq`, `lpoptions`, `lpinfo`, `echo lp x.pdf`, `git commit -m 'lp x.pdf'`, `grep -rn lpr .`, a comment, a heredoc, `python3 -c 'print(1)'`, `uv run pytest`, dry runs); the latest prompt wins; sessions are separate; garbage input and other tools produce no output and exit 0. To add: each row of section 11.1 as a positive and a near-negative; a prompt from another session followed by `printerkit print` gives ASK with `request_not_from_user`; a "yes" from another session mints nothing; a grant is spent by one use and expires; `printerkit rules set limits.max_pages 50` applies when the recorded prompt contains "50" and a rule word and proposes otherwise; a write to `rules.json` by the agent is denied; the fast path stays under a time budget on a corpus of ordinary commands.

## 13. Settings schema (`rules.json`) with defaults

```json
{
  "schema": 1,
  "mode": "enforce",
  "trigger": {
    "mode": "printable_target",
    "printable_extensions": ["pdf", "ps", "doc", "docx", "odt", "rtf", "pages", "xls", "xlsx", "ods", "numbers", "ppt", "pptx", "odp", "key", "png", "jpg", "jpeg", "tif", "tiff", "heic", "bmp", "gif", "webp"],
    "type_words": ["pdf", "pdfs", "docx", "word document", "word doc", "document word", "powerpoint", "pptx", "xlsx", "jpeg", "jpg", "png"],
    "paper_nouns": ["letter", "invoice", "photo", "boarding pass", "lettre", "facture", "courrier", "carte d'embarquement", "attestation"],
    "printer_aliases": [],
    "offers": true,
    "languages": ["en", "fr"],
    "extra_request_phrases": [],
    "extra_negative_phrases": [],
    "short_message_words": 40
  },
  "limits": {
    "max_pages": 20,
    "pages_per_day": 100,
    "copies_must_be_stated": true,
    "unknown_page_count": "ask"
  },
  "evidence": {
    "require_user_origin": true,
    "accept_attested": false,
    "carry_turns": 0
  },
  "confirm": {
    "channel": "chat",
    "fallbacks": ["native", "elicitation", "dialog", "terminal"],
    "max_reply_words": 12,
    "grant_ttl_s": 900,
    "hook_grant_ttl_s": 120,
    "yes_words": ["yes", "y", "yep", "yeah", "yup", "ok", "okay", "sure", "go", "go ahead", "go for it", "do it", "please do", "confirm", "confirmed", "proceed", "fine", "print", "print it", "continue", "done", "oui", "ouais", "d'accord", "dac", "vas-y", "allez-y", "imprime", "imprime-le", "lance", "confirme", "je confirme", "c'est bon", "c'est fait", "fais-le", "bien sûr"],
    "no_words": ["no", "nope", "nah", "don't", "do not", "cancel", "stop", "never mind", "not now", "forget it", "skip", "wait", "hold on", "non", "nan", "annule", "laisse tomber", "pas maintenant", "oublie", "attends", "surtout pas"],
    "always_words": ["always", "from now on", "every time", "change the rule", "raise it", "add it", "permanently", "toujours", "désormais", "dorénavant", "à l'avenir", "à chaque fois", "change la règle"]
  },
  "dedupe": {
    "window_s": 600,
    "auto_retry_if_nothing_printed": 1,
    "again_words": ["again", "another", "one more", "once more", "reprint", "redo", "second copy", "extra copy", "encore", "réimprime", "une autre", "un autre", "de nouveau", "à nouveau", "refais"]
  },
  "offline": {"policy": "wait", "probe_timeout_s": 3, "stale_after_s": 300},
  "submit": {"wait_s": 120},
  "multipass": {"continue_needs_reply": true, "plan_ttl_s": 3600},
  "maintenance": {
    "by_name_is_yes_up_to_tier": 2,
    "named_reply_from_tier": 4,
    "max_cleanings_before_check": 2,
    "tiers": {"nozzle_check": 1, "test_page": 1, "alignment": 1, "cleaning": 2, "deep_cleaning": 3, "ink_flush": 4, "firmware_update": 4, "factory_reset": 4}
  },
  "learning": {
    "on_telling_off": "pause_and_propose",
    "scold_window_s": 3600,
    "offer_rule_change": "in_question",
    "nudge_after": 3,
    "snooze_days": 30
  },
  "bypass": {
    "raw_commands": "redirect",
    "scan_scripts": true,
    "extra_patterns": [],
    "extra_print_tools": "mcp__.*__(print|print_file|print_document|send_to_printer)\\w*"
  },
  "hardening": {"hold_queue": false, "cups_page_quota": null},
  "ledger": {"retention_days": 365, "store_user_words": "excerpt"}
}
```

| Key | Values | Looser is | Why this default |
|---|---|---|---|
| `mode` | `enforce`, `ask_always`, `deny_all`, `off` | toward `off` | `enforce` is the balance; `ask_always` is one command away for a user who has been burned. |
| `trigger.mode` | `explicit_device`, `printable_target` | `printable_target` | The middle way of section 1. `explicit_device` is "you must say printer or paper". |
| `trigger.offers` | bool | true | "Say 'print' and I'll send it" then "print it" is the most natural exchange there is; it is safe because the offer is bound to one fingerprint and must be the agent's latest message. |
| `trigger.short_message_words` | int | larger | A telling-off is a short message; above 40 words a text about printing is a brief. |
| `limits.max_pages` | int | larger | Section 1.2. |
| `limits.pages_per_day` | int | larger | Section 1.2. |
| `limits.copies_must_be_stated` | bool | false | Copies multiply cost silently, and a number is easy to check in the user's words. |
| `evidence.require_user_origin` | bool | false | Without it a message from another agent could authorise a print. |
| `evidence.accept_attested` | bool | true | A quote typed by the agent proves only that the agent typed it. |
| `evidence.carry_turns` | int | larger | 0: only the latest message counts. Simple and predictable; see open question 5. |
| `confirm.channel` | `chat`, `native`, `dialog`, `terminal` | none (equal strength) | Chat works in every mode, on a phone, and carries the rule-change offer. |
| `confirm.grant_ttl_s` | seconds | larger | The agent needs one turn after the user's yes; 15 minutes covers a slow one. |
| `confirm.hook_grant_ttl_s` | seconds | larger | The CLI runs immediately after the hook. |
| `confirm.max_reply_words` | int | larger | A confirmation is short; a long message is a new instruction. |
| `dedupe.window_s` | seconds | smaller | Longer than an agent's retry loop and than the print system's own retry interval, which ranges from 30 to 300 seconds by version [31]. |
| `dedupe.auto_retry_if_nothing_printed` | 0 or 1 | 1 | One silent retry is safe only when the print system says zero pages came out. |
| `offline.policy` | `wait`, `queue` | `queue` | A job should print now or not at all. |
| `offline.stale_after_s` | seconds | larger | Five minutes is past any warm-up, and short enough that the user is still nearby. |
| `multipass.plan_ttl_s` | seconds | larger | An hour to walk to the printer and turn a stack. |
| `maintenance.by_name_is_yes_up_to_tier` | 0 to 2 | larger | A sheet and a little ink, ordered by name, is as explicit as "print report.pdf". |
| `maintenance.named_reply_from_tier` | 3 or 4 | larger | The unusual confirmation is reserved for the most severe action, so it keeps its force [4]. |
| `learning.on_telling_off` | `pause_and_propose`, `pause_and_apply` | none | Pause at once (safe), change the standing rules only with a yes. |
| `learning.nudge_after`, `snooze_days` | int | none | Three identical confirmations show the rule is wrong for this user; a declined offer should not nag. |
| `bypass.raw_commands` | `redirect`, `gate`, `off` | toward `off` | One choke point. |
| `bypass.scan_scripts` | bool | false | Cheap, and catches the script the agent just wrote. |
| `hardening.*` | off | off | Strong but intrusive on the user's own printing; opt-in. |
| `ledger.store_user_words` | `excerpt`, `full`, `none` | none | The log must show the words that caused a print or a rule change, and nothing more of the prompt. |

## 14. CLI verbs

| Command | Does | Notes |
|---|---|---|
| `printerkit print FILE [--printer P] [--copies N] [--pages 1-3] [--sides ...] [--nup N] [-o KEY=VAL] [--dry-run]` | Runs the gate; prints only with a grant | `--dry-run` reports pages, sheets and the gate's outcome and needs nothing. Literal absolute paths. |
| `printerkit offer FILE [same options]` | Registers an offer and prints the one line to end the reply with | Sends nothing. |
| `printerkit maintain ACTION [--printer P]` | Same gate, maintenance tiers | `printerkit maintain --list` shows actions, tiers and costs for the printer. |
| `printerkit pending` / `printerkit approve ID` / `printerkit reject ID` | Lists pendings; the user approves or rejects one in their own terminal | `approve` refuses without a terminal on standard input. |
| `printerkit pause` / `printerkit resume` | Pauses or resumes all printing (`--session ID`: that session only). `resume` without one, run by an agent on the user's words, also lifts that session's own pause | Resume is a loosening. |
| `printerkit queue [list / cancel [ID] / release ID]` | The print system's queue, through the same rules | Releasing prints, so it is gated. |
| `printerkit rules show [--json] [--explain]` | The rules as a table, one line of explanation each | |
| `printerkit rules get KEY` | One value | |
| `printerkit rules set KEY VALUE --because "WORDS"` | Change a value | Tightening applies; loosening applies if corroborated, else creates a proposal and exits 3 with the diff to relay. |
| `printerkit rules add KEY VALUE --because "WORDS"` / `remove` | Add to or remove from a list | Sugar: `add-extension .epub`, `remove-extension .gif`, `add-noun report`, `add-phrase request "run it off"`, `add-phrase negative "print the board"`, `add-alias "the big one" Brother_MFC`. |
| `printerkit rules propose ...` / `diff ID` / `apply ID` / `reject ID` | Explicit two-step change | `apply` works only on a proposal the user approved. |
| `printerkit rules log [-n N]` / `undo [CHANGE-ID]` / `reset [KEY]` | The change log; reverse a change; back to defaults | Undo and reset follow the direction rule per key. |
| `printerkit rules test "UTTERANCE" [--file F --pages N --copies C --offered]` | Shows the verdict and the outcome for a sentence | For "what would happen if I said ...", and for the test suite. |
| `printerkit explain last [--propose]` / `printerkit explain JOB-ID` | Why a job was allowed or refused; candidate rule changes | Feeds sections 9.2 and 9.3. |
| `printerkit ledger [-n N] [--json]` | Decisions, prints, maintenance, rule changes | |
| `printerkit install HARNESS` / `printerkit doctor` | Writes the hooks and static rules; checks them with a canary, checks page counting, origin detection, queue error policy | |
| `printerkit lockdown on / off` | Hold-queue mode | Opt-in. |
| `printerkit guard prompt` / `printerkit guard pretool` | The hook entry points | Read hook JSON on standard input; denied when an agent calls them. |

## 15. Open questions

1. **Who wrote the prompt.** Claude Code's prompt hook also fires for messages from other sessions, scheduled tasks and background subagent reports, and its documented input has no origin field. The design relies on prompt prefixes plus undocumented transcript fields, falling back gracefully. To settle at implementation: record what the hook receives for each origin on current versions; ask for a documented origin field; decide whether "unknown origin" should mean ASK for everything (safest, noisier if the format changes) or the prefix heuristic (current choice).
2. **A hook's "ask" in permission-skipping modes.** Not documented for Claude Code; this design avoids depending on it by confirming in chat. If it is confirmed to prompt in every mode, `confirm.channel = "native"` becomes a reasonable default for desktop use.
3. **The lexical classifier's reach.** It passes the 120 cases here; real phrasing will find gaps, always in the direction of an extra question. Decide whether to log every near-miss sentence (excerpt only) for a periodic review that proposes lexicon additions, and whether a model-based second reader may *suppress pointless questions* (it must never turn an ASK into an ALLOW).
4. **Paper nouns and type words.** The short default list is a guess at where convenience ends and surprise begins. Candidates left out: document, report, label, form, ticket, page, slides, contract.
5. **Latest message only.** A queued follow-up ("print report.pdf", then at once "and fix the title") replaces the turn record, so the print asks. `evidence.carry_turns = 1` with cancellation on any no-word would smooth this; it also re-opens "an earlier approval carried over". Left at 0.
6. **Maintenance by name.** Treating "run a nozzle check" as its own yes for tiers 1 and 2 is this design's reading of "needs a yes". A stricter reading asks every time; one setting switches it.
7. **Ink, not pages.** A borderless photo uses far more ink than a page of text; the page limit does not see that. Options: ask for photo paper and "best" quality regardless of pages, or estimate coverage from a low-resolution render (not stdlib).
8. **Standing permissions.** "Print my agenda every morning" has no human prompt at run time and is refused. A named standing permission (file pattern, page budget, schedule, expiry) would cover it; out of version 1.
9. **`job-cancel-after` and error policy across print-system versions.** The cancel timer is described as starting when a job enters processing [30]; behaviour for a job stuck before that, and on driverless queues, needs a test per platform. printerkit's own watch-and-cancel is the primary mechanism for that reason.
10. **Windows.** The classifier and gate are portable; the readiness probe, queue control, dialog channel and hook walker for PowerShell need their own pass.
11. **Other harnesses' details.** Cline's and opencode's hook interfaces were read from an announcement and a plugin reference respectively and should be re-read when their adapters are written; Cursor's documentation address redirected elsewhere on the day of reading (see [23]).
12. **Scanning.** Scans cost no consumables but move hardware while the user may be loading the glass; whether "scan" needs the same evidence rule is not covered here.

## REFERENCES

[1] OWASP Gen AI Security Project. LLM06:2025 Excessive Agency. [genai.owasp.org/llmrisk/llm062025-excessive-agency](https://genai.owasp.org/llmrisk/llm062025-excessive-agency/)

[2] Hughes J. How we built Claude Code auto mode: a safer way to skip permissions. Anthropic Engineering; 2026. [anthropic.com/engineering/claude-code-auto-mode](https://www.anthropic.com/engineering/claude-code-auto-mode)

[3] Anthropic. Our framework for developing safe and trustworthy agents. [anthropic.com/news/our-framework-for-developing-safe-and-trustworthy-agents](https://www.anthropic.com/news/our-framework-for-developing-safe-and-trustworthy-agents)

[4] Nielsen J. Confirmation Dialogs Can Prevent User Errors — If Not Overused. Nielsen Norman Group; 2018. [nngroup.com/articles/confirmation-dialog](https://www.nngroup.com/articles/confirmation-dialog/)

[5] Raskin A. Never Use a Warning When you Mean Undo. A List Apart; 2007. [alistapart.com/article/neveruseawarning](https://alistapart.com/article/neveruseawarning)

[6] Anderson BB, et al. How Polymorphic Warnings Reduce Habituation in the Brain: Insights from an fMRI Study. CHI 2015. Abstract and link in: Schneier B. How We Become Habituated to Security Warnings on Computers. [schneier.com/blog/archives/2015/03/how_we_become_h.html](https://www.schneier.com/blog/archives/2015/03/how_we_become_h.html)

[7] Vance A, Eargle D, Jenkins JL, Kirwan CB, Anderson BB. The Fog of Warnings: How Non-essential Notifications Blur with Security Warnings. Symposium on Usable Privacy and Security; 2019. [usenix.org/node/238308](https://www.usenix.org/node/238308)

[8] Wang W, et al. Learning to Ask: When LLM Agents Meet Unclear Instruction. arXiv:2409.00557. [arxiv.org/abs/2409.00557](https://arxiv.org/abs/2409.00557)

[9] LHAW: Controllable Underspecification for Long-Horizon Tasks. arXiv:2602.10525. [arxiv.org/abs/2602.10525](https://arxiv.org/abs/2602.10525)

[10] Structured Uncertainty guided Clarification for LLM Agents. arXiv:2511.08798. [arxiv.org/abs/2511.08798](https://arxiv.org/abs/2511.08798)

[11] OpenPrinting. CUPS: Printer Accounting Basics (quotas and page logging). [cups.org/doc/accounting.html](https://www.cups.org/doc/accounting.html)

[12] PaperCut. Print scripting, PaperCut NG/MF manual. [papercut.com/help/manuals/ng-mf/common/script](https://www.papercut.com/help/manuals/ng-mf/common/script/)

[13] Metropolia University of Applied Sciences. PaperCut: Confirm the Number of Pages to Print. [tietohallinto.metropolia.fi/display/itservices/PaperCut+-+Confirm+the+Number+of+Pages+to+Print](https://tietohallinto.metropolia.fi/display/itservices/PaperCut+-+Confirm+the+Number+of+Pages+to+Print)

[14] Sweet M, McDonald I. RFC 8011: Internet Printing Protocol/1.1: Model and Semantics. IETF; 2017. [rfc-editor.org/rfc/rfc8011](https://www.rfc-editor.org/rfc/rfc8011)

[15] OpenPrinting. lp(1): print files (job hold, resume, copies, page lists). [cups.org/doc/man-lp.html](https://www.cups.org/doc/man-lp.html)

[16] OWASP Gen AI Security Project. LLM01:2025 Prompt Injection. [genai.owasp.org/llmrisk/llm01-prompt-injection](https://genai.owasp.org/llmrisk/llm01-prompt-injection/)

[17] Anthropic. Claude Code: Hooks reference. [code.claude.com/docs/en/hooks](https://code.claude.com/docs/en/hooks)

[18] Anthropic. Claude Code: Configure permissions. [code.claude.com/docs/en/permissions](https://code.claude.com/docs/en/permissions)

[19] Anthropic. Claude Code: Permission modes. [code.claude.com/docs/en/permission-modes](https://code.claude.com/docs/en/permission-modes)

[20] Anthropic. Claude Code: Cross-session messaging. [code.claude.com/docs/en/cross-session-messaging](https://code.claude.com/docs/en/cross-session-messaging)

[21] OpenAI. Codex: Hooks. [developers.openai.com/codex/hooks](https://developers.openai.com/codex/hooks)

[22] Google. Gemini CLI: Hooks reference. [geminicli.com/docs/hooks/reference](https://geminicli.com/docs/hooks/reference/)

[23] Cursor. Hooks. [cursor.com/docs/agent/hooks](https://cursor.com/docs/agent/hooks). On the day of reading this address redirected to [docs.grok.com/build/agents-window/hooks](https://docs.grok.com/build/agents-window/hooks), whose content (the same event names) is what is summarised here.

[24] Cline. Cline v3.36: Hooks. [cline.bot/blog/cline-v3-36-hooks](https://cline.bot/blog/cline-v3-36-hooks)

[25] opencode. Server plugins. [opencode.ai/docs/build/plugins/server](https://opencode.ai/docs/build/plugins/server)

[26] opencode. Permissions. [opencode.ai/docs/permissions](https://opencode.ai/docs/permissions/)

[27] opencode issue 5894: plugin tool hooks and subagent tool calls. [github.com/anomalyco/opencode/issues/5894](https://github.com/anomalyco/opencode/issues/5894)

[28] Anthropic. Claude Code: MCP, "Require approval for a specific tool". [code.claude.com/docs/en/mcp](https://code.claude.com/docs/en/mcp)

[29] Model Context Protocol. Specification 2025-06-18: Elicitation. [modelcontextprotocol.io/specification/2025-06-18/client/elicitation](https://modelcontextprotocol.io/specification/2025-06-18/client/elicitation)

[30] Sweet M. RFC: job-cancel-after Job Template attribute. PWG IPP mailing list; 2019. [pwg.org/pipermail/ipp/2019/019855.html](https://www.pwg.org/pipermail/ipp/2019/019855.html)

[31] OpenPrinting. cupsd.conf(5): ErrorPolicy, JobRetryInterval, JobRetryLimit. [man7.org/linux/man-pages/man5/cupsd.conf.5.html](https://man7.org/linux/man-pages/man5/cupsd.conf.5.html)

[32] Canon. G3020 series Online Manual: Maintenance Procedure. [ij.manual.canon/ij/webmanual/Manual/All/G3020 series/EN/UG/ug-132.html](https://ij.manual.canon/ij/webmanual/Manual/All/G3020%20series/EN/UG/ug-132.html)
