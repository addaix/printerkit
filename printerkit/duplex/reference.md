# Manual duplex printing: reference for printer-operating agents

**Author:** Thor Whalen  
**Date:** 2026-12-10  
**Kit contents:** this file · `planner.py` (pure-Python planner, doctested; `printerkit.duplex.plan`) · `images/` (SVG + PNG illustrations) · `tools/build_duplex_images.py` at the repo root (regenerates the images)

---

## 0. How to use this file (agent quick start)

You are helping a user print both sides of the paper on a **simplex** (one-sided) printer, i.e. **manual duplex** (also called *hand duplexing* or *manual 2-sided printing*). Do this:

1. **Prefer the driver's own manual-duplex mode** if one exists (e.g. Windows driver "2-sided printing: Manual", Word's "Manually Print on Both Sides"). It handles page order for you; you still guide the reload (steps 4–6 below) [1][6][8].
2. **Get the printer's paper-path properties** (Section 4): tray geometry, **A** (which side gets printed), **B** (output face-up/down), **C** (which sheet is fed first), **L** (which edge leads). Look in order at: known archetype (Table 4.3) → the manual's wording → IPP attributes → the user's **corner-mark test** (`images/diagnose/test-corner-mark.png`).
3. **Get the document's properties:** page count *N* (its **parity**) and **binding edge** (long, the default, or short).
4. **Call the planner:** `printerkit.duplex.plan(PaperPath(...), Document(n_pages, binding))`. It returns the **move** (keep / book flip / calendar flip / spin 180°), the **second-pass order** (normal / reverse), the **odd-page handling**, and an ordered list of **step ids**. Each step id has an illustration in `images/steps/` (step id `move_calendar_flip` → `images/steps/move-calendar-flip.png`).
5. **Walk the user through the steps one at a time**, showing the step's image. If the procedure is new to the user, or the job is long, suggest a **4-page test first** (`images/diagnose/test-four-page-document.png`).
6. **After the first sheet of pass 2, ask the user to check it.** If it is wrong, map the symptom to a cause with Section 9 and re-plan. Never let a long job continue after a wrong first sheet.

Show images only when they help. Section 10 says when to use each one.

---

## 1. Glossary (expert terms; use them in code and searches)

| Term | Meaning |
|---|---|
| **Simplex / duplex** | One-sided / two-sided printing. A *simplex printer* has no **duplex unit** (auto-duplexer). |
| **Manual duplex**, *hand duplexing* | Printing odd pages, reloading the stack, then printing even pages. |
| **Paper path** | The route a sheet takes. **Straight / L-shaped path**: rear (upright) tray to front output. **U-turn / C-shaped path**: front cassette, the sheet turns round and exits. |
| **Input tray** | *Rear tray* (upright, sheets stand), *cassette* (flat drawer), *manual feed slot* / *multi-purpose (MP) tray* / *bypass tray* (flat). |
| **Print side / print face** | The side of an input sheet the head prints on. Manuals say "load with the **print side facing up/down**" [4]. |
| **Face-up / face-down output** | Whether printed sheets land printed side up or down. Some drivers call this **output delivery** [13]. |
| **Leading edge** | The edge that enters the printer first. Almost always the page top [5]. |
| **Collation / page order** | Order of sheets; **reverse order** = *print last page first* [1][9]. |
| **Long-edge / short-edge binding** | "Flip on long edge" (book) vs "flip on short edge" (notepad/calendar). Sets which edge leads on pass 2 [1]. |
| **Parity** | Whether the page count is odd or even. With an odd count, the last sheet has an empty back. |
| **Imposition** | Page arrangement for booklets (not covered here; a booklet is still duplex underneath). |
| **Klein four-group V₄ ≅ Z₂ × Z₂** | The group of the 4 poses of a sheet (Section 3.3) [16]. |

---

## 2. One-paragraph summary

