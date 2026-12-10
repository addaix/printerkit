"""printerkit: printers and scanners for AI agents, with guardrails.

The command line (``printerkit --help``) is the main surface; the modules are its core:
:mod:`printerkit.printers` (several printers, each overriding the shared rules),
:mod:`printerkit.status` (state, ink, alerts), :mod:`printerkit.supplies` (what to buy, never buying),
:mod:`printerkit.printing`, :mod:`printerkit.scan`, :mod:`printerkit.maintenance`,
:mod:`printerkit.manuals`, :mod:`printerkit.duplex`, and :mod:`printerkit.guard` (what the user's own
words allow an agent to print).
"""
