# Existing tools, libraries, protocols and specs for an agentic printer and scanner tool

Research date: 2026-12-10. Scope: what a new open-source tool, letting AI agents print, scan, read status and supplies, run maintenance and fetch manuals on home and office printers (macOS first, Linux second, Windows nice-to-have), can reuse. Star counts, releases and licences were read from GitHub, PyPI and npm on the research date; anything not checked is marked as such.

## Summary

- **Printing and status have a solid, standard core: IPP.** IPP Everywhere v1.1 (PWG 5100.14-2020) requires every physical printer to report `printer-supply` (ink levels encoded from the Printer MIB), `printer-state-reasons`, and to support `Identify-Printer`; `printer-alert` is recommended [1]. CUPS's `ipp` backend relays the vendor-neutral `marker-*` attributes to queues [2]. Both macOS and Linux ship CUPS with `lp`, `lpstat`, `ippfind` and `ipptool` (verified on macOS 15.7: Apple CUPS 2.3.4, with the stock `.test` files in `/usr/share/cups/ipptool/`).
- **Maintenance (cleaning, nozzle check, alignment) has no standard network path.** No IPP operation exists for it. CUPS's command files (`Clean all`, `PrintSelfTestPage`, `ReportLevels`) only run when a vendor driver installs an `application/vnd.cups-command` filter, and the PPDs CUPS generates for driverless (IPP Everywhere/AirPrint) queues contain none. I checked this in the CUPS source [3]. So on a driverless consumer inkjet, an IPP clean is not possible. Maintenance is vendor-specific and out of band: Canon through its Remote UI CGI calls or IVEC jobs over CHMP/HTTP, Epson through "remote mode" ESC/P2 packets over LPR or port 9100, Brother through its web interface, and HP through HPLIP (Linux).
- **Scanning: eSCL (AirScan) is the common protocol, and the spec is public** (free click-through download from Mopria since 2021) [4][5]. The reference client is sane-airscan (C, GPL-2.0+ with a linking exception) [6]. **No mature Python eSCL client library exists**; the existing ones are small, old or AGPL. This is a gap the tool should fill with a small module of its own.
- **Prior art for "agent + printer" is young and thin.** About 15 MCP servers and skills exist, all created in 2025-2026 and none above ~15 stars. The closest whole designs are Platen (Go, MIT: IPP plus eSCL, MCP, no CUPS) [7] and printer-cli (Python, MIT: IPP, eSCL, SNMP, Epson remote-mode cleaning, agent mode) [8]. None does generic maintenance.
- **Manuals:** every vendor serves PDFs with usable `ETag`/`Last-Modified`, but only Canon carries a version suffix (`_V03`) in the file name, and old Canon revisions return 404. Key a refresh job on vendor document ids and content hashes, not on URLs. Never fetch from ManualsLib: its terms ban automated access [9].

### Recommendation

**Python (core, CLI, MCP surface): depend on**

- `aioipp` (MIT, maintained fork of `pyipp`, the library Home Assistant uses) for IPP status, supplies and generic operations [10][11]. Extend it to read `printer-supply` and `printer-alert`, which it does not parse today.
- The system's CUPS CLIs (`lp`, `lpstat`, `cancel`, `ippfind`, `ipptool`) as the default print and queue seam, since they are present on macOS and Linux with no install.
- `pysnmp` (BSD-2) or the pure-Python `puresnmp` (MIT) for the Printer-MIB fallback [12][13].
- `zeroconf` (LGPL-2.1) for mDNS discovery of `_ipp._tcp`, `_ipps._tcp`, `_uscan._tcp` and `_uscans._tcp` [14].
- `pypdf` (BSD-3) for page counting, even/odd, reversing, N-up and booklets in pure Python [15], with `qpdf` (Apache-2.0) or `pikepdf` (MPL-2.0) as the heavier option [16][17].
- `brother` (Apache-2.0) for Brother status over SNMP [18].

**Python: wrap as optional extras**

- `epson_print_conf` / `PyPrintLpr` (EUPL-1.2, copyleft) for Epson ink, waste counters, nozzle check and cleaning [19][20].
- HPLIP's `hp-clean`, `hp-align` and `hp-levels` on Linux [21].

**Python: build small modules of its own**

- An eSCL client, studying sane-airscan, OpenPrinting go-mfp, stapelberg/airscan and SwiftESCL [6][22][23][24].
- A Canon Remote UI / IVEC maintenance client, studying canon_rui.py, canon-universal-driver's IVEC write-up and pixma-rs [25][26][27].
- A macOS ImageCaptureCore scanner backend via PyObjC (MIT) as the native fallback [28].

**JS/TS: depend on**

- `@sealsystems/ipp` (MIT, maintained fork of `ipp`) [29]
- `net-snmp` (MIT) [30]
- `bonjour-service` (MIT) [31]
- A maintained `pdf-lib` fork, `@cantoo/pdf-lib` or `@pdfme/pdf-lib` (MIT; upstream `pdf-lib` has not released since 2021) [32][33][34]
- `pdfjs-dist` (Apache-2.0) for page counts and previews [35]

There is no JS eSCL library worth depending on. A browser page cannot talk to LAN printers directly (plain HTTP, no CORS, mixed content, Private Network Access), so device I/O needs a local process (Node or Python). The browser can still do the PDF work: imposition and previews.

**Study only:**

- CUPS/libcups3/PAPPL and the `ipptool` `.test` files [36][37][38]
- sane-airscan [6]
- Platen, printer-cli, steveclarke/mcp-printer (safety rails) [7][8][39]
- Home Assistant's IPP integration (sensor model) [11]
- Gutenprint `escputil` (Epson byte sequences) [40]
- canon-universal-driver, canon_rui.py, cannon-manager (no licence: read, do not copy) [26][25][41]

**Avoid:**

- `pycups` (GPL-2.0 C extension over the old libcups2 API; the CLIs do the same with no build) [42]
- The original npm `ipp` (last published 2018) [43]
- `cups-bjnp` and the old Canon BJL raw commands (ignored by current firmware) [44][45]
- `libinklevel` (USB-centric) [46]
- PyMuPDF (AGPL) unless the project is AGPL [47]
- Any automated fetching from ManualsLib [9]