Sheet *k* carries page 2*k*−1 on the front and 2*k* on the back. When reloading, the user makes three binary choices: **face** (which side meets the print head), **edge** (which edge enters first) and **order** (which sheet is fed first). That gives 2 × 2 × 2 = 8 possible reloads, and exactly one is right for a given printer and document. Face × edge are the 4 poses of a rectangle (the Klein four-group): **keep, book flip, calendar flip, spin 180°**. Any two different moves compose into the third, so two mistakes can cancel each other. That is why users experience manual-duplex errors as "random". The fix is to **normalise**: have the user hold the printed stack in the **reading pose** (printed side toward them, text upright), then apply **one** printer-specific move. Order is decided by **counting reversals**; parity matters only when the second pass runs in reverse.

![Three choices, eight reloads](images/concepts/three-choices-eight-reloads.png)

---

## 3. The model

### 3.1 Sheets and pages
- Pages *p* = 1..*N*; sheets *S* = ⌈*N*/2⌉. Sheet *k*: front = 2*k*−1, back = 2*k* (missing if 2*k* > *N*).
- Pass 1 prints the fronts (odd pages); pass 2 prints the backs (even pages).
- Image: `images/concepts/sheet-page-mapping.png`.

### 3.2 The three choices (8 reloads)
| Choice | Right | Wrong → symptom |
|---|---|---|
| Face | blank side to the print head | page 2 printed **over** page 1, back empty |
| Edge | the edge that makes the back read the same way up as the front | back printed **upside down** |
| Order | sheet 1 fed first | backs paired with the **wrong fronts** (e.g. 1\|6, 3\|4, 5\|2) |

### 3.3 Sheet poses = Klein four-group
Moves from a given pose: **K** keep, **B** book flip (turn over left↔right), **C** calendar flip (turn over top↔bottom), **S** spin 180° in the plane.

| then → | K | B | C | S |
|---|---|---|---|---|
| **K** | K | B | C | S |
| **B** | B | K | S | C |
| **C** | C | S | K | B |
| **S** | S | C | B | K |

- Each move is its own inverse; any two different moves give the third. The group is commutative.
- **Frame trap:** "flip like a book page" while the sheet stands in the tray (page top down) equals "flip like a calendar" while the user reads it (page top up). The two frames differ by S, and B·S = C. **Always state moves in the reading frame.** The planner does.
- B and C **turn the stack over** (and so reverse its order). K and S don't.
- Image: `images/concepts/four-poses-klein-group.png`; in code: `printerkit.duplex.compose(a, b)`.

### 3.4 Normalisation (the key to clear instructions)
Every recipe in this kit has the same shape:
1. Print odd pages.
2. **Hold readable:** pick up the whole stack, printed side toward you, text upright (turn it over first if it landed face-down).
3. Apply **one** move: keep / book / calendar / spin.
4. **Load:** *upright rear tray*: keep the facing side facing you and slide the **bottom edge** into the slot. *Flat tray/cassette/slot*: **tip the stack away** from you onto the tray, so the facing side ends up on top and the **top edge points into the printer**.
5. Print even pages in the planned order.
6. Handle the odd-page sheet (if any). Check the first sheet.

This removes the output tray's arbitrary pose (rotated, face-down…) from the problem, so the user never has to reason about it.

---

## 4. Printer properties

### 4.1 The properties
| Property | Values | Planner field | Typical source |
|---|---|---|---|
| **Tray geometry** | upright (rear tray) / flat (cassette, MP tray, manual slot) | `tray='upright'/'flat'` | product photos, manual |
| **A · print side** | prints the side **facing up** (upright tray: facing the user) / **facing down** | `prints_side_facing_up` | manual: "print side facing up" [4] |
| **B · output face** | printed side **up** / **down** | `output_face_up` | manual, look at a printout |
| **C · feed order** | **top/front** sheet first (≈ always) / bottom | `feeds_top_sheet` | assume top |
| **L · leading edge** | **page top** first (≈ always) / page bottom | `page_top_leads` | corner-mark test |

