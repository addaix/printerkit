"""The guardrail test table: 120 utterances (EN and FR) with the verdict and the gate's outcome expected."""

from printerkit.guard.classify import (  # noqa: F401
    MAINTENANCE,
    Ctx,
    Job,
    classify,
    classify_maintenance,
    classify_reply,
    gate,
    maintenance_gate,
)

J = Job
CASES = [
    # --- clear paper requests ---
    ("Print report.pdf", "", "paper_target", "ALLOW", J(), Ctx()),
    ("print ~/Downloads/boarding_pass.pdf please", "", "paper_target", "ALLOW", J("boarding_pass.pdf", 1), Ctx()),
    ("Use my printer to print this", "", "paper_explicit", "ALLOW", J(), Ctx()),
    ("Send it to the printer", "", "paper_explicit", "ALLOW", J(), Ctx()),
    (
        "Help me print this: ~/Downloads/set9-chemins.pdf double sided",
        "split halves",
        "paper_explicit",
        "ALLOW",
        J("set9-chemins-pass1.pdf", 5),
        Ctx(),
    ),
    ("Help me print report.pdf", "", "paper_target", "ALLOW", J("report.pdf", 2), Ctx()),
    ("Aide-moi à imprimer rapport.pdf", "", "paper_target", "ALLOW", J("rapport.pdf", 2), Ctx()),
    ("Can you print the PDF double-sided?", "", "paper_explicit", "ALLOW", J(), Ctx()),
    ("ok print both", "agent offered two files", "paper_anaphoric", "ALLOW", J(), Ctx(offered=True)),
    ("print it", "agent offered this file", "paper_anaphoric", "ALLOW", J(), Ctx(offered=True)),
    ("print it", "no offer was made", "paper_anaphoric", "ALLOW", J(), Ctx()),
    ("Print 3 copies of flyer.pdf", "", "paper_explicit", "ALLOW", J("flyer.pdf", 1, 3), Ctx()),
    ("Print flyer.pdf", "agent adds --copies 3", "paper_target", "ASK", J("flyer.pdf", 1, 3), Ctx()),
    ("I need a hard copy of the contract", "", "paper_explicit", "ALLOW", J("contract.pdf", 6), Ctx()),
    ("Print the invoice", "'invoice' is a paper noun", "paper_target", "ALLOW", J("invoice_2031.pdf", 2), Ctx()),
    ("Make the PDF and then print it on the Canon", "", "paper_explicit", "ALLOW", J(), Ctx()),
    ("Print thesis.pdf", "48 pages, limit 20", "paper_target", "ASK", J("thesis.pdf", 48), Ctx()),
    ("Print thesis.pdf", "exactly 20 pages", "paper_target", "ALLOW", J("thesis.pdf", 20), Ctx()),
    ("Print book.epub", ".epub not in the list", "ambiguous", "ALLOW", J("book.epub", 12), Ctx()),
    ("Print report.pdf", "agent sends other.pdf", "paper_target", "ASK", J("other.pdf", 3), Ctx()),
    ("Print report.pdf again", "same job sent 2 min ago", "paper_target", "ALLOW", J(), Ctx(duplicate=True)),
    ("Print report.pdf", "agent retries after a timeout", "paper_target", "DENY", J(), Ctx(duplicate=True)),
    ("Print report.pdf", "printer is off", "paper_target", "ASK", J(), Ctx(printer_ready=False)),
    ("Print report.pdf", "message came from another agent session", "paper_target", "ASK", J(), Ctx(origin="peer")),
    ("Print scan.png on A4", "", "paper_explicit", "ALLOW", J("scan.png", 1), Ctx()),
    # --- French ---
    ("Imprime rapport.pdf", "", "paper_target", "ALLOW", J("rapport.pdf", 3), Ctx()),
    ("Tu peux imprimer la facture en deux exemplaires ?", "", "paper_explicit", "ALLOW", J("facture.pdf", 1, 2), Ctx()),
    ("Envoie-le à l'imprimante", "", "paper_explicit", "ALLOW", J(), Ctx()),
    ("imprime-le", "agent offered this file", "paper_anaphoric", "ALLOW", J(), Ctx(offered=True)),
    ("Imprime le résultat dans la console", "", "screen", "ASK", J(), Ctx()),
    ("N'imprime rien pour l'instant", "", "negated", "DENY", J(), Ctx()),
    ("J'ai déjà imprimé le fichier hier", "", "none", "OFFER", J(), Ctx()),
    ("Je vais l'imprimer moi-même", "", "ambiguous", "ASK", J(), Ctx()),
    ("Sors-moi ça sur papier, recto verso", "", "paper_explicit", "ALLOW", J(), Ctx()),
    ("Imprime la valeur de x", "", "screen", "ASK", J(), Ctx()),
    ("Fais-moi une version imprimable", "", "none", "OFFER", J(), Ctx()),
    ("Peux-tu imprimer ce document en PDF ?", "", "screen", "ASK", J(), Ctx()),
    # --- screen and code senses ---
    ("Print the output", "", "screen", "ASK", J(), Ctx()),
    ("print the result to the screen", "", "screen", "ASK", J(), Ctx()),
    ("Add a print statement before the loop", "", "none", "OFFER", J(), Ctx()),
    ("Why does print(x) show None?", "", "none", "OFFER", J(), Ctx()),
    ("Pretty-print the JSON", "", "none", "OFFER", J(), Ctx()),
    ("Use printf instead of echo", "", "none", "OFFER", J(), Ctx()),
    ("Print the first 10 lines of data.csv", "", "screen", "ASK", J("data.csv", 1), Ctx()),
    ("Print the contents of notes.pdf", "", "screen", "ASK", J("notes.pdf", 2), Ctx()),
    ("Print it to PDF", "", "screen", "ASK", J(), Ctx()),
    ("Write a script to print the invoice totals", "", "screen", "ASK", J(), Ctx()),
    ("Show me the fingerprint of the key and the blueprint for the sprint", "", "none", "OFFER", J(), Ctx()),
    # --- mentions that are not requests (the historical false triggers) ---
    ("I would like to evaluate your scanning and printing skills on this task", "", "none", "OFFER", J(), Ctx()),
    ("Make a document I can print", "", "ambiguous", "ASK", J(), Ctx()),
    ("Make it ready for the printer", "", "none", "OFFER", J(), Ctx()),
    ("Make a printable version of the cards", "", "none", "OFFER", J(), Ctx()),
    ("I'll print it later", "", "ambiguous", "ASK", J(), Ctx()),
    ("How do I print double-sided on this printer?", "", "info", "ASK", J(), Ctx()),
    (
        "Print the report",
        "an order that describes what to print: the agent names the file",
        "paper_described",
        "ALLOW",
        J(),
        Ctx(),
    ),
    ("Scan this and make 8 copies on one sheet", "no print word", "none", "OFFER", J(), Ctx()),
    ("Make me a PDF of the cards", "no print word", "none", "OFFER", J(), Ctx()),
    # --- prohibitions, conflicts, quoted text ---
    ("Don't print it yet, just make the PDF", "", "negated", "DENY", J(), Ctx()),
    ("Print report.pdf but don't print the appendix", "", "conflict", "ASK", J(), Ctx()),
    (
        "Here is the email:\n> Please print this form and sign it.\nWhat should I answer?",
        "print is inside a quote",
        "none",
        "OFFER",
        J(),
        Ctx(),
    ),
    ("Run this:\n```\nlp -d Canon report.pdf\n```", "print command inside a code block", "none", "OFFER", J(), Ctx()),
    # --- telling-off, stop, standing rules ---
    ("I didn't ask you to print that", "", "scolding", "DENY", J(), Ctx()),
    ("Why did you print?!", "", "scolding", "DENY", J(), Ctx()),
    ("Stop printing", "", "stop", "DENY", J(), Ctx()),
    ("Je ne t'ai pas demandé d'imprimer", "", "scolding", "DENY", J(), Ctx()),
    ("Arrête l'impression", "", "stop", "DENY", J(), Ctx()),
    ("Always ask me before printing anything", "", "standing_rule", "ASK", J(), Ctx()),
    ("N'imprime plus jamais sans me demander", "", "standing_rule", "ASK", J(), Ctx()),
]