## 1. IPP and CUPS

### Specs that matter

| Spec | What it gives the tool | Status |
|---|---|---|
| RFC 8011 / RFC 8010 (IPP/1.1, STD 92) [48][49] | Operations (Print-Job, Get-Printer-Attributes, Get-Jobs, Cancel-Job), `printer-state`, `printer-state-reasons`, `printer-state-message` | Internet Standard (2017) |
| PWG 5100.12 (IPP 2.x) [50] | IPP 2.0/2.1/2.2 conformance levels; a 2024 edition (`std-ippbase23-20241108-5100.12`) exists | Standard |
| PWG 5100.14-2020 IPP Everywhere v1.1 [1] | Driverless baseline. **Identify-Printer** is REQUIRED for physical devices. `printer-supply`, `printer-supply-description` and `printer-supply-info-uri` are required for printers with marker supplies. `printer-alert` and `printer-alert-description` are RECOMMENDED. PWG Raster and JPEG are required; PDF is optional | Published. v2.0 is a stable draft, not yet published [50] |
| PWG 5100.13-2023 IPP Driver Replacement Extensions v2.0 (NODRIVER, the successor of JPS3) [51] | Defines Identify-Printer (`identify-actions`: display, flash, sound, speak), `printer-supply*`, `printer-strings-uri`, `printer-config-change-*` | Candidate Standard |
| PWG 5100.9-2009 Printer State Extensions [52] | `printer-alert`, `printer-alert-description` (rows of the Printer MIB `prtAlertTable` as IPP strings), plus extra `printer-state-reasons` keywords | Candidate Standard |
| PWG 5100.22-2025 IPP System Service v1.1 [53] | System-level operations (power, restart, resources), not maintenance | Candidate Standard |
| IANA IPP registry [54] | The authoritative list of `printer-state-reasons` keywords (e.g. `marker-supply-low`, `marker-supply-empty`, `marker-waste-almost-full`, `media-empty`, `media-jam`, `cover-open`, `door-open`, `toner-low`) | Living registry |

**Supplies.** `printer-supply` values are semicolon-separated strings that mirror `prtMarkerSuppliesTable`, for example `index=1;class=supplyThatIsConsumed;type=ink;unit=percent;maxcapacity=100;level=55;colorantname=cyan;` [51]. CUPS also defines its own extension attributes `marker-names`, `marker-colors`, `marker-levels` (-1 means unknown), `marker-low-levels`, `marker-high-levels`, `marker-types` and `marker-message` [2]. Its `ipp` backend copies the printer's `marker-*` and `printer-alert` values onto the queue [55]. AirPrint printers commonly report `marker-*` directly. A tool should read both families: `printer-supply` is the standard one and carries capacity and units, while `marker-*` is what most clients (macOS, Home Assistant) show. `printer-supply-info-uri` usually points at the printer's own web page, the human fallback. Apple's TN2144 describes how macOS gets supply levels [56].

**Can a head clean be triggered over IPP?** Not by any standard operation. CUPS's command-file format [57] (`Clean all|black|color`, `PrintAlignmentPage n`, `PrintSelfTestPage`, `ReportLevels`, `ReportStatus`, `SetAlignment`, `AutoConfigure`) is sent as a job with `document-format=application/vnd.cups-command`. It works only when the queue's driver declares a command filter (`*cupsFilter2` for `vnd.cups-command`, listed in `*cupsCommands`). For PostScript PPDs, CUPS adds the generic `commandtops` itself. CUPS's driverless PPD generator (`_ppdCreateFromIPP` in `cups/ppd-cache.c`) writes filters only for PDF, JPEG, PNG, URF and PWG Raster, and sets `*cupsSNMPSupplies: False` [3]. A driverless or AirPrint queue on a consumer inkjet therefore advertises no `printer-commands` beyond the defaults and has no filter to run a clean. Only vendor drivers honour them. Gutenprint ships `commandtoepson` and `commandtocanon` filters, but the Canon one emits old BJL commands that current PIXMA/G-series firmware ignores [45][58].

One hypothesis is worth a test before ruling it out: some printers accept `application/octet-stream` over IPP. If so, a vendor maintenance job (a Canon IVEC "Cleaning" job, an Epson remote-mode packet) could be submitted as raw print data through IPP. canon-universal-driver sends IVEC in-band over USB [26]. I found no report confirming this over IPP on the network.

### Libraries and tools

| Tool | Lang | Licence | Maturity (2026-12-10) | Verdict |
|---|---|---|---|---|
| CUPS (OpenPrinting) [36] | C | Apache-2.0 | 1.8k★, v2.4.21 released 2026-12-08; macOS ships Apple CUPS 2.3.4 | **Depend** (system CLIs: `lp`, `lpstat`, `cancel`, `lpoptions`, `ippfind`) |
| `ipptool` + `.test` files [59] | C (CLI) | Apache-2.0 | Ships with macOS and CUPS. Stock tests include `get-printer-attributes.test`, `identify-printer.test`, `identify-printer-display.test`, `ipp-everywhere.test`, `print-job-and-wait.test`, `get-jobs.test`, `cancel-current-job.test`. Output as text, CSV (`-c`) or XML plist (`-X`) | **Wrap** for diagnostics and conformance probing, or **study** as executable documentation of each operation |
| libcups3 [37] | C | Apache-2.0 | 84★, v3.0.5 released 2026-11-27 (the CUPS 3 client library) | **Study** |
| PAPPL [38] | C | Apache-2.0 | 354★, v1.4.13 released 2026-11-27. Printer-application framework that models supplies and Identify | **Study** (its supply and state-reason model) |
| ippsample [60] | C | Apache-2.0 | PWG reference implementation (`ippeveprinter`, `ippserver`) | **Study**; also a test double for CI (a fake printer) |
| pycups [42] | C ext. | GPL-2.0+ | 114★, v2.0.4 released 2024-04 | **Avoid** (GPL, needs a C build, libcups2 API) |
| pyipp [61] | Python (async) | MIT | 59★, 0.17.2 released 2025-06. Monitoring-focused; `execute()`/`raw()` allow any operation | Superseded by aioipp |
| aioipp [10] | Python (async, aiohttp) | MIT | 0.22.0 released 2026-11-30. Maintained fork of pyipp, keeps the `pyipp` import name, adds page counters, and is used by Home Assistant core [11]. Its encoder appends document `data`, so Print-Job works through `execute()` | **Depend** (read `printer-supply`/`printer-alert` on top) |
| pyipptool, pkipplib | Python | various | Last released 2014 and 2009 | **Avoid** |
| `ipp` (npm) [43] | JS | MIT (npm metadata; no licence file in repo) | 426★, last published 2018-02 | **Avoid** (unmaintained) |
| `@sealsystems/ipp` [29] | JS | MIT | 2.11.0 released 2025-12. Maintained fork of the above | **Depend** (JS side) |
| ipp-usb [62] | Go | BSD-2 | 212★, active. IPP-over-USB daemon for Linux (makes USB printers appear on localhost IPP and eSCL) | **Study**; recommend to Linux users with USB printers |