A × B × C = 2³ = **8 printer types**. Tray geometry and L change how the move is worded, not the logic. Images: `images/concepts/property-a-print-side.png`, `property-b-output-face.png`, `property-c-feed-order.png`, `leading-edge.png`.

Whatever the output face, **the last sheet printed lands on top** of the output pile. That is one built-in reversal.

### 4.2 How to obtain them
1. **Archetype by model** (Table 4.3), then confirm.
2. **Manual wording.** "Load … with the print side facing up" → A = up. Canon's G3020 manual says to load the rear tray in portrait orientation with the print side facing up [4]. Brother's manual-feed slot instructions say to put the side to be printed first face-up, top edge first [6].
3. **IPP / driver metadata (hints only).** IPP defines an `output-bin` extension (PWG 5100.2) [14], and the PWG has referred to a `page-delivery` attribute that describes delivery order/face [15]. Many consumer printers report these incompletely: treat them as hints. Some enterprise drivers expose "Output delivery: face up / face down / reverse order" [13].
4. **Corner-mark test** (authoritative, one sheet). The user draws a pencil arrow on the side they see in the tray, pointing toward the edge that goes into the printer, then prints a page with "TOP" at the top and a big "1". Arrow on the printed side → A = up. Arrow pointing at "TOP" → L = page top first. While at it: did the sheet land printed side up (B)? Image: `images/diagnose/test-corner-mark.png`.
5. **4-page test** (end-to-end check of the full plan). Image: `images/diagnose/test-four-page-document.png`.

### 4.3 Archetypes (typical values; confirm before trusting)
| Archetype (`ARCHETYPES` key) | Examples | tray | A | B | Move | 2nd pass | Odd *N* |
|---|---|---|---|---|---|---|---|
| `rear_feed_inkjet` | Canon PIXMA G3020 / G-series, Epson rear-feed | upright | up | up | **calendar flip** | normal | leftover sheet stays in tray: remove after |
| `cassette_laser_face_down` | most mono lasers, cassette + top tray | flat | down | down | **keep** | normal | remove after |
| `cassette_inkjet_face_up` | front-cassette inkjets (U-turn path) | flat | down | up | **keep** | **reverse** | set the last sheet aside **before** pass 2 |
| `manual_slot_laser_face_down` | manual feed / MP slot, prints the face-up side | flat | up | down | **book flip** | **reverse** | set aside before |

The values come from `python -m printerkit.duplex.planner`. The cassette-inkjet case can also be done by **reversing pass 1** instead (`first_pass_reversed=True` → second pass normal). That is Epson's published front-feed recipe [1].

Ready-made strips per archetype: `images/recipes/recipe-<archetype>-odd-pages.png` and `…-even-pages.png`.

---

## 5. Document properties
- **Page count *N*** and its **parity**. Use the page count *after* imposition/N-up, i.e. physical pages.
- **Binding edge.** Long-edge (book, default) or short-edge (notepad/calendar). Short-edge swaps B ↔ C and K ↔ S. Landscape documents still use the driver's long/short-edge vocabulary: **long-edge ⇒ the same edge leads again** in the feed frame. Image: `images/concepts/binding-edge.png`.
- **First-pass order.** Normal unless the app or driver defaults to reverse (some do; Acrobat users have noted counter-intuitive "Reverse pages" behaviour [17]). Pass the actual value as `first_pass_reversed`.

---

## 6. The rules (what `printerkit.duplex.plan` implements)

**Face rule.** From the reading pose, the user must turn the stack over (B or C) iff the printer prints the side facing up (A = up). After loading, the side that was facing the user is up.

