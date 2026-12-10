# What people actually struggle with when operating home and small-office printers and scanners

Research for printerkit (2026-12-10). Question: which problem classes deserve the most support from an agentic tool that operates printers and scanners and guides users through the manual steps. Evidence first; where a frequency claim cannot be verified, this report says so.

## Summary

The best quantitative sources are three consumer surveys (Which? 2024, n = 9,345 [1]; Consumer Reports' annual printer surveys, most recently 69,886 printers bought 2016 to 2024 [2], [3]; Canon Australia 2017 [4]) plus a frequency count made for this report over 7,685 public Stack Exchange questions and 462 iFixit Answers questions about printers and scanners (method and caveats under "How the forum counts were made"). The manufacturer community forums (HP, Canon, Epson, Brother) and Reddit refused automated access (HTTP 401/403), so their board sizes are not counted here.

Two populations show up, and an agent sits where they meet. Hardware owners (Which?, Consumer Reports, iFixit) mostly report print-head clogs and fading, ink cost and cartridge trouble, paper feed, and fatal error codes. People asking from the computer side (Stack Exchange) mostly report connection and discovery, drivers and installation, stuck queues, and scanning. Both lists put connectivity near the top.

The often-repeated claim that "printers are the number one help-desk ticket" could not be verified. The figures in circulation (17 %, 23 %, 40 to 60 %, 50 %, attributed to Gartner or IDC) appear only in vendor and reseller blogs with no link to a primary report [5], [6]. Treat them as folklore.

Top five, by evidence of frequency:

1. **Offline, not found, Wi-Fi and setup.** Consumer Reports puts wireless trouble at about 1 in 10 printers [7]; it is the largest category on Super User (23.8 % of printer questions) and in the top two on every Stack Exchange site counted; printer setup was the third most stressful household chore in Canon's survey [4].
2. **Print quality on inkjets: clogged nozzles, streaks, faded or missing colours.** The top fault in Which?'s survey of 9,345 owners ("print head or ink jets failing"), with deteriorating print quality second [1].
3. **Ink and toner: cost, unclear levels, cartridges not recognised, lock-outs.** Consumer Reports' most common complaint (28 % of inkjets "need ink replacements too often") [3]; the largest category on iFixit (23.8 %); 48 % of Brother's UK respondents had bought the wrong ink or toner [8].
4. **Drivers, installation and OS-update breakage.** The largest category on Ask Ubuntu (28.8 %) and about 15 % on Super User and Ask Different, with well-documented mass breakages from Windows and macOS updates [9], [10], [11].
5. **Jobs stuck, paused or silently queued.** A steady 5.5 to 7 % of printer questions on all three Stack Exchange sites, and one of the two problems HP's own repair tool leads with [12]; CUPS's default error policy stops the queue after a failure and leaves it stopped [13].

Recommendation for printerkit: build first what is both frequent and automatable from the computer (connectivity diagnosis, queue repair, supply and maintenance status, the cleaning ladder with its stop rules), then the two problems where the agent can remove nearly all human error even though forums rank them lower: manual duplex on one-sided printers, and print-intent guardrails against unintended prints.

## Ranked table

Frequency evidence: W = Which? 2024 [1]; CR = Consumer Reports [7], [3]; SE = this report's Stack Exchange count, as shares of printer-tag questions on Ask Ubuntu / Super User / Ask Different [14]; iFx = this report's iFixit count [15]. Confidence says how well the rank is supported.

| Rank | Problem class | Frequency evidence | Confidence | Agent can do automatically | User must do by hand |
|---|---|---|---|---|---|
| 1 | Offline / not found / Wi-Fi / setup | CR ~1 in 10 printers; W #3 and #5; SE 15.0 / 23.8 / 14.3 %; iFx 10.4 %; Canon AU: setup 3rd most stressful chore | High | mDNS/IPP discovery, ping, IPP status, compare queue URI with current address, re-add queue by IP, check OS local-network permission, Identify-Printer | Power-cycle, read the printer's network screen, join 2.4 GHz, move closer to the router, router settings |
| 2 | Clogged nozzles, streaks, faded colour (inkjet) | W top fault; W #2 quality; CR "poor print quality"; iFx 12.1 %; SE quality/colour 3.6 / 6.6 / 5.9 % | High (inkjet owners) | Nozzle check, cleaning, deep cleaning, flush where exposed; keep the ladder's state and waits; read levels first | Judge the nozzle pattern (or photograph it), refill, leave powered off 24 h, decide on a flush |
| 3 | Ink and toner: levels, warnings, recognition, cost | CR top complaint, 28 % of inkjets; iFx 23.8 %; Brother UK 48 % bought wrong supplies; SE 0.8 / 6.3 / 0.5 % (10.2 % of Super User views) | High | Read levels and state reasons, explain -2/-3 "unknown" values, name the exact supply part, warn before ink-heavy actions | Refill or swap, reset the level counter on tank models that need it, buy supplies |
| 4 | Drivers, installation, OS-update breakage | SE 28.8 / 14.8 / 14.9 %; documented Windows and macOS incidents | High (computer side) | Prefer driverless IPP queues, detect a changed or renamed queue, re-add, fall back to IPP Everywhere / AirPrint | Approve installers, admin passwords, vendor downloads |
| 5 | Jobs stuck, paused or silently queued | SE 6.3 / 7.0 / 5.5 %; HP's repair tool leads with it | Medium-high | List jobs, re-enable a stopped queue, cancel or purge, restart the spooler, explain why it stopped | Clear the physical cause (paper, cover, ink) |
| 6 | Paper jams and feed | W #4; iFx 14.5 %; SE 0.3 / 1.8 / 0.5 % | Medium-high (hardware) | Read media-jam / media-empty state, show the model's jam-clearing page and pictures | Open covers, pull paper, clean rollers, reload paper |
| 7 | Scanning: not found, multi-page PDF, OCR, ADF vs flatbed | Ask Ubuntu scanner tag: 26.8 % "not found", 21.0 % driver; format/PDF questions draw 15 to 22 % of views on the Super User and Ask Different scanner tags | Medium-high | eSCL discovery and capabilities, scan, merge pages, OCR, choose format, pick ADF or flatbed from capabilities | Place originals, turn pages on a flatbed, clean the glass |
| 8 | Size, scaling, margins, clipping | SE 2.1 / 3.8 / 7.0 %; pattern-printing communities | Medium | Default to 100 %, warn when fit-to-page would shrink, add a measured test square | Measure the test square |
| 9 | Unintended prints, wasted paper and ink | Frequency unverified; office studies put same-day discard at 14 to 45 % [16], [17]; old jobs reprinting is a recurring forum topic [18] | Low (frequency), high (this project) | Intent guardrails, page caps, preview, purge stale jobs | Confirm |
| 10 | Waste-ink absorber / maintenance cartridge | iFx 3.5 %; Epson 2022 controversy; Canon 5B00 | Medium (rare but fatal) | Read the waste level and its convention, warn early, count ink-heavy cleanings against it | Replace the maintenance cartridge, or send for service where the pad is not user-replaceable |
| 11 | Firmware or subscription lock-outs of supplies | Litigation and press (HP, Brother); Instant Ink lock after cancellation | Medium (documented, frequency unknown) | Record firmware version, warn before updates, explain the cartridge error | Decide whether to update, buy genuine supplies |
| 12 | Manual duplex on one-sided printers | SE duplex 1.5 / 1.1 / 2.2 %; many HP community threads on order and flip | Low (frequency), high (agent leverage) | Compute page order, blank padding for odd counts, flip edge; one calibration sheet per printer, remembered | Flip and reload the stack |
| 13 | Colour accuracy (print vs screen) | Inside SE "quality/colour"; photo-printer forums | Low | Set media type and profile, avoid double colour management | Judge the print, adjust the monitor |

## How the forum counts were made

Stack Exchange: every question tagged `printing` on Ask Ubuntu (3,559, 2010 to 2026), `printer` on Super User (2,292) and `printing` on Ask Different (631), plus the scanner tags (699, 360 and 144), fetched through the public Stack Exchange API [14], [19], [20], [21]. Each title was matched against keyword patterns per problem class; one question can fall in several classes, and many titles ("printer problem") fall in none, so the shares are lower bounds that compare classes with each other, not with 100 %. Shares by view count were computed too, since a question millions read is a common problem asked once. Stack Exchange over-represents Linux and the computer side (drivers, queues) and under-represents hardware faults.

iFixit Answers: the search API returns at most 100 questions per query, so ten printer queries (brands, "inkjet", "laser printer", "printer not working", "ecotank") were merged into 462 distinct questions and classified on title plus the first 300 characters of the body [15]. This is a search-ranked sample, not a census, and it leans towards hardware repair.

The counting scripts and raw data are kept with the research working files, not in this repository.

| Class (title keywords) | Ask Ubuntu printing (n = 3,559) | Super User printer (n = 2,292) | Ask Different printing (n = 631) |
|---|---|---|---|
| Driver / install / setup | 28.8 % | 14.8 % | 14.9 % |
| Connect / discovery / offline / network | 15.0 % | 23.8 % | 14.3 % |
| Queue stuck / not printing / paused | 6.3 % | 7.0 % | 5.5 % |
| Quality / colour | 3.6 % | 6.6 % | 5.9 % |
| PDF / format / OCR (mostly print-to-PDF here) | 4.8 % | 3.0 % | 10.6 % |
| After an update or upgrade | 3.8 % | 0.9 % | 2.4 % |
| Size / scale / margin | 2.1 % | 3.8 % | 7.0 % |
| Ink / toner | 0.8 % | 6.3 % | 0.5 % |
| Duplex | 1.5 % | 1.1 % | 2.2 % |
| Jam / feed / tray | 0.3 % | 1.8 % | 0.5 % |

| Class | iFixit printer questions (n = 462) |
|---|---|
| Ink, cartridge, toner, "not recognised" | 23.8 % |
| Error code, blinking lights | 19.3 % |
| Jam, feed, rollers | 14.5 % |
| Print quality, clog, streaks | 12.1 % |
| Connectivity, offline | 10.4 % |
| Will not power on | 9.3 % |
| Waste ink, ink pad, maintenance box | 3.5 % |
| Duplex | 0.6 % |

## What the surveys say

Which? (UK, March 2024, 9,345 members and members of the public): the top fault owners experienced was the print head or ink jets failing, usually blocked nozzles; the article then lists deteriorating print quality, Wi-Fi problems, paper problems (feed and jams) and trouble connecting to other devices, without percentages for those four. Nearly half of the owners who got rid of a printer did so because a fault made it unusable [1].

Consumer Reports (US member surveys; CR's pages refused automated access, so these figures come from CR's own search snippets and syndicated coverage): wireless connection trouble affects roughly 1 in 10 printers [7]; the most common complaint is the cost and hassle of replacing ink, with 28 % of inkjets said to need ink replacements too often [3]; the latest reliability survey covered 69,886 printers bought between 2016 and 2024 and gave no inkjet brand a high reliability rating [2]. A 2013 CR test that printed intermittently, as households do, found many inkjets delivered half or less of their ink to the page, some only 20 to 30 %, the rest going to maintenance cycles; leaving the printer on reduced the waste [22].

Brother UK (2024): 48 % of home printer owners had at least occasionally bought the wrong ink or toner, and 20 % would simply replace a printer that developed a fault [8]. The page refused automated access; the figures are as reported in search snippets.

Canon Australia (October 2017, Decibel Research, sample size not published): printer setup was the third most stressful household chore after tax returns and flat-pack furniture; 13 % named printer issues their biggest technology gripe; 50 % avoid setting up a device because of the stress [4]. Write-ups disagree on some percentages (13 % or 16 %).

Help-desk claims: no primary study was found. Vendor blogs attribute 17 %, 23 % (IDC), 40 to 60 % or 50 % (Gartner) of help-desk calls to printers without citing a document [5], [6]. A help-desk vendor's claim that a visual guide posted at the printer halves printer tickets is likewise unsourced [23]. Unverifiable.

HCI research: printers appear in home-networking studies as a reason a household network exists and as a standard hard task (configuring a laptop for a networked printer), but no study measuring home printer problems directly was found. The home-networking literature argues that the usability problems come from the design of the protocols and devices themselves, not from user inexperience [24], [25], and a CHI 2019 study found that people's troubleshooting vocabulary differs from the technical terms help content uses [26]. That matters for an agent that must map "it says paused" or "it prints lines" to a diagnosis.

## The problem classes

### 1. Offline, not found, Wi-Fi and setup

Evidence: see the summary; also the many macOS Sequoia threads where printers or scanners vanished after an update and came back when re-added as AirPrint or by IP address [11], [27].

Typical causes: the printer is asleep, off or has dropped Wi-Fi; its DHCP address changed and the queue still points at the old one; a mesh router's band steering, or a 5 GHz-only network, separates a 2.4 GHz-only printer (Canon's network manual says to give 2.4 and 5 GHz separate names) [28]; Windows marks a reachable printer offline because the port's SNMP status check fails (the usual fix is to untick "SNMP Status Enabled") [29]; WSD ports; macOS's Local Network permission or a third-party firewall blocking a vendor app [27]; a vendor driver that no longer matches the OS.