## 2. SNMP: Printer-MIB and Host Resources MIB

- **What is there.** Printer MIB v2 (RFC 3805) [63]: `prtMarkerSuppliesTable` (1.3.6.1.2.1.43.11.1.1: description, type, unit, max capacity, level), `prtAlertTable` (43.18), `prtInputTable` (trays), `prtMarkerTable` (lifetime counters). Host Resources MIB (RFC 2790) [64]: `hrPrinterStatus` and the `hrPrinterDetectedErrorState` bit string (low paper, no paper, low toner, no toner, door open, jammed, offline, service requested). Level values -2 (unknown) and -3 ("some remaining") are legal and common on inkjets.
- **Who answers.**
  - **Brother:** yes, and richly through private OIDs. bieniu/brother reads them, and Home Assistant's Brother integration is built on it [18][65].
  - **Epson:** yes. Standard MIB plus Epson's private `EPSON-CTRL` OIDs, which epson_print_conf uses for ink, waste counters and EEPROM [19].
  - **HP:** generally yes.
  - **Canon PIXMA/G-series:** weakest. User reports show the standard supplies table returning -2 for every ink, with usable data only under Canon's private branch 1.3.6.1.4.1.1602 [66]. SNMP may also be off by default.
  - IPP `printer-supply` is mandated by IPP Everywhere and is the better first source. Use SNMP as a fallback, and for `prtAlertTable` details on printers that do not send `printer-alert`.
- **Libraries.** `pysnmp` (lextudio, BSD-2, 160★, 7.1.35 released 2026-12-05) [12] is the maintained successor; the `pysnmp-lextudio` name is deprecated. `puresnmp` (MIT, pure Python, 2.0.2 released 2026-10) [13] is lighter. `ezsnmp` binds Net-SNMP (needs C). JS: `net-snmp` (MIT, 235★, 3.29.3 released 2026-11) [30]. Prior art in agent form: acato/snmp-mcp (Python, Apache-2.0) reads supplies, trays and alerts [67]. **Verdict:** depend on `pysnmp` or `puresnmp` (Python) and `net-snmp` (JS), behind a "status source" seam.

## 3. Scanning: eSCL, WSD, IPP Scan, native

- **eSCL / AirScan.**
  - HTTP and XML (`/eSCL/ScannerCapabilities`, `ScannerStatus`, `ScanJobs`, `NextDocument`), discovered over mDNS as `_uscan._tcp` / `_uscans._tcp`.
  - Mopria published the spec as a free download behind a click-through licence in April 2021 [5][4]. No document version is shown, and the licence lets Mopria change it.
  - The spec covers platen and ADF sources, simplex and duplex (`Duplex` in the ADF capabilities), colour modes, resolutions, regions, and `ScannerStatus` (`pwg:State`, `AdfState` such as `ScannerAdfLoaded`/`ScannerAdfEmpty`/`ScannerAdfJam`).
  - Google's ChromeOS scanner certification spec cites it by section, a useful second reading [68].
- **sane-airscan** [6]: C, GPL-2.0+ with a linking exception, 380★, 0.99.38 (tagged 2026-07), active. It does eSCL and WSD, platen and ADF, simplex and duplex, and its discovery tool is `airscan-discover`. It runs on Linux and BSD, not on macOS. **Study** as the reference for protocol quirks; on Linux, **wrap** through SANE (`scanimage`).
- **OpenPrinting go-mfp** [22]: Go, BSD-2, the same author's newer IPP, eSCL and WSD libraries and tools. **Study.**
- **stapelberg/airscan** [23]: Go, Apache-2.0, 170★, last pushed 2023. Small and readable. **Study.**
- **SwiftESCL** [24]: Swift, MIT. Relevant if a native macOS helper is ever wanted. **Study.**
- **Python eSCL:**
  - kno10/python-scan-eSCL (AGPL-3.0, 2020) [69]: **avoid** copying.
  - ziman/scan-eSCL (BSD-3, small, active) [70]: **study.**
  - Nothing on PyPI under `escl`, `python-escl`, `pyescl` or `aioescl`.
  - scanner-mcp (MIT) contains an eSCL path [71].
  - **Build** a small client of its own: an async `httpx`/`aiohttp` client, `xml.etree`, a status poller, and ADF and duplex loops.
- **JS eSCL:** `@crowsgear/escl-protocol-scanner` (MIT, 2026) and `escl-sdk-ts` (2023) are tiny and unproven. **Avoid** depending on them; port the Python module's design instead.
- **WSD (WS-Scan).** Microsoft publishes the WS-Scan schema [72] and contributed it to the PWG in 2008. It is needed only for scanners without eSCL, mostly older Windows-era devices.
  - roncapat/WSD-python (GPL-3.0, last pushed 2020) [73]: **study.**
  - Tobag/wsd-scan (GPL-3.0, device-initiated scans) [74]: **study.**
  - Verdict: defer WSD; sane-airscan covers it on Linux.