**Edge rule.** The page top must lead (if L = top-first and binding = long). Upright tray: the held **bottom** edge leads. Flat tray: the held **top** edge leads. So, from the reading pose:  
`top_down = (tray == 'upright') == (page_top_leads == (binding == 'long'))`  
Then `move = {(no swap, no top_down): keep, (no swap, top_down): spin, (swap, no top_down): book, (swap, top_down): calendar}`.

**Order rule (count the reversals).** Start at 1 (the output pile is last-on-top). Add 1 for each of: first pass printed in reverse; a face-down pile turned to the reading pose; a B/C move; feeding from the bottom of the stack. **Even total ⇒ sheet 1 is fed first ⇒ print pass 2 in normal order; odd ⇒ reverse.** Image: `images/concepts/rule-count-reversals.png`.

**Parity rule.** If *N* is odd:
- pass 2 **normal** → the last sheet is never fed. It stays in the tray; tell the user to take it out and put it at the end (`remove_leftover_after`).
- pass 2 **reverse** → the last sheet would be fed first and every back shifts by one. Tell the user to set it aside **before** reloading (`set_aside_last_sheet_before`), or add a blank page to the document so *N* is even. CUPS/cups-filters sometimes inserts a blank page itself in this case (users have reported an "extra blank page" with `page-set=even` + `outputorder=reverse`) [11]. Account for that if you drive CUPS.

Image: `images/concepts/rule-odd-page-parity.png`. **This odd-page trap is the most common "it only goes wrong sometimes" cause.**

---

## 7. Levers to set (how to print odd/even and the order)

| Environment | Odd / even | Order | Notes |
|---|---|---|---|
| **Vendor driver (Windows)** | "2-sided printing: Manual (long/short edge)" | automatic | Epson, Brother, Lexmark and others; some print an instruction sheet [1][6][18] |
| **Word** | "Manually Print on Both Sides" or "Only print odd/even pages" | File › Options › Advanced › "Print on front/back of the sheet for duplex printing" | Microsoft advises a test run first [8] |
| **Acrobat** | Odd or Even Pages | "Reverse pages" | Separate recipes for face-up and face-down printers [2][3] |
| **macOS print dialog** | Paper Handling › Pages to Print: odd / even | Page Order: normal / reverse | [9] |
| **CUPS (`lp`/`lpr`)** | `-o page-set=odd` / `-o page-set=even` | `-o outputorder=normal` / `-o outputorder=reverse` | [10]; see the parity caveat [11]; some apps ignore the PPD default order on face-up inkjets [12] |

Example (CUPS, rear-feed inkjet, long-edge binding):
```bash
lp -d PRINTER -o page-set=odd  -o outputorder=normal doc.pdf   # pass 1
# user: hold readable → calendar flip → slide into rear tray
lp -d PRINTER -o page-set=even -o outputorder=normal doc.pdf   # pass 2
```

---

## 8. Guiding the user (conversation pattern)

1. **Confirm the job:** page count, long-edge (default) or short-edge, paper. Warn against glossy or coated paper and let inkjet pages **dry** before reloading. Manual duplexing can also dirty the printer faster [7], and some manuals advise plain paper only [6].
2. **Establish properties.** If unknown, run the corner-mark test (show `test-corner-mark`). If the printer is unknown and the job is long, run the 4-page test.
3. **Print pass 1.** Show `steps/print-odd-normal` (or `-reverse`). Tell the user to wait until all sheets are out.
4. **Hold readable.** Show `steps/hold-readable`. This is the normalisation step: insist on it.
5. **Odd-page set-aside** (only if planned): `steps/set-aside-last-sheet-before`.
6. **The move:** `steps/move-<move>`. Use exactly the step card's words ("like a wall calendar: top edge away from you and down").
7. **Load:** `steps/load-upright-tray` or `steps/load-flat-tray`. Remind them to align the paper guides.
8. **Print pass 2**, then **stop after the first sheet** if the printer allows it (or tell the user to watch it). Show `steps/check-result`.
9. **Leftover** (if planned): `steps/remove-leftover-after`.
10. If something is wrong, use Section 9, re-plan, and offer to re-print only the affected pages.