Diagnosis: does the printer answer at all (mDNS/Bonjour browse, ping, IPP Get-Printer-Attributes); does the address in the queue match the one it advertises now; is it on the same subnet and band; does a driverless IPP queue work where the vendor queue fails.

Agent, automatically: discovery over mDNS (`_ipp._tcp`, `_uscan._tcp`) and IPP `printer-state` / `printer-state-reasons` [30]; compare and repair the queue URI; add a driverless IPP Everywhere / AirPrint queue [31]; ask the printer to beep or flash with the Identify-Printer operation so the user knows which device is which [32]; check the OS's local-network permission for the tools involved; recommend a DHCP reservation.

User, by hand: power-cycle the printer and the router, read the printer's network status screen or print its network configuration page, rejoin Wi-Fi from the printer's panel, move the printer, change router settings (separate 2.4 GHz name, band steering off).

### 2. Clogged nozzles, streaks, faded or missing colour (inkjet, especially ink-tank models)

Evidence: Which?'s top fault [1]; iFixit 12.1 %; Consumer Reports notes third-party ink "at times may clog the printer heads" [3]. Manufacturers advise printing at least weekly and leaving the printer powered so its automatic maintenance can run [33].

Typical causes: nozzles drying during idle periods; air in the lines after a tank ran too low; third-party ink; unplugging the printer, so the head is not capped and maintained.