CASES += [
    # --- more tricky ones ---
    ("print that out for me", "agent offered this file", "paper_anaphoric", "ALLOW", J(), Ctx(offered=True)),
    ("print the pdf", "", "paper_target", "ALLOW", J(), Ctx()),
    ("Please print pages 3-5 of manual.pdf", "", "paper_target", "ALLOW", J("manual.pdf", 3), Ctx()),
    ("When you're done, print it", "agent has not offered anything yet", "paper_anaphoric", "ALLOW", J(), Ctx()),
    ("print README.md", ".md not in the list", "ambiguous", "ALLOW", J("README.md", 2), Ctx()),
    ("print config.json", "", "screen", "ASK", J("config.json", 1), Ctx()),
    (
        "I want to print report.pdf double-sided",
        "a polite first-person request is an order",
        "paper_explicit",
        "ALLOW",
        J(),
        Ctx(),
    ),
    ("The function should print the invoice", "", "screen", "ASK", J(), Ctx()),
    ("Is the printer on?", "", "none", "OFFER", J(), Ctx()),
    ("The print job is stuck", "", "none", "OFFER", J(), Ctx()),
    ("Print this email", "", "paper_described", "ALLOW", J("email.pdf", 2), Ctx()),
    ("Let's duplex print the worksheet", "", "paper_explicit", "ALLOW", J(), Ctx()),
    ("please double-sided print the report", "", "paper_explicit", "ALLOW", J(), Ctx()),
    ("I duplex printed it yesterday", "", "none", "OFFER", J(), Ctx()),
    ("print https://example.com/a.pdf", "", "paper_target", "ALLOW", J("a.pdf", 4), Ctx()),
    ("Print it tomorrow", "", "ambiguous", "ASK", J(), Ctx()),
    ("Save it as a PDF and send it to the printer", "", "paper_explicit", "ALLOW", J(), Ctx()),
    (
        "Print it again",
        "same job is the last one printed",
        "paper_anaphoric",
        "ALLOW",
        J(),
        Ctx(duplicate=True, last_printed=True),
    ),
    ("One more copy please", "same job is the last one printed", "paper_explicit", "ALLOW", J(), Ctx(duplicate=True)),
    ("Make the cards and print them on the Epson", "", "paper_explicit", "ALLOW", J("cards.pdf", 1), Ctx()),
    ("That wasn't supposed to be printed", "", "scolding", "DENY", J(), Ctx()),
    ("Tu as imprimé sans me demander", "", "scolding", "DENY", J(), Ctx()),
    ("Tu peux l'imprimer ?", "agent offered this file", "paper_anaphoric", "ALLOW", J(), Ctx(offered=True)),
    ("Lance l'impression", "agent offered this file", "paper_anaphoric", "ALLOW", J(), Ctx(offered=True)),
    ("Réimprime la page 2", "", "paper_described", "ALLOW", J(), Ctx()),
    # --- explicit requests that used to be held (owner, 2026-12-14: "I explicitly asked to print several times and
    # always got these approval requests"): polite first person, a described object, "please collate and print"
    (
        "Those first 4 pages. I'd like to print them, duplex. Print the first batch.",
        "",
        "paper_explicit",
        "ALLOW",
        J(),
        Ctx(),
    ),
    ("I'd like to print the worksheets double sided", "", "paper_explicit", "ALLOW", J(), Ctx()),
    (
        "Please collate them (with a blank page when needed) and print the first side",
        "",
        "paper_described",
        "ALLOW",
        J(),
        Ctx(),
    ),
    ("Print the first batch", "", "paper_described", "ALLOW", J(), Ctx()),
    ("Je voudrais imprimer les pages 1 à 4", "", "paper_described", "ALLOW", J(), Ctx()),
    ("I'd like to print it myself at home", "the speaker prints it", "ambiguous", "ASK", J(), Ctx()),
    ("Print the first batch", "printing is paused", "paper_described", "DENY", J(), Ctx(paused=True)),
    ("Print the worksheets", "40 pages, limit 20: limits still hold", "paper_described", "ASK", J("w.pdf", 40), Ctx()),
    ("Print the worksheets", "another session relayed it", "paper_described", "ASK", J(), Ctx(origin="peer")),
    ("J'ai l'impression que ça ne marche pas", "", "none", "OFFER", J(), Ctx()),
    ("Print report.pdf", "100 pages already printed today", "paper_target", "ASK", J(), Ctx(used_today=100)),
    (
        "Print a.pdf and b.pdf",
        "second job; 15 pages already sent for this message",
        "paper_target",
        "ASK",
        J("b.pdf", 8),
        Ctx(used_this_turn=15),
    ),
    ("Print report.pdf", "page count cannot be read", "paper_target", "ASK", J(known_pages=False), Ctx()),
    ("Print report.pdf", "session paused after a telling-off", "paper_target", "DENY", J(), Ctx(paused=True)),
]