For a whole procedure at once (e.g. the user asks "just show me how"), show the matching `images/recipes/recipe-*.png` strip.

User-facing wording rules: one action per message; plain words ("the side you can read", "the top edge"); no group theory unless asked; when the user is confused, the reading pose is the anchor.

---

## 9. Troubleshooting (symptom → cause → fix)

| Symptom (image) | Cause | Fix (in planner terms) |
|---|---|---|
| Page 2 printed over page 1, back empty (`diagnose/symptom-overprint`) | wrong **face** | compose the move with B (K↔B, C↔S): turn over vs don't. Check A. |
| Back upside down (`diagnose/symptom-back-upside-down`) | wrong **edge** | compose with S (B↔C, K↔S). Check L, binding, tray geometry. |
| Backs on the wrong fronts, e.g. 1\|6 3\|4 5\|2 (`diagnose/symptom-backs-mismatched`) | wrong **order** | flip the second-pass order. Check B, C and the app's default order. |
| Every back shifted by one, e.g. 1\|– 3\|2 5\|4 (`diagnose/symptom-backs-shifted-by-one`) | **parity**: odd *N* with reverse pass 2 | set the last sheet aside before pass 2, or pad to even *N*. Check CUPS blank-page insertion [11]. |
| Two symptoms at once | two wrong choices | apply both fixes. Remember two mistakes can also cancel, so a "working" run doesn't prove the model. Confirm the properties with the corner-mark test. |
| Jams / smears on pass 2 | curl, wet ink, wrong paper | let the sheets dry, flatten the stack, feed fewer sheets, use plain paper [6][7] |

---

## 10. Image catalog

All images exist as `.svg` (vector, editable) and `.png` (2× raster). They have white backgrounds and no step numbers (recipes add numbers). Paths are relative to this file.

### 10.1 Concepts (explain; use when the user asks "why" or is confused)
| Image | Shows | Use when |
|---|---|---|
| `images/concepts/sheet-page-mapping` | sheet k = pages 2k−1 / 2k; odd count leaves an empty back | introducing manual duplex |
| `images/concepts/three-choices-eight-reloads` | face / edge / order, wrong outcomes, 8 tiles with 1 right | explaining why it goes wrong |
| `images/concepts/four-poses-klein-group` | K, B, C, S poses + composition table | user asks about "the math"; frame confusion |
| `images/concepts/property-a-print-side` | L-path rear tray vs U-turn cassette | establishing A |
| `images/concepts/property-b-output-face` | face-up vs face-down output | establishing B |
| `images/concepts/property-c-feed-order` | top vs bottom sheet fed first | rarely: only if C is in doubt |
| `images/concepts/leading-edge` | page top vs bottom enters first | establishing L |
| `images/concepts/binding-edge` | long-edge (book) vs short-edge (notepad) | asking/explaining binding |
| `images/concepts/rule-count-reversals` | the reversal-counting order rule | explaining normal vs reverse |
| `images/concepts/rule-odd-page-parity` | the odd-page trap | odd *N*, or "it fails sometimes" |

### 10.2 Diagnose (tests and symptoms)
| Image | Use when |
|---|---|
| `images/diagnose/test-corner-mark` | printer properties unknown: run before the first job |
| `images/diagnose/test-four-page-document` | new printer or long job: end-to-end check |
| `images/diagnose/symptom-overprint` | user reports text on top of text / one side blank |
| `images/diagnose/symptom-back-upside-down` | user reports upside-down backs |
| `images/diagnose/symptom-backs-mismatched` | wrong pairs (first ↔ last) |
| `images/diagnose/symptom-backs-shifted-by-one` | every back off by one (odd *N*) |