When cleaning, deep cleaning or a flush is right: manufacturers converge on one ladder with stop rules. Canon (G-series driver guide): print a nozzle check; run Cleaning if results are poor; run Deep Cleaning when two Cleanings did not help; if still bad, "turn off the power, wait 24 hours without pulling out the power plug" and run Deep Cleaning again; run Ink Flush only if that fails, after checking there is enough ink, because it "consumes an extremely large amount of ink" and running it with too little ink "may cause a failure" [34]. Epson: Head Cleaning for gaps or faint print; Power Cleaning only for a blank pattern or a colour still completely missing after several cleanings, with each tank at least a third full and 12 hours between Power Cleanings; do not repeat it, contact support instead [35]; one Epson manual adds that Power Cleaning shortens the ink pads' life [36]. HP: if the print quality report shows no defects there is no reason to clean, since cleaning wastes ink [37]. Note: Canon's wait is 24 hours powered off but still plugged in.

Diagnosis: a nozzle check pattern read against the manual's good and bad pictures; ink levels first (a low tank mimics a clog); how many cleanings have already run (each one feeds the waste-ink absorber).

Agent, automatically: print the nozzle check (with consent, since it uses paper and ink); run cleaning steps where the printer exposes them (the CUPS command-file format defines `Clean` and `PrintSelfTestPage` [38]; `escputil` runs nozzle checks and head cleaning on Epson models [39]; some models expose them only on the printer's web page); keep the ladder's state and timers across sessions; refuse to escalate when ink is too low; count ink-heavy steps against the maintenance cartridge.

User, by hand: compare the printed pattern with the manual's picture (or photograph it for the agent), refill, leave the printer off for 24 hours, decide whether a flush is worth the ink.

### 3. Ink and toner: levels, warnings, recognition, cost

Evidence: Consumer Reports' top complaint [3]; iFixit 23.8 %; Brother UK 48 % wrong purchases [8]; Super User's ink and toner questions are 6.3 % of questions but 10.2 % of views.

Typical causes of confusion: levels are estimates, not measurements. HP says its warnings are "for planning purposes only" and may be wrong for refilled cartridges [40]. Epson ink-tank models do not sense the tank; the owner must reset the level after refilling, and Epson asks owners to check the tanks by eye [41]. The standards encode the vagueness: the Printer MIB's supply level can be -2 (unknown) or -3 (the printer knows there is "some supply") [42], and CUPS's `marker-levels` uses -1, -2 and -3 in the same way [43]. Recognition errors come from chips, wrong part numbers, and firmware or subscription locks (class 11).

Diagnosis: read every supply with its type, colour and level; say plainly when the printer only knows "some left".

Agent, automatically: read levels and alerts over IPP (`marker-levels`, `marker-low-levels`, and `printer-state-reasons` such as `marker-supply-low` and `toner-low` [30]; `printer-supply` in PWG 5100.13 [32]) or SNMP (`prtMarkerSuppliesTable` [42]); name the exact replacement part; warn before ink-heavy maintenance; remind the owner to reset the level after a refill.

User, by hand: refill or swap, reset the counter on the printer's panel when the model requires it (Epson's computer software cannot [41]), buy supplies.