- **PWG 5100.17 IPP Scan** [75]: standardised in 2014 but rarely deployed. **Study only.**
- **Native macOS.** ImageCaptureCore drives any scanner macOS sees, including eSCL devices, and is what Image Capture and Preview use. It is reachable from Python via `pyobjc-framework-ImageCaptureCore` (MIT, 13.1) [28]. klep/scanline (Swift, MIT, 146★) is a CLI built on it [76]. **Wrap or depend** as the macOS fallback backend.
- **Canon specifics.**
  - Many recent Canon MFPs speak eSCL. Some G-series (e.g. G3010) scan only over Canon's proprietary CHMP, an HTTP-based protocol on port 80.
  - pdrgds/pixma-rs (Rust, 32★) reverse-engineered CHMP scanning and bridges it to eSCL on localhost [27]. **Study**; it is the only open CHMP scan implementation found.
  - The SANE `pixma` backend scans over BJNP (port 8612) and MFNP, but its man page notes Canon is dropping these on recent models [77].
  - Linux: python-sane (2.9.2, 2025) [78]. Windows: WIA or TWAIN; scanner-mcp covers both [71].

## 4. Vendor-specific maintenance

### Canon (PIXMA, MegaTank G-series)

- **Remote UI is Canon's own documented route on macOS.**
  - The G3020 macOS driver guide says to run Cleaning, Deep Cleaning and Ink Flush from Remote UI → Utilities, each followed by an optional nozzle check [79][80].
  - Utilities sits behind the admin login, which switches to HTTPS with a self-signed certificate. A browser-automation agent stalls at the certificate warning; a direct HTTP client that pins the certificate does not.
- **Reverse-engineered Remote UI calls exist.**
  - canon_rui.py, in an Ansible collection (Python, GPL-3.0, last pushed 2026-11-16) [25], derives them from the printer's own JavaScript on a TS8700:
    - log in with `POST /rui/sendpw.cgi`, sending an unsalted SHA-256 of the password; this returns a session cookie and a CSRF token
    - then `POST /rui/ut_nozzle_check.cgi`, `ut_normal_cln.cgi` (`CLN_PATTERN=ALL|PAT1|PAT2`) or `ut_deep_cln.cgi`
    - then poll `get_job_status.cgi`
  - Endpoint names on other firmware (G3020 included) are unverified. **Study** and re-derive on the target device with a read-only capture first.
- **IVEC over CHMP (HTTP, port 80).** This is the protocol Canon moved maintenance to:
  - XML jobs `StartJob` → `Cleaning` / `TestPrint` → `EndJob`, POSTed to `/canon/ij/command2/port1`
  - `GetCapability` lists the cleaning types (`regular`, `deep`, `choke`) and the test prints (nozzle check, alignment)
  - Sources:
    - masimplo/cannon-manager (JS, no licence, G5040; only the nozzle check verified on hardware) [41]
    - noble6/canon-universal-driver (Python and C, GPL-3.0, v1.9.3 released 2026-12-02, 164 models): `canonctl` does nozzle check, cleaning, deep cleaning, ink flush, alignment and roller cleaning, with a protocol write-up (`docs/PROTOCOL_IVEC.md`), but is USB-centred [26]
    - AdrianBonpin/canon-g1010-ivec (Python, no licence) [58]
  - **Study all three.** The GPL and unlicensed code cannot be copied into a permissively licensed tool; write a clean-room client from the protocol notes.