### 10.3 Steps (guide; one per planner step id; replace `_` by `-`)
| Step id → image | Shows |
|---|---|
| `print_odd_normal` → `images/steps/print-odd-normal` | print pass 1, normal order |
| `print_odd_reverse` → `images/steps/print-odd-reverse` | print pass 1, last page first |
| `hold_readable` → `images/steps/hold-readable` | normalise: printed side toward you, text upright |
| `set_aside_last_sheet_before` → `images/steps/set-aside-last-sheet-before` | odd *N* + reverse pass 2 |
| `move_keep` → `images/steps/move-keep` | no flip |
| `move_book_flip` → `images/steps/move-book-flip` | turn over left ↔ right |
| `move_calendar_flip` → `images/steps/move-calendar-flip` | turn over top edge away and down |
| `move_spin_180` → `images/steps/move-spin-180` | rotate flat half a turn |
| `load_upright_tray` → `images/steps/load-upright-tray` | slide into rear tray, bottom edge first |
| `load_flat_tray` → `images/steps/load-flat-tray` | tip away onto flat tray, top edge in |
| `print_even_normal` → `images/steps/print-even-normal` | pass 2, normal order |
| `print_even_reverse` → `images/steps/print-even-reverse` | pass 2, reverse order |
| `remove_leftover_after` → `images/steps/remove-leftover-after` | odd *N* + normal pass 2 |
| `check_result` → `images/steps/check-result` | verify the first sheet |

The pictures that show a page number on the held stack (`hold-readable`, the four `move-*`, and `load-upright-tray-after-{calendar,book}-flip`) assume pass 1 came out with the last front on top. Each has a `-first` variant for a stack with page 1 on top (`top_page_when_held == 1`, e.g. a driver that reverses every job); `image_for(..., first_on_top=True)` and `step_images` pick it, and the CLI's `images` list already does.

### 10.4 Recipes (whole procedure, numbered strip)
`images/recipes/recipe-{rear-feed-inkjet | cassette-laser-face-down | cassette-inkjet-face-up | manual-slot-laser-face-down}-{odd|even}-pages`. Use them when the printer matches an archetype and the user wants the overview. For other combinations, show the step images in sequence, or regenerate a strip with `tools/build_duplex_images.py` (`recipe(title, subtitle, plan.steps)`).

---

## 11. Worked example: Canon PIXMA G3020

- Rear tray, portrait, **print side facing up** [4] → `tray='upright'`, A = up. Single-sheet corner-mark test by the user: the page top enters first (L).
- Rear-feed path: sheets exit at the front **printed side up** (B = up; confirm by looking).
- `plan(ARCHETYPES['rear_feed_inkjet'], Document(5))` → move **calendar flip**, pass 2 **normal**, odd *N*: **remove the leftover sheet after**. Reversals: tray 1 + flip 1 = 2 (even).
- In the tray's own frame, this is "turn it like a book page, keeping the top edge down", the same move as seen from another frame (B·S = C). Never mix the two wordings with one user.
- This agrees with Epson's rear-feed recipe: odd pages without "Print Last Page First", flip the printed pages over, load them top edge first, then print the even pages [1].
- Strip: `images/recipes/recipe-rear-feed-inkjet-odd-pages.png`.

---

## 12. Implementation notes for the tool builder

- `planner.py` is pure and dependency-free: frozen dataclasses `PaperPath`, `Document`, `DuplexPlan`; the function `plan(...)`; `compose(...)` for V₄; `ARCHETYPES`. Run `python -m printerkit.duplex.planner` for the doctests and the archetype table.
- Store a learned `PaperPath` per printer (keyed by IPP `printer-make-and-model` or device id) once the user has confirmed it, so the test is needed only once.
- Treat the corner-mark test result as ground truth over manuals and IPP hints. Record its provenance (`source='user_test' | 'manual' | 'ipp' | 'archetype'`).
- When a symptom is reported, update the stored properties with the inverse of the fix (Section 9) and re-plan, rather than patching a single job.
- Images are generated from code (`tools/build_duplex_images.py`, needs `rsvg-convert` for PNGs), so wording and style can be localised or re-themed in one place.