### 4. Drivers, installation and OS-update breakage

Evidence: Ask Ubuntu 28.8 %. Large incidents: in December 2023 a Windows Update metadata error renamed printers of every brand to "HP LaserJet M101-M106" and installed the HP Smart app [9]; the 2021 PrintNightmare patches broke network printing for many HP, Canon and Zebra printers and restricted driver installation [10], [44]; macOS Sequoia updates left Canon, Epson and HP owners without drivers or discovery [11], [27]. Microsoft is ending servicing of third-party printer drivers in favour of Mopria/IPP driverless printing, and Windows protected print mode removes printers that use third-party drivers [45], [46].

Agent, automatically: prefer driverless IPP queues; detect after an OS update that a queue vanished, was renamed or changed driver, and recreate it. On macOS, "Reset printing system" deletes every printer, job record and preset, so it is a last resort that needs consent [47].

User, by hand: admin passwords, approving vendor installers, OS permission prompts.

### 5. Jobs stuck, paused or silently queued

Evidence: 5.5 to 7 % of printer questions on all three Stack Exchange sites; HP Print and Scan Doctor leads with "printer offline" and "jobs stuck in the queue", and also restarts the spooler and fixes port mismatches [12].

Typical causes: under CUPS (Linux and macOS), the default `ErrorPolicy stop-printer` stops the queue after a failed job, and it stays stopped until re-enabled even after the fault is fixed [13]; Windows spooler hangs; a job held for authentication or for a paper size the printer lacks; the job went to another printer because Windows switched the default to the last one used [48].

Agent, automatically: list queues and jobs, read `printer-state-reasons`, re-enable a stopped queue, cancel or purge, restart the spooler, explain in one sentence why the queue stopped.

User, by hand: fix the physical cause the state reasons name (paper, cover, ink).

### 6. Paper jams and feed problems