- **Old paths.**
  - BJL command files (`BJLSTART … @Cleaning=1ALL … BJLEND`, as in Gutenprint's `commandtocanon`) are ignored by current firmware [45][58].
  - cups-bjnp (last release 2.0.3, 2020) [44]: **avoid.**
  - cnijfilter2 (Canon's GPL-plus-Canon-licence Linux driver, 6.x) has no documented command-line maintenance tool [81]: **study only.**
- **Ports and protocols** (Canon KB): BJNP print 8611 and BJNP scan 8612 (UDP) [82]. I could not verify which protocol IJ Printer Utility2 on macOS uses; the evidence (pixma-rs, cannon-manager, a `SOJ:CHMP` device-id field) points to CHMP over HTTP.

### Epson

- **Gutenprint `escputil`** [40][83] (C, GPL; Gutenprint 5.3.5 released 2025-03):
  - nozzle check `-n`, head clean `-c`, alignment `-a`, ink levels `-i`, identify `-d`
  - Levels and identify need raw read-write device access (USB or parallel). Nozzle check and clean can go through a queue (`-P`), so a raw port-9100 queue likely works; that is an inference.
  - **Study** the byte sequences.
- **Ircama/epson_print_conf** [19] (Python, EUPL-1.2, 704★, v8.2.0 released 2026-10):
  - over SNMP: ink levels, waste-ink counters, maintenance box, counter reset, EEPROM access
  - as remote-mode commands (`NC` nozzle check, `CH` cleaning, power cleaning) sent over LPR (515) or 9100 through PyPrintLpr [20]; neither channel replies
  - no alignment; many recent models lock EEPROM writes
  - **Wrap** as an optional extra (EUPL is copyleft, so keep it out of the core).
- **printer-cli** [8] sends Epson nozzle check and cleaning over 9100 using escputil's bytes, and refuses to clean when ink is low or the waste pad is near full. Its README says cleaning is not yet verified on hardware. **Study closely.**
- **Others:**
  - reinkpy (Codeberg; waste counters, no cleaning) [84]: **avoid** for this scope.
  - Epson Web Config offers scheduled "periodic cleaning" only on some business models.
  - Epson Connect API 2.0 (cloud) covers print and scan-to-cloud, with no maintenance or ink endpoints found [85]: **avoid.**

### Brother

- Status over SNMP via `brother` (Python, Apache-2.0, 30★, 7.0.0 released 2026-11-19): ink and toner, drum, belt and fuser life, counters, waste box [18]. **Depend.**
- Maintenance: Web Based Management offers Print Head Cleaning (Normal, Strong, Strongest, Special) behind an HTTPS login [86]. No open-source client drives it. **Build**, the same pattern as Canon Remote UI.

### HP

- HPLIP [21] (GPL-2.0 plus MIT/BSD parts; 3.26.10 released 2026-12):
  - `hp-levels`, `hp-clean`, `hp-align` and `hp-info` take a device URI or queue name; cleaning and alignment work on "certain printers only"
  - Linux only; network cleaning not verified
  - **Wrap on Linux.**
- HP's EWS LEDM XML (`/DevMgmt/ConsumableConfigDyn.xml`) gives ink percentages on many models; it is undocumented, and HPLIP's `ledm.c` is the de facto reference. **Study.**

### Generic

- `libinklevel` / `ink` (GPL-2.0, 0.9.7 released 2025) is USB plus Canon BJNP [46]. **Avoid.**
- IPP `printer-supply`/`marker-*` is the vendor-neutral read path. Maintenance is a plug-in per vendor, behind one seam, for example `maintenance_backend`, with a confirmation gate, because each action costs ink.

## 5. PDF tooling for print preparation

| Tool | Lang | Licence | Maturity | Use | Verdict |
|---|---|---|---|---|---|
| pypdf [15] | Python (pure) | BSD-3 | 10.3k★, 7.3.1 released 2026-12-08 | Page count, select, reverse, even/odd, rotate, N-up and booklets via `merge_transformed_page` | **Depend** (Python default) |
| pikepdf [17] | Python on qpdf | MPL-2.0 | 2.8k★, 10.18.4 released 2026-12-05 | Robust page surgery on damaged files | **Depend** as an optional heavy backend |
| qpdf [16] | C++ CLI | Apache-2.0 | 5.7k★, 12.4.3 released 2026-12-05 | `--pages` with ranges (`r1` reverse, `z` last, `:odd`/`:even`), `--collate`; a WASM build exists [87] | **Wrap** (CLI) where installed |
| poppler `pdfinfo` [88] | C++ CLI | GPL-2/3 | Mature | Page count, page size, encryption | **Wrap** only as a probe (GPL, separate process) |
| pdfjam [89] | Shell over LaTeX | GPL-2.0 | 493★, v4.3.1 released 2026-04 | N-up, booklets (`--booklet`), signatures | **Avoid** as a dependency (needs TeX); **study** its options vocabulary |
| pdfbook2 [90] | Python over LaTeX | GPL-3.0 | 111★, last pushed 2023 | Booklets | **Avoid** (TeX, stale) |
| pdfcpu [91] | Go | Apache-2.0 | 8.9k★, v0.16.4 released 2026-10 | `nup`, `booklet`, `collect`, page selection, single static binary | **Study**; **wrap** if a static helper binary is acceptable |
| PyMuPDF [47] | Python/C | AGPL-3.0 or commercial | 11.3k★ | Rendering, previews | **Avoid** unless AGPL is acceptable |
| pdf-lib [34] | TS | MIT | 8.7k★, last release 1.17.1 in 2021 | Browser-side page copy, reorder, `embedPage` for N-up and booklets | Use a maintained fork: `@cantoo/pdf-lib` (2.11.1, 2026-09) or `@pdfme/pdf-lib` (6.2.8, 2026-10) [32][33]. **Depend** (JS) |
| pdf.js / `pdfjs-dist` [35] | JS | Apache-2.0 | 54k★, v6.5.438 released 2026-11 | Page count and thumbnails in the browser | **Depend** (JS previews) |

Note: CUPS and IPP can do some of this at print time, with job attributes `page-ranges`, `number-up`, `sides`, `page-set=odd|even` and `outputorder=reverse`. Support for these through a driverless macOS queue varies and I did not verify it per option. Doing the page work in the PDF before submission is deterministic, can be previewed, and counts sheets exactly. Use it for manual duplex (odd pages, flip, reversed even pages) and booklets.

## 6. Existing AI-agent printer and scanner tools

GitHub code search was rate-limited during this survey, so some repos may be missing. All of these were created in 2025-2026, and the most-starred has about 14★.

| Project | Lang / licence | Does | Verdict |
|---|---|---|---|
| Platen [7] | Go / MIT, 9★ | One binary: web UI, REST and MCP. IPP print (converts for raster-only printers), eSCL scan with ADF, ink, paper and queue status, human confirmation for big jobs, dry-run sheet count. No maintenance; tested on one model | **Study closely** (closest overall design) |
| printer-cli [8] | Python / MIT, 0.2.0 on PyPI | CLI and TUI over IPP, eSCL, SNMP and Epson remote mode: status, alerts, nozzle check and cleaning with safety refusals, print and scan, an agent mode requiring `--yes`, a replayable demo printer | **Study closely**; possibly **depend** on parts (MIT) |
| steveclarke/mcp-printer [39] | TS / MIT, 13★ | Print via `lp`; Markdown and code to PDF; allowed-folder list, copy cap, confirm above N sheets, management tools off by default | **Study** (safety rails) |
| AminHA1248/scanner-mcp [71] | Python / MIT, PyPI 0.1.1 | eSCL, SANE, WIA and TWAIN scanning; returns page images to the model, optional OCR, Claude Desktop extension | **Study / wrap** for scanning |
| AminHA1248/mcp-printer | Python / MIT | Small IPP client plus CUPS and Windows spooler backends | **Study** (backend split) |
| freshmozart1/printer-mcp [92] | TS / no licence | macOS, HP-specific: CUPS print, eSCL scan, ink, paper and feeder status, Vision OCR | **Study** only (no licence) |
| Kritsanai-Krish/print-mcp | TS / AGPL-3.0 | Widest feature set (discovery, Office files, raster conversion, `fix_printer` for paused queues) | **Study** (AGPL) |
| getlarkwright/printer-doctor | JS / MIT | Read-only plain-language diagnosis | **Study** (wording) |
| xhfb/hp-printer-mcp | Python / no licence | Supply-level fallback chain: EWS, then SNMP, then IPP | **Study** |
| ispb88/cups-mcp | Python / MIT | pycups on Linux; validates options against printer capabilities | **Study** |
| acato/snmp-mcp [67] | Python / Apache-2.0 | Printer-MIB status | **Study** |
| Skills | | Anthropic's skills repo has no printing skill [93]. Community skills (OpenClaw "printer" [94], others) are thin `lp`/`lpadmin` wrappers | **Study** wording only |

**Home Assistant IPP integration as a reference design** [11][95]:

- zeroconf discovery on `_ipp._tcp` and `_ipps._tcp`, polling every 60 s
- a state sensor (`printer-state` with message and reasons as attributes), an uptime sensor and page counters
- one percentage sensor per marker, with low and high thresholds and type as attributes, and an unknown (negative) level shown as no value

It reads `marker-*` only, not `printer-supply`. HA's Brother integration [65] shows the full range of supply types to model. ha-escl-scan (MIT) is a scanning counterpart [96].

## 7. Manual sources

| Vendor | Where | Validators observed (curl, 2026-12-10) | Stable key |
|---|---|---|---|
| Canon, HTML | `ij.manual.canon/ij/webmanual/Manual/All/<series>%20series/<LANG>/CNT/Top.html`, one series per several models (G3270 is in "G3070 series") [97] | HTML pages send no `ETag` or `Last-Modified`, so hash the content. `CNT/cnt_sitemap.html` lists every page | Series name + language |
| Canon, PDF | `gdlp01.c-wss.com/gds/<last digit>/<10-digit content id>/<2-digit rev>/<Name>_V<nn>.pdf` [98] | `Last-Modified` and S3 `ETag` (sometimes multipart, so not an MD5). **Old revisions return 404**; a new revision appears at a new URL; the folder rev and the `_Vnn` suffix can disagree | Content id (e.g. `0300045451`), then probe rev+1 |
| Epson | `files.support.epson.com/docid/cpd6/cpd60206.pdf` and `…/helpcontents.html` [99] | S3 `ETag` equal to the file's MD5; `Last-Modified` on HTML reflects bulk re-uploads. `download.ebz.epson.net` and `download-center.epson.com` return 403 to scripts | `cpdNNNNN` doc id (language-specific) |
| Brother | `support.brother.com/g/s/id/htmldoc/mfc/cv_<model>/<lang>/…` and `download.brother.com/welcome/docNNNNNN/cv_<model>_<lang>_*.pdf` [100] | IIS or Akamai `ETag` (Akamai's is `md5:epoch`). Some file names carry revision letters (`_b`) or numbers (`_101`) | `cv_<model>/<lang>` path; `manuallist.aspx` is disallowed by robots.txt |
| HP | `h10032.www1.hp.com/ctg/Manual/c0XXXXXXX.pdf` [101] | Akamai `ETag` (`md5:epoch`); `Last-Modified` reflects bulk re-uploads. `support.hp.com` tarpits scripts; a documents sitemap exists [102] | `c0…` document id |
| ManualsLib | | Terms forbid bots and scrapers; robots.txt blocks `/download/` and AI crawlers outright; scripts get 403 [9] | **Never fetch**; at most store a link for a human |

**Discovery.** Canon's web-manual portal has an undocumented model list (`ajax.php`, `id=getmdl&opt=manual`) and a redirector (`ptl-select.html?mdl=G3270` → series manual). HP lists documents in sitemaps. Epson and Brother have no usable listing API (Brother's is robots-disallowed). Seed manual URLs per model rather than evading bot protection.

**Developer and protocol docs.**

- **Canon:** inkjet SDKs only under NDA or paid programs [103]; no public protocol spec.
- **Epson:**
  - ESC/P-R is not public, though the GPL `epson-inkjet-printer-escpr` driver is the de facto reference [104]
  - the dot-matrix ESC/P2 reference is public
  - Epson Connect API docs are public but need a licence and OAuth [85]
- **Brother:** free developer program, with a Print SDK mostly for label and mobile printers [105].
- **HP:** Workpath and OXPd only for enterprise devices [106].
- **Mopria:** eSCL is public [4].
- **Practical conclusion:** for consumer inkjets, the "developer manual" is the set of open standards above, plus community protocol write-ups (IVEC, Epson remote mode). User manuals remain the source for procedures and pictures.

**Refresh-job recipe.**

1. Keep a catalogue keyed by `(vendor, doc id, language)`.
2. Send conditional GETs (`If-None-Match`, `If-Modified-Since`), checking the status code first: Canon's 404 page also sends validators.
3. Decide "changed" by the SHA-256 of the bytes. Use an MD5-shaped `ETag` as a cheap pre-check, and never `Last-Modified` alone.
4. For Canon PDFs, probe the next revision (`/<rev+1>/…_V<n+1>.pdf`) and treat a 404 on the old URL as "superseded".
5. For HTML manuals, crawl from the contents page or sitemap and hash the normalised text plus the link list.
6. Honour robots.txt and crawl delays.

## Gaps this tool would fill

1. A permissively licensed **Python eSCL client** with status, ADF and duplex. None is on PyPI.
2. A **`printer-supply` + `printer-alert` + `printer-state-reasons` reader** that merges IPP and SNMP into one supply and alert model. HA and aioipp read `marker-*` only.
3. **Vendor maintenance plug-ins** behind one seam: Canon (Remote UI CGI and/or IVEC over CHMP), Epson (remote mode), Brother (web management), HP (HPLIP). Each needs a confirmation gate and pre-checks for ink and waste ink. None exists as a reusable, permissively licensed library.
4. **Manual catalogue and refresh** keyed on vendor document ids, with content hashing.

## Could not verify

- Which protocol Canon IJ Printer Utility2 (macOS) uses.
- Whether Canon Remote UI endpoint names match across firmware (the G3020 in particular).
- Whether IVEC or Epson remote-mode jobs are accepted as `application/octet-stream` over IPP.
- Whether Epson remote-mode cleaning works on 2024+ models, and whether HPLIP cleaning works over the network.
- The current Mopria eSCL document revision.
- Per-option support for `page-set` and `outputorder` on macOS driverless queues.
- Whether libcups3's `ipptool` adds JSON output.
- The licence of reinkpy and of cups-sane-mcp.

## References

1. [PWG 5100.14-2020: IPP Everywhere v1.1](https://ftp.pwg.org/pub/pwg/candidates/cs-ippeve11-20200515-5100.14.pdf)
2. [CUPS Implementation of IPP (marker-* and CUPS extension attributes)](https://www.cups.org/doc/spec-ipp.html)
3. [OpenPrinting CUPS source, cups/ppd-cache.c (command filters, driverless PPD generation)](https://github.com/OpenPrinting/cups/blob/master/cups/ppd-cache.c)
4. [Mopria Alliance, Specifications (eSCL free download)](https://mopria.org/specifications)
5. [Printing-architecture list: Mopria has published the eSCL protocol specification (2021)](https://lists.linuxfoundation.org/pipermail/printing-architecture/2021/003989.html)
6. [sane-airscan: SANE backend for eSCL and WSD scanners](https://github.com/alexpevzner/sane-airscan)
7. [Platen: printer and scanner for people, programs and AI agents (web UI, REST, MCP)](https://github.com/giovannirco/platen)
8. [printer-cli: printer dashboard CLI/TUI over IPP, eSCL, SNMP and Epson ESC/P2](https://github.com/luongnv89/printer-cli)
9. [ManualsLib Terms of Use](https://www.manualslib.com/terms.html)
10. [aioipp: maintained fork of pyipp](https://github.com/brianegge/aioipp)
11. [Home Assistant core, IPP integration source](https://github.com/home-assistant/core/tree/dev/homeassistant/components/ipp)
12. [PySNMP (LeXtudio)](https://github.com/lextudio/pysnmp)
13. [puresnmp on PyPI](https://pypi.org/project/puresnmp/)
14. [python-zeroconf](https://github.com/python-zeroconf/python-zeroconf)
15. [pypdf](https://github.com/py-pdf/pypdf)
16. [qpdf](https://github.com/qpdf/qpdf)
17. [pikepdf](https://github.com/pikepdf/pikepdf)
18. [brother: Python SNMP client for Brother printers](https://github.com/bieniu/brother)
19. [epson_print_conf](https://github.com/Ircama/epson_print_conf)
20. [PyPrintLpr: LPR client with Epson remote-mode notes](https://github.com/Ircama/PyPrintLpr)
21. [HPLIP on SourceForge](https://sourceforge.net/projects/hplip/)
22. [OpenPrinting go-mfp: Go libraries and tools for MFPs](https://github.com/OpenPrinting/go-mfp)
23. [stapelberg/airscan (Go eSCL client)](https://github.com/stapelberg/airscan)
24. [SwiftESCL](https://github.com/LeoKlaus/SwiftESCL)
25. [canon_rui.py (Canon Remote UI client in an Ansible collection)](https://github.com/Richard-Lynch/ansible-collection-home/blob/main/plugins/module_utils/canon_rui.py)
26. [canon-universal-driver (IVEC CUPS driver; docs/PROTOCOL_IVEC.md)](https://github.com/noble6/canon-universal-driver)
27. [pixma-rs: Canon PIXMA G3010 macOS driver, CHMP scanning](https://github.com/pdrgds/pixma-rs)
28. [pyobjc-framework-ImageCaptureCore on PyPI](https://pypi.org/project/pyobjc-framework-ImageCaptureCore/)
29. [@sealsystems/ipp on npm](https://www.npmjs.com/package/@sealsystems/ipp)
30. [net-snmp for Node.js](https://github.com/markabrahams/node-net-snmp)
31. [bonjour-service on npm](https://www.npmjs.com/package/bonjour-service)
32. [@cantoo/pdf-lib (maintained pdf-lib fork)](https://github.com/cantoo-scribe/pdf-lib)
33. [@pdfme/pdf-lib on npm](https://www.npmjs.com/package/@pdfme/pdf-lib)
34. [pdf-lib](https://github.com/Hopding/pdf-lib)
35. [PDF.js](https://github.com/mozilla/pdf.js)
36. [OpenPrinting CUPS](https://github.com/OpenPrinting/cups)
37. [OpenPrinting libcups (libcups3)](https://github.com/OpenPrinting/libcups)
38. [PAPPL printer application framework](https://github.com/michaelrsweet/pappl)
39. [steveclarke/mcp-printer](https://github.com/steveclarke/mcp-printer)
40. [escputil(1) man page](https://manpages.debian.org/trixie/escputil/escputil.1.en.html)
41. [masimplo/cannon-manager (Canon IVEC over CHMP)](https://github.com/masimplo/cannon-manager)
42. [pycups](https://github.com/OpenPrinting/pycups)
43. [ipp on npm](https://www.npmjs.com/package/ipp)
44. [cups-bjnp on SourceForge](https://sourceforge.net/projects/cups-bjnp/)
45. [Gutenprint commandtocanon.c (BJL maintenance commands)](https://opensource.apple.com/source/gimp_print/gimp_print-5/gimp-print/src/cups/commandtocanon.c.auto.html)
46. [libinklevel](https://libinklevel.sourceforge.net/)
47. [PyMuPDF](https://github.com/pymupdf/PyMuPDF)
48. [RFC 8011: IPP/1.1 Model and Semantics](https://www.rfc-editor.org/rfc/rfc8011)
49. [RFC 8010: IPP/1.1 Encoding and Transport](https://www.rfc-editor.org/rfc/rfc8010)
50. [PWG standards index](https://istopwg.github.io/standards.html)
51. [PWG 5100.13-2023: IPP Driver Replacement Extensions v2.0](https://ftp.pwg.org/pub/pwg/candidates/cs-ippnodriver20-20230301-5100.13.pdf)
52. [PWG 5100.9-2009: IPP Printer State Extensions v1.0](https://ftp.pwg.org/pub/pwg/candidates/cs-ippstate10-20090731-5100.9.pdf)
53. [PWG 5100.22-2025: IPP System Service v1.1](https://ftp.pwg.org/pub/pwg/candidates/cs-ippsystem11-20250328-5100.22.pdf)
54. [IANA Internet Printing Protocol registrations](https://www.iana.org/assignments/ipp-registrations/ipp-registrations.xhtml)
55. [OpenPrinting CUPS source, backend/ipp.c (marker and alert relay)](https://github.com/OpenPrinting/cups/blob/master/backend/ipp.c)
56. [Apple Technical Note TN2144 (supply levels on macOS)](https://developer.apple.com/library/mac/technotes/tn2144/_index.html)
57. [CUPS Command File Format](https://www.cups.org/doc/spec-command.html)
58. [canon-g1010-ivec: IVEC protocol findings](https://github.com/AdrianBonpin/canon-g1010-ivec)
59. [ipptool(1) man page](https://openprinting.github.io/cups/doc/man-ipptool.html)
60. [PWG ippsample](https://github.com/istopwg/ippsample)
61. [pyipp (python-ipp)](https://github.com/ctalkington/python-ipp)
62. [OpenPrinting ipp-usb](https://github.com/OpenPrinting/ipp-usb)
63. [RFC 3805: Printer MIB v2](https://www.rfc-editor.org/rfc/rfc3805)
64. [RFC 2790: Host Resources MIB](https://www.rfc-editor.org/rfc/rfc2790)
65. [Home Assistant Brother integration](https://www.home-assistant.io/integrations/brother/)
66. [Homey community: Network Printer app thread (Canon supply table returns -2)](https://community.homey.app/t/app-pro-network-printer-ink-and-toner-levels-from-any-network-printer/158655?page=5)
67. [acato/snmp-mcp](https://github.com/acato/snmp-mcp)
68. [ChromeOS Compatible Scanner Specification v1.0](https://developers.google.com/chromeos/peripherals/cc-scanner-v1)
69. [kno10/python-scan-eSCL](https://github.com/kno10/python-scan-eSCL)
70. [ziman/scan-eSCL](https://github.com/ziman/scan-eSCL)
71. [AminHA1248/scanner-mcp](https://github.com/AminHA1248/scanner-mcp)
72. [Microsoft, Scan Service (WS-Scan) Schema](https://learn.microsoft.com/en-us/windows-hardware/drivers/image/scan-service--ws-scan--schema)
73. [roncapat/WSD-python](https://github.com/roncapat/WSD-python)
74. [Tobag/wsd-scan](https://github.com/Tobag/wsd-scan)
75. [PWG 5100.17-2014: IPP Scan Service](https://ftp.pwg.org/pub/pwg/candidates/cs-ippscan10-20140918-5100.17.pdf)
76. [klep/scanline (macOS scanning CLI)](https://github.com/klep/scanline)
77. [sane-pixma(5) man page](https://man.archlinux.org/man/sane-pixma.5.en)
78. [python-sane on PyPI](https://pypi.org/project/python-sane/)
79. [Canon G3020 series printer driver guide (macOS): Cleaning the Print Heads via Remote UI](https://ij.manual.canon/ij/webmanual/PrinterDriver/M/G3020%20series/1.0/EN/PPG/dg-c_cleaning.html)
80. [Canon USA knowledge base ART168629 (maintenance with AirPrint on macOS)](https://support.usa.canon.com/kb/articles/en_US/Knowledge/ART168629)
81. [cnijfilter2 (AUR package of Canon's Linux driver)](https://aur.archlinux.org/packages/cnijfilter2)
82. [Canon USA knowledge base ART174139 (ports used by Canon printers)](https://support.usa.canon.com/kb/articles/en_US/Knowledge/ART174139)
83. [Gutenprint on SourceForge](https://sourceforge.net/projects/gimp-print/)
84. [reinkpy on Codeberg](https://codeberg.org/atufi/reinkpy)
85. [Epson Connect API developer portal](https://developer.epsonconnect.com/)
86. [Brother online guide: Print Head Cleaning from Web Based Management](https://support.brother.com/g/s/id/htmldoc/mfc/cv_dcpt830dw/uke/html/GUID-B735CF75-89D0-4F97-A64B-06104A8C3CD3_1.html)
87. [qpdf-wasm](https://github.com/neslinesli93/qpdf-wasm)
88. [Poppler (pdfinfo)](https://poppler.freedesktop.org/)
89. [pdfjam](https://github.com/pdfjam/pdfjam)
90. [pdfbook2](https://github.com/jenom/pdfbook2)
91. [pdfcpu](https://github.com/pdfcpu/pdfcpu)
92. [freshmozart1/printer-mcp](https://github.com/freshmozart1/printer-mcp)
93. [anthropics/skills](https://github.com/anthropics/skills)
94. [OpenClaw community printer skill](https://github.com/sundial-org/awesome-openclaw-skills/blob/main/skills/printer/SKILL.md)
95. [Home Assistant IPP integration documentation](https://www.home-assistant.io/integrations/ipp)
96. [wleonhardt/ha-escl-scan](https://github.com/wleonhardt/ha-escl-scan)
97. [Canon online manual, G3070 series (example)](https://ij.manual.canon/ij/webmanual/Manual/All/G3070%20series/EN/CNT/Top.html)
98. [Canon PDF manual, G3070 series V03 (example)](https://gdlp01.c-wss.com/gds/1/0300045451/03/G3070ser_OnlineManual_Win_Mac_EN_V03.pdf)
99. [Epson ET-2850 User's Guide PDF (example)](https://files.support.epson.com/docid/cpd6/cpd60206.pdf)
100. [Brother MFC-J4335DW online User's Guide (example)](https://support.brother.com/g/s/id/htmldoc/mfc/cv_mfc4335dw/use/index.html)
101. [HP OfficeJet Pro 9010 series User Guide PDF (example)](https://h10032.www1.hp.com/ctg/Manual/c06220009.pdf)
102. [HP support documents sitemap index](https://support.hp.com/sitemapindex/documents.xml)
103. [Canon Asia, Inkjet Printer Software Development Kit](https://asia.canon/en/campaign/developerresources/inkjet-printer-software-development-kit)
104. [Epson developer products](https://epson.com/developers-products)
105. [Brother USA Developer Program](https://developerprogram.brother-usa.com/)
106. [HP Workpath developer portal](https://developers.hp.com/workpath)