---

## References

1. Epson. How to print two-sided manually (front-feed vs rear-feed printers). [support.epson.net](https://support.epson.net/appinfo/smartpanel/manual2sided/en)
2. Adobe. Manually print double-sided in face-up output printers. [helpx.adobe.com](https://helpx.adobe.com/au/acrobat/desktop/print-documents/print-duplex-and-multi-page-document/manual-print-face-up.html)
3. Adobe. Manually print double-sided in face-down output printers. [helpx.adobe.com](https://helpx.adobe.com/acrobat/desktop/print-documents/print-duplex-and-multi-page-document/manual-print-face-down.html)
4. Canon. PIXMA G3020 series online manual: loading paper in the rear tray. [ij.manual.canon](https://ij.manual.canon/ij/webmanual/Manual/All/G3020%20series/EN/UG/ug-107.html)
5. Brother. HL-2140 user's guide: paper orientation for manual duplex printing. [manualslib.com](https://www.manualslib.com/manual/21970/Brother-Hl-2140.html?page=33)
6. Brother. Printing on both sides of the paper (manual duplex printing). [uvm.edu mirror](https://www.uvm.edu/cosmolab/om/brother/html/ug_uk/chapter2_3_2.html)
7. Samsung. ML-1651N user's guide: manual duplexing. [manualsonline.com](https://powertool.manualsonline.com/manuals/mfg/samsung/samsung_ml_ml1651n.html?p=66)
8. Microsoft. Print on both sides of the paper (duplex printing) in Word. [support.microsoft.com](https://support.microsoft.com/office/print-on-both-sides-of-the-paper-duplex-printing-in-word-2cd60d2f-3a57-4210-96ac-9a6ca71ca7a3)
9. Apple. Print pages in normal order, reverse order, or as odd or even pages on Mac. [support.apple.com](https://support.apple.com/guide/mac-help/mchlcf1f42c8/mac)
10. CUPS. Command-line printing and options (`page-set`, `outputorder`). [cups.org](https://www.cups.org/doc/options.html)
11. Ubuntu Launchpad. Bug #1691574: extra page printed by `lp -o outputorder=reverse -o page-set=even`. [bugs.launchpad.net](https://bugs.launchpad.net/ubuntu/+source/cups-filters/+bug/1691574)
12. Arch Linux. FS#58647: printing broken on face-up (e.g. inkjet) printers. [bugs.archlinux.org](https://bugs.archlinux.org/task/58647)
13. Xerox. Driver help: Output Delivery (face up / face down / reverse order). [office.xerox.com](https://office.xerox.com/userdoc/FAM_P2/driverhelp/db_output_options.html)
14. Printer Working Group. PWG 5100.x IPP standards list (incl. 5100.2 "output-bin"). [istopwg.github.io](https://istopwg.github.io/standards.html)
15. Sweet M. [IPP] RFC: Obsolete "page-order-received" and related attributes (mentions "page-delivery"). PWG IPP mailing list, 2019. [pwg.org](https://pwg.org/archives/ipp/2019/020083.html)
16. Strogatz S. Group Think (on Hayes' mattress-flipping group). New York Times, 2010. [PDF copy](https://egunawan.github.io/alg24fall/text/group_think.pdf); Hayes B. Group Theory in the Bedroom. American Scientist. [excerpt](https://3quarksdaily.com/?p=45287)
17. Adobe Community. Manual double-sided printing (Acrobat "Reverse pages" behaviour). [community.adobe.com](https://community.adobe.com/t5/acrobat-reader-discussions/manual-double-sided-printing/m-p/12795411)
18. Lexmark. Printing on both sides of the paper (duplexing) manually. [publications.lexmark.com](https://publications.lexmark.com/publications/pdfs/2007/9500/winug/en/d0e6298.html)