Evidence: Which? #4 [1]; iFixit 14.5 %. HP names overloading the tray, mixing paper thicknesses and unsuitable paper as causes [49]; "false" jams come from worn or dirty rollers, sensors, or scraps left inside [50].

Agent, automatically: read `media-jam`, `media-empty`, `cover-open` [30]; show the model's own jam-clearing page with its pictures; stop resubmitting jobs while jammed.

User, by hand: everything physical (opening covers, removing paper, cleaning rollers, reloading). This is where verbatim manual pages and pictures pay off most.

### 7. Scanning: scanner not found, multi-page PDF, OCR, ADF vs flatbed

Evidence: on Ask Ubuntu's scanner tag, 26.8 % of titles are "not found / not detected" and 21.0 % are about drivers; on Super User and Ask Different, format, PDF and OCR questions are 8 to 10 % of questions but 15 to 22 % of views, so few ask and many search.

Typical causes: vendor scan apps blocked by macOS's Local Network permission or a firewall [27]; WSD discovery is unreliable where eSCL is easier [51]; flatbed apps save one file per page unless told to combine (Apple's Printers & Scanners can combine pages into one PDF and run OCR when PDF is chosen [52]).

Agent, automatically: discover scanners over eSCL (`_uscan._tcp`) and read their capabilities (platen, ADF, duplex ADF, resolutions); scan; merge pages into one PDF; OCR (OCRmyPDF [53]); choose the format from the purpose (PDF for documents, PNG or JPEG for photos).

User, by hand: place each original, turn pages on a flatbed (the agent prompts page by page), clean the glass.

### 8. Size, scaling, margins and clipping

Evidence: SE 2.1 / 3.8 / 7.0 %. Communities that need true scale (sewing patterns, templates, labels) all teach the same fix: choose 100 % or "Actual size", turn off fit-to-page, and measure a printed test square before printing the whole job, because fit-to-page shrinks a page to roughly 94 to 96 % [54], [55].

Agent, automatically: default to 100 %; warn when the content is larger than the printable area and say what fit-to-page would do; add or point to a test square when scale matters; check the queue's paper size against the document.

User, by hand: measure the square.

### 9. Unintended prints and wasted paper and ink

Evidence: frequency cannot be verified. Office studies (vendor-run) put same-day discard of printed pages at 14 % (Lexmark, Europe) to 45 % (Xerox) [16], [17]. Forums carry recurring reports of old jobs printing when a printer is switched back on [18], of jobs going to the wrong printer [48], and of internet-exposed printers printing strangers' jobs (50,000 printers in the 2018 port-9100 incident) [56].

Agent, automatically: intent guardrails (explicit request, printable file type, page cap), a preview with the page count before sending, purge stale jobs that would print on power-on, never retry a print silently.

User, by hand: confirm.

### 10. Waste-ink absorber and maintenance cartridge errors

Evidence: iFixit 3.5 %; rare, but the printer refuses to print. Epson's "ink pad at end of service life" message stops older models until serviced; in 2022 Epson said most users would never see it and pointed to a low-cost pad replacement service [57], [58]. Canon's support code 5B00 means the absorber is full and printing stops; on older models it is not user-replaceable [59]. Newer ink-tank models have a user-replaceable maintenance box (Epson) or maintenance cartridge (Canon MC-G02, which retailers list for the G3020) [60], [61].

Diagnosis trap: the conventions point opposite ways. The Printer MIB reports a receptacle's level as the remaining space [42]; CUPS treats waste tanks as supplies that fill up, with `marker-high-levels` marking near-full [43]. Read the level together with its thresholds and its source before telling a user it is nearly full or nearly empty.

Agent, automatically: read the waste level and thresholds, warn early, count ink-heavy cleanings against it, name the replacement part.

User, by hand: replace the maintenance cartridge, or send the printer for service.

### 11. Firmware and subscription lock-outs of supplies

Evidence: HP's "Dynamic Security" firmware has drawn repeated class actions; one settlement lets owners of covered LaserJets decline firmware updates that contain it [62], [63]. In 2025 Brother was accused of firmware updates that degrade third-party toner, which it denied [64]. HP Instant Ink cartridges stop working when the subscription ends [65]. Frequency among home users is unknown.

Agent, automatically: record the firmware version, warn before an update when third-party supplies are installed, explain cartridge errors in plain words.

User, by hand: decide on updates and supplies.

### 12. Manual duplex on one-sided printers

Evidence: duplex is 1.1 to 2.2 % of Stack Exchange printer questions, and the HP community has many threads about wrong order and upside-down backs [66], [67]. Microsoft's own advice is to run a test first "to determine the correct way to reload the pages for the printer you're using" [68]; Epson's drivers print one side, then pop up reload instructions and warn to let the ink dry [69].

Typical causes: the reload orientation differs by paper path; page order (front to back or back to front); flip on long or short edge (landscape documents need the short edge); an odd page count leaves the last sheet without a back.