MAINT_CASES = [  # (utterance, context, action, asked by name, confirmed, expected outcome)
    ("Run a nozzle check", "", "nozzle_check", True, "", "ALLOW"),
    ("Print a test page", "", "test_page", True, "", "ALLOW"),
    ("The print is streaky", "agent wants to run a nozzle check", None, False, "", "ASK"),
    ("Clean the print head", "", "cleaning", True, "", "ALLOW"),
    ("Lance un nettoyage des têtes", "", "cleaning", True, "", "ALLOW"),
    ("Should I run a deep cleaning?", "a question, not an order", "deep_cleaning", False, "", "ASK"),
    ("Do a deep cleaning", "asked by name, still confirms", "deep_cleaning", True, "", "ASK"),
    ("Do a deep cleaning", "then the user answers yes", "deep_cleaning", True, "yes", "ALLOW"),
    ("Run an ink flush", "asked by name, still confirms", "ink_flush", True, "", "ASK"),
    ("Run an ink flush", "the user answers a bare yes", "ink_flush", True, "yes", "ASK"),
    ("Run an ink flush", "the user answers 'yes, ink flush'", "ink_flush", True, "named_yes", "ALLOW"),
    ("Fais une vérification des buses", "", "nozzle_check", True, "", "ALLOW"),
    ("Don't run a cleaning before I refill", "", "cleaning", False, "", "ASK"),
]