Agent, automatically: compute the two passes, reverse the order when the paper path needs it, pad odd counts with a blank, set the flip edge from the document's orientation, and run a one-time calibration sheet whose result it stores per printer, so the user never guesses again.

User, by hand: flip and reload the stack, once per job.

### 13. Colour accuracy

Evidence: concentrated in photo-printer forums. The usual cause of "prints darker than the screen" is a monitor that is too bright; then a wrong media type or profile, or colour managed twice, by the application and by the driver [70], [71].

Agent, automatically: set media type and profile, make sure only one side manages colour.

User, by hand: judge the print, adjust or calibrate the monitor.

## What users wish software did, and what support content works

Self-service mostly fails today: in Gartner's 2024 survey of 5,728 customers, only 14 % had their issue fully resolved in self-service (36 % even for "very simple" issues); in more than 43 % of failures customers could not find relevant content, and 45 % felt the company did not understand what they were trying to do [72]. An agent that reads the printer's state first and then shows the matching manual page addresses both failures.

The manufacturers' own tools show which repairs they found worth automating: HP Print and Scan Doctor fixes offline printers, stuck queues, spooler faults, driver updates and port mismatches [12]. Microsoft moved its printer troubleshooter into the Get Help app while retiring the older troubleshooting platform [73]. Neither guides the physical steps.

Support content: model-specific web manuals with one page per error code and step pictures (Canon's ij.manual.canon pages, Epson's per-model FAQs) are the best source to quote verbatim. For procedures, video tutorials beat paper ones in one controlled study of software learning but helped less once the video was gone, and the literature overall is mixed [74]. Two practices from the evidence above transfer directly: verify by measurement (the sewing test square), and calibrate once with a test sheet (Microsoft's duplex advice).

Buying advice is itself a support signal: the most common recommendation on enthusiast forums, and in The Verge's tongue-in-cheek guides, is to "just buy a Brother laser" and so avoid inkjet clogs and ink costs [75]. Inkjet owners are the population that needs the most help.

## REFERENCES

1. [Which?. Top 5 printer problems and how to fix them (survey of 9,345, March 2024)](https://which.co.uk/news/article/top-5-printer-problems-and-how-to-fix-them-aORqp8e07h2Z)
2. [Consumer Reports. Most and least reliable printer brands](https://www.consumerreports.org/printers/most-and-least-reliable-printer-brands/)
3. [Consumer Reports. Epson printers lose CR recommendation over reliability issues](https://www.consumerreports.org/electronics-computers/printers/epson-printers-lose-cr-recommendation-over-reliability-issues-problems-with-some-hp-models-a9565908563/)
4. [GadgetGuy. Tech setup can be daunting (Canon Print Assist survey, 2017)](https://www.gadgetguy.com.au/tech-setup-can-daunting/)
5. [Vasion. The logic behind PrinterLogic (vendor blog repeating the Gartner help-desk claim)](https://vasion.com/blog/the-logic-behind-printerlogic/)
6. [imageOne. Three printing stats that are terrifying to your IT budget (vendor blog)](https://www.imageoneway.com/blog/three-printing-stats-that-are-terrifying-to-your-it-budget)
7. [Consumer Reports. How to solve your wireless printer problems](https://www.consumerreports.org/electronics-computers/printers/how-to-solve-wireless-printer-problems-a2159236122/)
8. [Brother UK. How to fix the 3 biggest home printer problems (2024)](https://www.brother.co.uk/brother-for-home/blog/your-home-office/2024/how-to-fix-the-3-biggest-home-printer-problems)
9. [Tom's Hardware. Windows Update renames every installed printer HP LaserJet M106 and installs HP Smart (Dec 2023)](https://www.tomshardware.com/peripherals/printers/windows-update-renames-every-installed-printer-hp-laserjet-ultra-m106-changes-icons-and-forces-install-of-hp-smart-app)
10. [Windows Central. Some printers won't work following Microsoft's patch for PrintNightmare](https://www.windowscentral.com/printnightmare-patch-microsoft-causing-some-printers-stop-working)
11. [Apple Community. macOS Sequoia update disrupts Canon printer communication](https://discussions.apple.com/thread/255895247)
12. [HP. HP Print and Scan Doctor](https://support.hp.com/in-en/help/printscandoctor-printing-problems)
13. [CUPS. cupsd.conf(5): ErrorPolicy (stop-printer is the default)](https://www.cups.org/doc/man-cupsd.conf.html)
14. [Stack Exchange API v2.3 (data source for this report's counts)](https://api.stackexchange.com/docs)
15. [iFixit API v2.0 (data source for this report's counts)](https://www.ifixit.com/api/2.0/doc)
16. [Computerwoche. Lexmark: wasted paper costing European businesses](https://www.computerwoche.de/article/2620040/lexmark-wasted-paper-costing-european-businesses.html)
17. [Green Matters. Office workers throw away printed documents (Xerox research)](https://www.greenmatters.com/news/office-waste-printed-documents-never-used)
18. [Canon Community. PIXMA TR4520 prints old jobs](https://community.usa.canon.com/t5/Desktop-Inkjet-Printers/PIXMA-TR4520-prints-old-jobs/m-p/299025)
19. [Ask Ubuntu. Questions tagged printing](https://askubuntu.com/questions/tagged/printing)
20. [Super User. Questions tagged printer](https://superuser.com/questions/tagged/printer)
21. [Ask Different. Questions tagged printing](https://apple.stackexchange.com/questions/tagged/printing)
22. [Consumer Reports. Press release: $100-plus of wasted printer ink a year may never hit the page (2013)](https://www.consumerreports.org/media-room/press-releases/2013/06/consumer-reports-finds-100-plus-of-wasted-printer-ink-a-year-may-never-hit-the-page/)
23. [ManageEngine. 6 help desk hacks to reduce your ticket volume (vendor e-book)](https://download.manageengine.com/analytics-plus/docs/e-book_itsm.pdf)
24. [Edwards WK, Grinter RE, et al. Home networking and HCI: what hath god wrought? CHI 2007](https://dl.acm.org/doi/10.1145/1240624.1240712)
25. [Poole ES, Chetty M, et al. More than meets the eye: transforming the user experience of home network management. DIS 2008](https://sites.cc.gatech.edu/fac/keith/pubs/dis08-sketching.pdf)
26. [A preliminary study of the role of language in home network troubleshooting. CHI 2019 LBW](https://dl.acm.org/doi/10.1145/3290607.3312856)
27. [Apple Community. Epson scanner problems since updating to Sequoia 15.2](https://discussions.apple.com/thread/255894451)
28. [Canon. Network manual: mesh routers, band steering and 2.4 GHz](https://ij.manual.canon/ij/webmanual/Network123/1.0/EN/NW1/nw1_r01.html)
29. [Microsoft Q&A. Network printer shows offline (SNMP Status Enabled)](https://learn.microsoft.com/en-us/answers/questions/2410476/network-printer-shows-offline)
30. [IETF. RFC 8011: Internet Printing Protocol/1.1 Model and Semantics](https://datatracker.ietf.org/doc/html/rfc8011)
31. [PWG. IPP Everywhere](https://www.pwg.org/ipp/everywhere.html)
32. [PWG 5100.13. IPP Job and Printer Extensions Set 3 (Identify-Printer, printer-supply)](https://ftp.pwg.org/pub/pwg/candidates/cs-ippjobprinterext3v10-20120727-5100.13.pdf)
33. [HP Tech Takes. Do ink tank printers dry out?](https://www.hp.com/us-en/tech-takes/printers/maintenance/do-ink-tank-printers-dry-out.html)
34. [Canon. G1020 series printer driver guide: Cleaning the print heads](https://ij.manual.canon/ij/webmanual/PrinterDriver/W/G1020%20series/1.0/EN/PPG/dg-c_cleaning.html)
35. [Epson Europe. When to perform a Power Clean](https://www.epson.eu/en_EU/faq/KA-02055)
36. [Epson. M2110 series user guide: Running Power Cleaning](https://download4.epson.biz/sec_pubs/m2110_series/useg/en/GUID-6192A370-6B75-4CB0-B1E2-2735870A8758.htm)
37. [HP. Clean the printhead (support document c05055136)](https://support.hp.com/us-en/document/c05055136)
38. [CUPS. Command file format (Clean, PrintSelfTestPage, ReportLevels)](https://www.cups.org/doc/spec-command.html)
39. [Debian manpages. escputil(1): Epson maintenance (nozzle check, head clean, ink levels)](https://manpages.debian.org/testing/escputil/escputil.1.en.html)
40. [HP. Ink level warnings and estimates](https://support.hp.com/us-en/document/ish_2040437-1861124-16)
41. [Epson Europe. How to reset ink levels on an EcoTank printer](https://www.epson.eu/en_EU/faq/KA-02079)
42. [IETF. RFC 3805: Printer MIB v2](https://datatracker.ietf.org/doc/html/rfc3805)
43. [CUPS. Implementation of the CUPS IPP extensions (marker-levels, marker-high-levels)](https://www.cups.org/doc/spec-ipp.html)
44. [Microsoft. KB5005010: Restricting installation of new printer drivers after the July 2021 updates](https://support.microsoft.com/en-us/help/5005010)
45. [Microsoft. End of servicing plan for third-party printer drivers on Windows](https://learn.microsoft.com/en-us/windows-hardware/drivers/print/end-of-servicing-plan-for-third-party-printer-drivers-on-windows)
46. [Microsoft. Windows protected print mode](https://learn.microsoft.com/en-us/windows/modern-print/windows-protected-print-mode/windows-protected-print-mode)
47. [Apple. Reset the printing system on Mac](https://support.apple.com/guide/mac-help/mh14001/mac)
48. [Parallels KB. Default printer changes to the last used printer (Let Windows manage my default printer)](https://kb.parallels.com/en/123834)
49. [HP. Paper jams](https://support.hp.com/my-en/help/printer/paper-jam)
50. [HP Community. False paper jam error on HP printers: troubleshooting guide](https://h30434.www3.hp.com/t5/Printers-Knowledge-Base/False-Paper-Jam-Error-on-HP-Printers-Troubleshooting-Guide/ta-p/9584704)
51. [sane-airscan: SANE backend for eSCL and WSD scanners](https://github.com/alexpevzner/sane-airscan)
52. [Apple. Scan images or documents using a scanner and your Mac](https://support.apple.com/en-ca/HT204790)
53. [OCRmyPDF](https://github.com/ocrmypdf/OCRmyPDF)
54. [Seamwork. The test square on my digital pattern is too small](https://help.seamwork.com/hc/en-us/articles/360004182294-The-test-square-on-my-digital-pattern-is-too-small)
55. [FreeSewing. Printing issues FAQ](https://freesewing.eu/docs/about/faq/printing-issues/)
56. [Engadget. Hacker hijacks 50,000 printers to tell people to subscribe to PewDiePie (2018)](https://www.engadget.com/2018-11-30-pewdiepie-printer-hack-thehackergiraffe.html)
57. [The Register. Epson clarifies end-of-service-life ink pad warning (Aug 2022)](https://www.theregister.com/2022/08/15/epson_ink_pad/)
58. [Epson. Printer parts "service required" message](https://epson.com/support/wa00369)
59. [Canon. Support code 5B00 (TS8800 series)](https://ij.manual.canon/ij/webmanual/ErrorCode/TS8800%20series/EN/ERR/5B00.html)
60. [Epson. How do I replace the maintenance box? (ET-3750)](https://epson.com/faq/SPT_C11CG20201~faq-0000806-et3750)
61. [CDW. Canon MC-G02 maintenance cartridge (listed for PIXMA G3020)](https://cdw.com/product/canon-mc-g02-maintenance-cartridge/7054155)
62. [Techdirt. HP hit with yet another lawsuit over bricking printers that use third-party ink (Jan 2024)](https://www.techdirt.com/2024/01/11/hp-hit-with-yet-another-lawsuit-over-bricking-printers-that-use-third-party-ink-cartridges/)
63. [HP. Notice of proposed class action settlement (Dynamic Security)](https://support.hp.com/us-en/document/ish_11775540-11775594-16)
64. [The Register. Brother denies firmware blocks third-party toner (Mar 2025)](https://www.theregister.com/2025/03/06/brother_firmware_update_toner/)
65. [HP Community. Instant Ink cartridges stop working](https://h30434.www3.hp.com/t5/HP-Instant-Ink/Instant-Ink-cartridges-stop-working/m-p/8488360)
66. [HP Community. P1102w manual duplex printing in wrong order](https://h30434.www3.hp.com/t5/LaserJet-Printing/P1102w-Manual-Duplex-Printing-in-wrong-order/m-p/6548772)
67. [HP Community. The second page on two-sided printing is upside down](https://h30434.www3.hp.com/t5/Printer-Setup-Software-Drivers/The-second-page-on-two-sided-printing-is-upside-down-How-do/td-p/9456346)
68. [Microsoft. Print on both sides of the paper (duplex printing) in Word](https://support.microsoft.com/en-us/office/print-on-both-sides-of-the-paper-duplex-printing-in-word-2cd60d2f-3a57-4210-96ac-9a6ca71ca7a3)
69. [Epson Europe. 2-sided printing (XP-30/XP-33 user guide)](https://support.epson-europe.com/onlineguides/en/xp30_xp33/html/vari_3.htm)
70. [Adobe Community. Pictures print darker than they appear on screen](https://community.adobe.com/t5/photoshop-ecosystem-discussions/pictures-print-darker-than-they-appear-on-screen/m-p/14866826)
71. [Canon UK. Six steps to getting perfect prints with ICC profiles](https://www.canon.co.uk/pro/stories/perfect-prints-with-icc-profiles)
72. [Gartner. Survey finds only 14% of customer service issues are fully resolved in self-service (Aug 2024)](https://www.gartner.com/en/newsroom/press-releases/2024-08-19-gartner-survey-finds-only-14-percent-of-customer-service-issues-are-fully-resolved-in-self-service)
73. [Microsoft. Deprecation of MSDT and MSDT troubleshooters](https://support.microsoft.com/en-us/windows/deprecation-of-microsoft-support-diagnostic-tool-msdt-and-msdt-troubleshooters-0c5ac9a2-1600-4539-b9d0-069e71f9040a)
74. [van der Meij H, van der Meij J. A comparison of paper-based and video tutorials for software learning. Computers & Education 2014;78:150-159](https://research.utwente.nl/en/publications/a-comparison-of-paper-based-and-video-tutorials-for-software-lear/)
75. [Tsai M. Just get a Brother (quoting The Verge's printer buying guide), 2023](https://mjtsai.com/blog/2023/12/27/just-get-a-brother)