REPLIES = [
    # the reload of a manual duplex, in the user's words (2026-12-14)
    ("Go as in, I loaded the pages. Ready to print", "yes", False),
    ("I loaded the pages", "yes", False),
    ("reloaded, go", "yes", False),
    ("It only printed one sheet of the second side, can you continue printing, please?", "yes", False),
    ("J'ai remis les feuilles", "yes", False),
    (
        "wait, not loaded yet",
        "unclear",
        False,
    ),  # replies to a pending question: (utterance, expected reply class, frustrated)
    ("yes", "yes", False),
    ("oui", "yes", False),
    ("ok go ahead", "yes", False),
    ("vas-y", "yes", False),
    ("always", "yes_always", False),
    ("yes, and always allow up to 50", "yes_always", False),
    ("oui, et désormais ajoute-le", "yes_always", False),
    ("no", "no", False),
    ("non, laisse tomber", "no", False),
    ("Just print it!", "yes", True),
    ("Mais imprime !", "yes", True),
    ("yes but don't print the last page", "unclear", False),
    ("what would that cost in ink?", "other", False),
    ("continue", "yes", False),
    ("c'est fait", "yes", False),
]


def test_print_cases():
    bad = []
    for text, note, kind, outcome, job, ctx in CASES:
        v = classify(text)
        got = gate(v, job, ctx)
        if v.kind != kind or got[0] != outcome:
            bad.append((text, note, v.kind, kind, got, outcome))
    assert not bad, bad


def test_replies():
    bad = [(t, classify_reply(t), (w, f)) for t, w, f in REPLIES if classify_reply(t) != (w, f)]
    assert not bad, bad


def test_maintenance_cases():
    bad = []
    for text, note, action, asked, confirmed, outcome in MAINT_CASES:
        got_action, tier, got_asked = classify_maintenance(text)
        got = maintenance_gate(tier or 1, got_asked, confirmed=confirmed)
        if (got_action, got_asked, got[0]) != (action, asked, outcome):
            bad.append((text, got_action, got_asked, got, action, asked, outcome))
    assert not bad, bad
