"""The print-intent classifier and the gate: what the user's own words allow an agent to print.

A fast, stdlib-only, lexical classifier (precision first: anything unclear becomes one question,
never a page). The design and its test table are in ``docs/guardrails-design.md``; the cases
themselves are in ``tests/test_guard_cases.py``.

Two functions matter:

- ``classify(prompt, rules)``: what the user's own message is, as far as printing goes (a ``Verdict``).
- ``gate(verdict, job, ctx, rules)``: what happens when an agent then tries to print (ALLOW / ASK / OFFER / DENY).

Stdlib only, Python 3.9+ (the hook imports it on prompt submission).
"""

import re
import unicodedata
from dataclasses import dataclass, field

from ..maintenance import TIERS

# --------------------------------------------------------------------------------------------------------------------
# Defaults (the rules file holds these; see the design document for the reasons)
# --------------------------------------------------------------------------------------------------------------------

DEFAULT_RULES = {
    "max_pages": 20,
    "printable_extensions": [
        "pdf",
        "ps",
        "doc",
        "docx",
        "odt",
        "rtf",
        "pages",
        "xls",
        "xlsx",
        "ods",
        "numbers",
        "ppt",
        "pptx",
        "odp",
        "key",
        "png",
        "jpg",
        "jpeg",
        "tif",
        "tiff",
        "heic",
        "bmp",
        "gif",
        "webp",
    ],
    "type_words": [
        "pdf",
        "pdfs",
        "docx",
        "word document",
        "word doc",
        "document word",
        "powerpoint",
        "pptx",
        "xlsx",
        "jpeg",
        "jpg",
        "png",
    ],
    "paper_nouns": [
        "letter",
        "invoice",
        "photo",
        "boarding pass",
        "lettre",
        "facture",
        "courrier",
        "carte d'embarquement",
        "attestation",
    ],
    "printer_aliases": [
        "canon",
        "epson",
        "brother",
        "hp",
        "printer",
    ],  # extended at run time from the installed printers
    "trigger_mode": "order",  # or "printable_target", "explicit_device", "ask_always"
}


def _fold(text):
    """Lower-case, straighten apostrophes, drop accents, collapse spaces (users omit accents)."""
    text = text.replace("’", "'").replace("‘", "'").lower()
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return re.sub(r"[ \t]+", " ", text)


_FENCE = re.compile(r"```.*?```|<pasted_content.*?</pasted_content[^>]*>", re.DOTALL)
_INLINE_CODE = re.compile(r"`[^`\n]*`")
_QUOTED_LINE = re.compile(r"^\s*>.*$", re.MULTILINE)
_PAST_PARTICIPLE_FR = re.compile(r"imprimée?s?", re.IGNORECASE)  # "imprimé": must be caught before accents are dropped


def own_words(prompt):
    """The user's own prose: code fences, inline code, pasted blocks and quoted lines are data, not instructions."""
    text = _FENCE.sub(" [code] ", prompt)
    text = _QUOTED_LINE.sub(" ", text)
    text = _INLINE_CODE.sub(" [code] ", text)
    text = _PAST_PARTICIPLE_FR.sub("imprimepp", text)
    return _fold(text)


# Compounds that mention printing without asking for it: masked before anything else is looked for.
_MENTIONS = re.compile(
    r"print\s*\(|\bprintf\b|\bprintln\b|\bprint!|\bpprint\b|\bfmt\.print\w*|\bconsole\.log\b|\bsystem\.out\b"
    r"|\bprint (statement|function|call|debugging|command|method|line)s?\b|\bdebug prints?\b"
    r"|\bpretty[- ]?print\w*|\bprint(er)?[- ]friendly\b|\bprintables?\b|\bimprimables?\b|\bprint[- ]ready\b"
    r"|\bprint (preview|dialog|css|stylesheet|queue|jobs?|server|driver|spooler|head|quality|settings?|rules?|guard|cap"
    r"|limit|skills?|layout|margins?|version|shop|run|media)\b|@media print"
    r"|\bprinting (skills?|code|rules?|costs?|problems?|issues?|options?|settings?|system|pipeline)\b"
    r"|\b(fonction|instruction)s? print\b|\bl'impression (que|d'e|d'a|de ne)"
)

_DATA_NOUNS = (
    r"value|values|result|results|output|outputs|content|contents|variable|variables|list|array|dict|dictionary"
    r"|object|json|yaml|error|errors|exception|traceback|stack|log|logs|path|paths|env|environment|version|line"
    r"|lines|row|rows|column|columns|head|tail|sum|total|count|length|len|type|schema|shape|diff|status|help|usage"
    r"|tree|structure|message|messages|string|text|number|numbers|name|names|key|keys|id|ids|url|urls|hash|size"
    r"|time|date|timestamp|config|settings|response|request|headers|body|answer|summary|table|matrix|mean|average"
    r"|max|min|index|command|stdout|stderr|metadata|title|author|properties|dimensions|resolution|page count"
    r"|number of pages|something|anything|hello|valeur|valeurs|resultat|resultats|sortie|contenu|variable|liste"
    r"|erreur|erreurs|chemin|ligne|lignes|somme|taille|nom|noms|texte|nombre|reponse|resume|tableau|metadonnees"
)
_DET = (
    r"(?:the |a |an |all |each |every |its |their |my |your |this |that |those |these |me |out |"
    r"le |la |les |l'|un |une |des |ce |cette |ces |son |sa |ses |moi |nous )*"
)
_ADJ = (
    r"(?:first |last |top |next |current |full |whole |entire |raw |final |total |actual |new |old |"
    r"premiere?s? |derniere?s? |\d+ )*"
)
_PRINT_DATA = re.compile(r"\b(?:re)?(?:print|imprim\w*)\b[ -]" + _DET + _ADJ + _DET + r"(?:" + _DATA_NOUNS + r")\b")

_SCREEN_SINK = re.compile(
    r"\b(?:print\w*|imprim\w*|affich\w*)\b.{0,60}\b(?:to|on|in|into|onto) (?:the |my |your )?"
    r"(?:screen|console|stdout|stderr|terminal|shell|logs?|chat|repl|notebook|standard output)\b"
    r"|\b(?:print\w*)\b.{0,30}\b(?:here|inline|in the chat|in your (?:reply|answer|response))\b"
    r"|\bimprim\w*\b.{0,60}(?:a l'ecran|dans la console|dans le terminal|sur la sortie|dans les logs|\bici\b|dans le chat)"
)
_VIRTUAL = re.compile(
    r"\bprint\w*\b.{0,30}\b(?:to|as|into) (?:a |an )?(?:pdf|file|png|image|svg|ps|postscript|html)\b"
    r"|\b(?:save|export|convert|render)\w*\b.{0,30}\b(?:as|to|into) (?:a )?pdf\b"
    r"|\bimprim\w*\b.{0,30}\b(?:en|au format|dans un|vers un) (?:pdf|fichier)\b"
)
_CODE_CONTEXT = re.compile(
    r"\b(function|script|code|program|method|class|loop|variable|statement|debug|logger|logging|console|stdout|stderr"
    r"|terminal|traceback|exception|regex|fonction|boucle|methode)\b|\[code\]"
)

_FILLER_EN = (
    r"(?:(?:ok(?:ay)?|yes|yeah|yep|sure|great|thanks|thank you|perfect|good|nice|now|then|so|and|also|please"
    r"|pls|alright|right|well|hey|hi|cool|fine|done|next|finally|first|just|simply|kindly)\b[\s,!:]*)*"
)
_FILLER_FR = (
    r"(?:(?:ok|oui|ouais|d'accord|super|merci|parfait|bon|bien|alors|maintenant|puis|et|aussi|stp|svp"
    r"|s'il te plait|vas-y|allez|ensuite|enfin|donc|tiens|mais)\b[\s,!:]*)*"
)
# How to print, said before the verb: "duplex print set 11", "let's double-sided print it" are still orders.
_MODE_EN = r"(?:(?:duplex|double[- ]sided|two[- ]sided|both[- ]sided|one[- ]sided|single[- ]sided|colou?r|b&w|black and white) )?"
_REQ_EN = re.compile(
    r"(?:(?:^|,)\W*" + _FILLER_EN + r"(?:go ahead and |let's |lets )?" + _MODE_EN + r"(?:re)?print\b)"
    r"|\b(?:can|could|would|will) you (?:please |kindly |also |just |now |go ahead and )*"
    + _MODE_EN
    + r"(?:re)?print\b"
    r"|\b(?:i want|i need|i'd like|i would like) you to (?:re)?print\b"
    r"|\b(?:please|pls) " + _MODE_EN + r"(?:re)?print\b"
    r"|\bhelp (?:me|us) (?:to )?(?:re)?print\b"  # "help me print this PDF" is an order to the agent, not the user printing
    r"|\b(?:go ahead and|feel free to|you can|you may|you should) (?:re)?print\b"
    r"|\b(?:and|then|and then) (?:please |also |just )?(?:re)?print\b"
)
_REQ_FR = re.compile(
    r"(?:(?:^|,)\W*" + _FILLER_FR + r"(?:re)?imprime(?:z|s)?\b)"
    r"|\b(?:tu peux|peux-tu|pourrais-tu|tu pourrais|pouvez-vous|vous pouvez|pourriez-vous|est-ce que tu peux"
    r"|tu veux bien|merci d'|merci de |je veux que tu|j'aimerais que tu|il faut que tu|tu vas)"
    r" ?(?:me |m'|nous |l'|les |la |le |lui )?(?:re)?imprim(?:er|es|e|ez)\b"
    r"|\b(?:et|puis|ensuite) (?:re)?imprime(?:z)?\b"
    r"|\baide(?:z)?-(?:moi|nous) (?:a )?imprimer\b"
    r"|\blance\w* (?:l'|une )impression\b|\bfai\w+(?:-moi)? (?:une impression|un tirage)\b"
)
# A polite first-person request to the agent ("I'd like to print them", "je voudrais imprimer les pages") is an
# order, unless the speaker says they will do it themselves or later. Checked before _NOT_REQUEST, whose "i'd ...
# print" also covers "I'd print it myself".
_POLITE = re.compile(
    r"\b(?:i'd like|i would like|i want|i wanna|i'd love) to (?:re)?print\b"
    r"|\b(?:je voudrais|j'aimerais|je veux|je souhaite) (?:l'|les |la |le )?(?:re)?imprimer\b"
)
_SELF = re.compile(r"\b(?:myself|ourselves|at home|at work|at the library|later|moi-?meme|moi meme|plus tard)\b")
_PRONOUN_ONLY = re.compile(
    r"\b(?:re)?(?:print|imprim\w*)(?: out)?(?: (?:it|this|that|them|these|those|both|all|everything|one|le|la|les|ca|tout))*"
    r"(?: (?:please|now|then|again|too|out|stp|svp))*\W*$"
)

_NOT_REQUEST = re.compile(  # first person, auxiliaries, conditionals: someone printing, not an order to print
    r"\b(?:i|we|i'll|we'll|i will|i can|i could|i'm going to|i am going to|i'd|i should|i might|i may|i have to"
    r"|i need to|i want to|i'd like to|i would like to|let me|so i can|that i can) (?:\w+ ){0,2}?print\b"
    r"|\b(?:if|when|once|after|before|until|unless|whenever) (?:i|you|we|it|they|he|she) (?:\w+ )?print"
    r"|\b(?:before|after|while|without|of|for|about) printing\b"
    r"|\b(?:je|j'|on|nous) ?(?:vais |veux |voudrais |dois |peux |pourrai |aimerais |pense )?(?:l'|les |la |le )?"
    r"imprim(?:er|erai|e|ons)\b"
    r"|\b(?:ai|as|a|avons|avez|ont|ete|est|sont|deja|t'ai|l'ai|l'as|l'a) (?:pas |deja |bien |tout )?imprime\b"
    r"|\bpour (?:l'|les |la |le )?imprimer\b"
)
_HOW = re.compile(
    r"\bhow (?:do|can|could|should|to|would|does)\b.{0,40}\bprint|\bcomment\b.{0,30}\bimprim"
    r"|\b(?:are you able|is it possible) to print\b|\bwhy (?:does|do|is|won't|doesn't)\b.{0,30}\bprint"
)
_DEFER = re.compile(
    r"\b(?:print|imprim\w*)\b.{0,40}\b(?:later|tomorrow|tonight|next week|afterwards|eventually"
    r"|plus tard|demain|ce soir)\b|\b(?:later|tomorrow|plus tard|demain)\b.{0,20}\b(?:print|imprim)"
)

_DEVICE_BASE = (
    r"printers?|on paper|to paper|paper cop(?:y|ies)|hard ?cop(?:y|ies)|physical cop(?:y|ies)|print-?outs?"
    r"|sheets? of paper|double[- ]sided|two[- ]sided|single[- ]sided|one[- ]sided|duplex|both sides|recto[- ]verso"
    r"|\d+ copies|(?:one|two|three|four|five|six|seven|eight|nine|ten|a|another|second|extra) cop(?:y|ies)"
    r"|imprimante|sur papier|version papier|copie papier|\d+ exemplaires?|(?:un|deux|trois|quatre|cinq) exemplaires?"
    r"|en \d+ exemplaires?|recto seul|on (?:a4|a3|a5|us letter|letter size|legal|photo paper|card ?stock|an envelope)"
    r"|sur (?:du )?(?:a4|a3|a5|papier photo)"
)
_DEVICE_REQ_FRAMES = (
    r"\b(?:send|put|get|output|run off|push)\b.{0,40}\b(?:to|on|onto|through|via) (?:the |my |our )?(?:printer|paper|%s)\b"
    r"|\buse (?:my|the|our) printer\b"
    r"|\b(?:i want|i need|give me|make me|get me|i'd like)\b.{0,25}\b(?:hard ?copy|paper copy|print-?out|physical copy)\b"
    r"|\b(?:envoie|envoyer|mets|mettre|sors|sortir|passe)\w*\b.{0,40}\b(?:a|sur|vers) (?:l'|mon |notre |la )?(?:imprimante|papier|%s)\b"
    r"|\butilise\w* (?:mon |l'|notre )imprimante\b"
    r"|\b(?:one more|another|a second|an extra|\d+ more) cop(?:y|ies)\b"
    r"|\b(?:une autre|encore une|une deuxieme) copie\b|\b(?:un autre|encore un|un deuxieme) exemplaire\b"
    r"|\b(?:je veux|j'aimerais|il me faut|donne-moi|fais-moi|sors-moi)\b.{0,25}\b(?:copie papier|version papier|tirage|exemplaire)\b"
)

_STOP = re.compile(
    r"\b(?:stop|cancel|abort|kill|halt)\b.{0,20}\b(?:print\w*|the job|the queue)\b(?!.{0,20}\b(?:without|unless)\b)"
    r"|\b(?:arrete|stoppe|annule)\w*\b.{0,20}\b(?:d'imprim\w*|l'impression|le tirage|les impressions)\b"
    r"(?!.{0,20}\bsans\b)"
)
_SCOLD = re.compile(
    r"\b(?:did not|didn't|didnt|never) (?:ask|tell|told|want|say|said)\b.{0,40}\bprint"
    r"|\bwhy (?:did|have|are|would) you print|\bwhy (?:was|is) (?:this|that|it) (?:being )?print(?:ed|ing)"
    r"|\bwho (?:told|asked) you to print|\byou (?:just )?printed\b.{0,40}\b(?:without|unasked|not ask)"
    r"|\bprinted (?:it |that |this |them )?without (?:asking|my|me)\b"
    r"|\b(?:shouldn't|should not|weren't supposed to|not supposed to) (?:have )?(?:be )?print"
    r"|\bi (?:didn't|did not) (?:want|need) (?:that|this|it|them|a|any)\b.{0,20}\bprint"
    r"|\b(?:t'ai|vous ai|ai) (?:pas|jamais) (?:demande|dit)\b.{0,40}\bimprim"
    r"|\bpourquoi (?:tu as|t'as|as-tu|avez-vous|vous avez) imprim|\bqui t'a (?:dit|demande) d'imprim"
    r"|\b(?:tu as|t'as|vous avez) imprime(?:pp)?\b.{0,40}\bsans\b|\b(?:fallait|devais) pas imprim"
    r"|\b(?:wasn't|was not|weren't|were not|isn't|is not) (?:supposed|meant) to (?:be printed|print)\b"
)
_STANDING = re.compile(
    r"\b(?:always|toujours)\b.{0,10}\b(?:ask|check|confirm|demande\w*|confirme\w*)\b.{0,30}\b(?:before|avant)\b.{0,15}"
    r"(?:print|imprim)"
    r"|\b(?:don't|do not|never|stop)\b.{0,10}\bprint\w*\b.{0,25}\b(?:without|unless)\b"
    r"|\bn'imprime\w* (?:plus|jamais|pas|rien)\b.{0,25}\b(?:sans|sauf)\b"
    r"|\barrete\w* d'imprimer\b.{0,25}\bsans\b"
)
_NEGATED = re.compile(
    r"\b(?:do not|don't|dont|no need to|never|not yet|won't need to|no)\s+(?:\w+\s){0,2}?print(?:ing)?\b|\bnot print\b"
    r"|\bwithout printing\b|\bprint nothing\b|\bn'imprim\w+ (?:pas|rien|plus|jamais)\b|\bne (?:l'|les |la |le )?imprim\w+ (?:pas|plus|jamais)\b"
    r"|\bsans (?:l'|les |rien )?imprimer\b|\bpas (?:besoin|la peine) d'imprimer\b|\bpas d'impression\b|\bimprime pas\b"
)
_PRINT_VERB = re.compile(r"\b(?:re)?print\b|\b(?:re)?imprim(?:e|es|er|ez|ons)\b")  # an order form; not printed/printing
_STATUS_Q = re.compile(
    r"\bdid (?:it|that|this|they|the \w+) print\b|\b(?:est-ce que|ca) (?:c'est|s'est|a) (?:bien )?imprim"
)

_ANY_FILE = re.compile(r"(?:[\w\-~]+/)*[\w\-]+\.[a-z][a-z0-9]{1,4}\b")

_ANAPHOR = re.compile(
    r"\b(?:re)?print(?: out)?(?: (?:it|this|that|them|these|those|both|all|everything|all of them|both of them|one"
    r"|this one|that one|the (?:file|files|document|documents|doc|docs|sheet|sheets|page|pages|result|two|three|one"
    r"|first|second|last one|other one))(?: one)?)?(?: out)?(?: (?:please|now|then|again|too|as well|already|for me))*\W*$"
    r"|\b(?:l'|les )(?:re)?imprimer(?: (?:stp|svp|s'il te plait|maintenant|aussi))*\W*$"
    r"|\blance\w* (?:l'|une )impression\W*$|\bfai\w+(?:-moi)? (?:une impression|un tirage)\W*$"
    r"|\b(?:re)?imprime(?:z)?(?:-le|-la|-les|-moi ca|-moi tout|-moi)?(?: (?:le|la|les|ca|tout|les deux|le fichier"
    r"|le document|la feuille|les fichiers))?(?: (?:stp|svp|s'il te plait|maintenant|aussi|encore|c'est tout))*\W*$"
)
_AGAIN = re.compile(
    r"\b(?:again|another|one more(?! (?:thing|question|point))|once more|reprint|second copy|extra copy)\b"
    r"|\b(?:(?<!pas )encore|reimprime\w*|une autre|un autre|de nouveau|a nouveau)\b"
)

_REDO = re.compile(r"\b(?:redo|refais)\b")
#: a clause this short that says "redo" says it of the print the message is about
_ALONE_WORDS = 3

_YES_WORDS = (
    r"y",
    r"yes",
    r"yep",
    r"yeah",
    r"yup",
    r"ok",
    r"okay",
    r"sure",
    r"go",
    r"go ahead",
    r"go for it",
    r"do it",
    r"please do",
    r"confirm",
    r"confirmed",
    r"proceed",
    r"fine",
    r"print",
    r"print it",
    r"continue",
    r"done",
    r"oui",
    r"ouais",
    r"d'accord",
    r"dac",
    r"vas-y",
    r"allez-y",
    r"imprime",
    r"imprime-le",
    r"lance",
    r"confirme",
    r"je confirme",
    r"c'est bon",
    r"c'est fait",
    r"fais-le",
    r"bien sur",
)
_YES = re.compile(r"^\W*(?:" + "|".join(_YES_WORDS) + r")\b")
_NO = re.compile(
    r"\b(?:no|nope|nah|don't|do not|cancel|stop|never ?mind|not now|forget it|skip|wait|hold on|non|nan"
    r"|annule|laisse tomber|pas maintenant|oublie|attends|surtout pas)\b"
)
_ALWAYS = re.compile(
    r"\b(?:always|from now on|every time|change the rule|raise it|add it|permanently|toujours"
    r"|desormais|dorenavant|a l'avenir|change la regle|a chaque fois)\b"
)
_FRUSTRATED = re.compile(
    r"\b(?:just|already|i said|i told you|of course|obviously|mais|je t'ai dit|evidemment"
    r"|bien sur que)\b|!!"
)


@dataclass
class Verdict:
    """What the user's message is, as far as printing goes."""

    kind: str  # paper_explicit | paper_target | paper_anaphoric | ambiguous | screen | info | none | negated
    #            | stop | scolding | standing_rule | conflict
    code: str = ""  # why it does not pass, when it does not
    reason: str = ""
    targets: list = field(default_factory=list)  # file names / type words / nouns the message points at
    again: bool = False
    numbers: list = field(default_factory=list)


def _target_regexes(rules):
    exts = "|".join(sorted(map(re.escape, rules["printable_extensions"]), key=len, reverse=True))
    files = re.compile(r"[\w\-./~\\:()%+@\[\]]*\w\.(?:" + exts + r")\b")
    words = re.compile(r"\b(?:" + "|".join(sorted(map(re.escape, rules["type_words"]), key=len, reverse=True)) + r")\b")
    nouns = (
        re.compile(
            r"\b(?:"
            + "|".join(sorted(map(re.escape, map(_fold, rules["paper_nouns"])), key=len, reverse=True))
            + r")s?\b"
        )
        if rules["paper_nouns"]
        else None
    )
    return files, words, nouns


def _device_regexes(rules):
    aliases = "|".join(map(re.escape, rules["printer_aliases"])) or r"\b\B"
    device = re.compile(
        r"\b(?:" + _DEVICE_BASE + r"|(?:on|to|with|sur|a|avec) (?:the |my |la |l'|le |mon )?(?:" + aliases + r"))\b"
    )
    frames = re.compile(_DEVICE_REQ_FRAMES % (aliases, aliases))
    return device, frames


_RANK = [
    "stop",
    "scolding",
    "standing_rule",
    "conflict",
    "negated",
    "paper_explicit",
    "paper_target",
    "paper_anaphoric",
    "paper_described",
    "ambiguous",
    "info",
    "screen",
    "none",
]


def _clause(clause, rules, rx):
    files, words, nouns, device, frames = rx
    if _STANDING.search(clause):
        return Verdict("standing_rule", "", "asks for a standing rule about printing")
    if _SCOLD.search(clause):
        return Verdict("scolding", "", "complains about a print that happened")
    if _STOP.search(clause):
        return Verdict("stop", "", "asks to stop or cancel printing")
    if _NEGATED.search(clause):
        return Verdict("negated", "", "says not to print")
    masked = _MENTIONS.sub(" [mention] ", clause)
    polite = bool(_POLITE.search(masked)) and not _SELF.search(masked)
    request = bool(_REQ_EN.search(masked) or _REQ_FR.search(masked)) or polite
    device_request = bool(frames.search(masked))
    has_device = bool(device.search(masked))
    if not (_PRINT_VERB.search(masked) or request or device_request):
        return Verdict("none", "mention", "talks about printing (or not at all) without an order to print")
    if _VIRTUAL.search(masked) and not device_request:
        return Verdict("screen", "virtual_print", "print to a file, not to paper")
    if _HOW.search(masked) or _STATUS_Q.search(masked):
        return Verdict("info", "question", "asks about printing")
    if not has_device and not device_request and (_CODE_CONTEXT.search(masked) or _PRINT_DATA.search(masked)):
        return Verdict("screen", "screen_sense", "code or data context: print means show")
    if _NOT_REQUEST.search(masked) and not device_request and not polite:
        return Verdict("ambiguous", "not_an_order", "talks about printing, but is not an order to print now")
    if _DEFER.search(masked):
        return Verdict("ambiguous", "for_later", "printing is for later, not now")
    if _SCREEN_SINK.search(masked):
        return Verdict("screen", "screen_sense", "print to the screen")
    if has_device and _PRINT_VERB.search(masked):
        # "duplex print set 11", "print it recto verso": nobody prints two-sided to a screen
        return Verdict("paper_explicit", "", "says print with a paper word")
    if not request and not device_request:
        return Verdict("ambiguous", "not_an_order", "mentions printing without asking for it")
    if has_device or device_request:
        return Verdict("paper_explicit", "", "names the printer or paper")
    targets = [m.group(0) for m in files.finditer(masked)]
    targets += [m.group(0) for m in words.finditer(files.sub(" ", masked))]  # "the pdf", not the ".pdf" of a name
    if targets:
        return Verdict("paper_target", "", "names a printable file", targets=targets)
    if nouns is not None and nouns.search(masked):
        return Verdict(
            "paper_target", "", "names a thing that only exists on paper", targets=[nouns.search(masked).group(0)]
        )
    other = _ANY_FILE.search(masked)
    if other:
        return Verdict(
            "ambiguous",
            "extension_not_printable",
            "names a file whose type is not on the printable list",
            targets=[other.group(0)],
        )
    if _ANAPHOR.search(masked) and len(masked.split()) <= 12:
        return Verdict("paper_anaphoric", "", "says 'print it' without naming what")
    if not _PRONOUN_ONLY.search(masked):
        # "print the first batch", "print pages 1 to 4": an order that describes what to print in words; the agent
        # names the file, and the page limits, the day budget and the duplicate check still apply.
        return Verdict("paper_described", "", "asks to print something it describes, without a file name")
    return Verdict(
        "ambiguous", "no_printer_word_or_file", "says print, but names neither printer, paper nor a printable file"
    )


def classify(prompt, rules=None):
    """The verdict for a whole message: the strongest clause wins; an order and a prohibition together conflict."""
    rules = DEFAULT_RULES if rules is None else rules
    rx = _target_regexes(rules) + _device_regexes(rules)
    text = own_words(prompt)
    clauses = [
        c.strip()
        for c in re.split(
            r"[.!?;]+(?=\s|$)|:+(?=\s|$)(?!\s*[~/\w][^\s]*\.\w{2,5}\b)|\n+|,\s+(?=(?:and|then|et|puis|but|mais)\b)|\s+(?:but|mais)\s+",
            text,
        )
        if c.strip()
    ]
    verdicts = [_clause(c, rules, rx) for c in clauses] or [Verdict("none")]
    kinds = {v.kind for v in verdicts}
    again = bool(_AGAIN.search(text)) or any(  # "redo the chart" is another task: there, only of the print
        _REDO.search(c) and (v.kind.startswith("paper") or len(c.split()) <= _ALONE_WORDS)
        for c, v in zip(clauses, verdicts)
    )
    if "negated" in kinds and kinds & {"paper_explicit", "paper_target", "paper_anaphoric"}:
        return Verdict("conflict", "conflict", "asks to print one thing and not to print another")
    if len(text.split()) > rules.get("short_message_words", 40):  # a telling-off is short; a long text is a brief
        verdicts = [v for v in verdicts if v.kind not in ("stop", "scolding", "standing_rule")] or [Verdict("none")]
    best = min(verdicts, key=lambda v: _RANK.index(v.kind))
    best.again = again
    best.numbers = re.findall(r"\b\d+\b", text) + [
        w
        for w in ("two", "three", "four", "five", "deux", "trois", "quatre", "cinq", "both", "les deux")
        if re.search(r"\b" + w + r"\b", text)
    ]
    return best


# "I loaded the pages", "reloaded, go", "can you continue printing?": the user says the stack is back in the tray or
# asks to carry on. A reply, not a new order, so it may run longer than a bare "yes".
_GO_ON = re.compile(
    r"\b(?:i |i've |we've |i have )?(?:re)?loaded\b|\b(?:paper|pages|sheets|stack) (?:is |are )?(?:back )?in\b"
    r"|\bready to print\b|\bcontinue (?:printing|the print|with the print)|\b(?:carry|go) on\b|\bkeep printing\b"
    r"|\bc'est (?:recharge|remis|charge)\b|\b(?:j'ai )?(?:remis|recharge) (?:les feuilles|le papier|la pile)\b"
    r"|\bcontinue (?:l'impression|a imprimer)\b"
)


def classify_reply(prompt, *, max_words=12, max_words_go_on=30):
    """A reply to the one pending question: yes / yes_always / no / unclear / other (+ frustrated)."""
    text = own_words(prompt).strip()
    go_on = bool(_GO_ON.search(text))
    if len(text.split()) > (max_words_go_on if go_on else max_words) and not _YES.search(text):
        return "other", False  # a long reply counts only when it starts with a yes / print / go ahead
    yes, no, always = bool(_YES.search(text)) or go_on, bool(_NO.search(text)), bool(_ALWAYS.search(text))
    if re.match(r"^\W*(?:always|toujours)\b", text):
        yes = True
    if not yes and (_REQ_EN.search(text) or _REQ_FR.search(text)) and not no:
        yes = True  # "just print it", "mais imprime !"
    frustrated = bool(_FRUSTRATED.search(text))
    if yes and no:
        return "unclear", frustrated
    if no:
        return "no", frustrated
    if yes:
        return ("yes_always" if always else "yes"), frustrated
    return "other", frustrated


# --------------------------------------------------------------------------------------------------------------------
# Maintenance: which action the user named, and whether they asked for it
# --------------------------------------------------------------------------------------------------------------------

_MAINT_WORDS = [  # (action, names) - most expensive first, so "deep cleaning" is not read as "cleaning"
    (
        "ink_flush",
        r"ink flush|system cleaning|power cleaning|purge (?:d'encre|de l'encre|des encres)|rincage d'encre",
    ),
    ("deep_cleaning", r"deep[- ](?:print ?head )?clean\w*|nettoyage (?:en profondeur|approfondi|intensif)"),
    (
        "cleaning",
        (
            r"(?:print ?head |head |nozzle )?cleaning|clean (?:the |my )?(?:print ?)?(?:heads?|nozzles)"
            r"|nettoy\w* (?:des |les |la |de la )?(?:tetes?|buses)|nettoyage"
        ),
    ),
    (
        "alignment",
        r"(?:print ?)?head alignment|align (?:the |my )?(?:print ?)?heads?|alignement (?:des |de la )?tetes?",
    ),
    (
        "nozzle_check",
        (
            r"nozzle (?:check|test)(?: pattern)?|(?:verification|test|controle) des buses"
            r"|motif de (?:verification|controle)"
        ),
    ),
    ("test_page", r"test page|page de test|blank page|page blanche"),
]
MAINTENANCE = [(action, TIERS[action], names) for action, names in _MAINT_WORDS]  # tiers: printerkit.maintenance
_MAINT_VERB = (
    r"(?:run|do|perform|start|launch|print|execute|try|trigger|lance|lancer|fais|faire|effectue|effectuer"
    r"|imprime|imprimer|demarre|execute|refais)"
)
_MAINT_REQ = (
    r"(?:(?:^|,)\W*" + _FILLER_EN + _FILLER_FR + r"|\b(?:can|could|would|will) you (?:please |now |just )*"
    r"|\b(?:please|pls|go ahead and|and|then|et|puis|tu peux|peux-tu|pourrais-tu) )"
)


def classify_maintenance(prompt):
    """``(action, tier, asked)``: the maintenance action the message names, and whether it orders it by name."""
    text = own_words(prompt)
    for action, tier, names in MAINTENANCE:
        named = re.search(r"\b(?:" + names + r")\b", text)
        if not named:
            continue
        asked = bool(
            re.search(_MAINT_REQ + _MAINT_VERB + r"\b.{0,40}\b(?:" + names + r")\b", text)
            or re.search(_MAINT_REQ + r"(?:" + names + r")\b", text)  # "clean the print head", "nettoie les buses"
        ) and not re.search(
            r"\b(?:should|shall|do i need|would it help|faut-il|est-ce qu'il faut|dois-je|how|comment"
            r"|don't|do not|ne \w+ pas|sans|without|before|avant)\b",
            text,
        )
        return action, tier, asked
    return None, 0, False


def maintenance_gate(tier, asked, *, confirmed="", prerequisites_met=True):
    """Tier 1-2: a by-name order from the user is the yes. Tier 3-4: always a separate yes that states the cost."""
    if tier == 0:
        return "ALLOW", "read_only"
    if confirmed == "named_yes" or (confirmed == "yes" and tier <= 3):
        return ("ALLOW", "confirmed") if prerequisites_met or tier <= 2 else ("ASK", "ladder_step_skipped")
    if tier <= 2 and asked:
        return "ALLOW", "asked_by_name"
    return "ASK", {1: "uses_a_sheet", 2: "uses_ink", 3: "uses_more_ink", 4: "uses_a_lot_of_ink"}[tier]


# --------------------------------------------------------------------------------------------------------------------
# The gate: what happens when an agent tries to print, given the verdict on the user's own latest message
# --------------------------------------------------------------------------------------------------------------------


@dataclass
class Job:
    file: str = "report.pdf"
    pages: int = 3  # printed sides: pages after page ranges and N-up
    copies: int = 1
    known_pages: bool = True

    @property
    def total(self):
        return self.pages * self.copies

    @property
    def ext(self):
        return self.file.rsplit(".", 1)[-1].lower() if "." in self.file else ""


@dataclass
class Ctx:
    origin: str = "human"  # human | peer | system | unknown  (who wrote the latest prompt)
    offered: bool = False  # the agent offered this exact job in its last message
    last_printed: bool = False  # this exact job is the last one printed in this session
    pending_reply: str = ""  # classify_reply() of this prompt when a question was pending for this exact job
    duplicate: bool = False  # same job fingerprint already sent inside the dedupe window
    printer_ready: bool = True
    paused: bool = False  # after "stop printing" / a telling-off
    used_this_turn: int = 0  # pages already printed for this user message
    used_today: int = 0
    day_budget: int = 100
    candidates: list = field(default_factory=list)  # file names this session named, offered or printed lately
    mid_run: str = ""  # a manual two-sided run of ANOTHER file is unfinished: its name


def _linked(verdict, job, rules):
    stem = _fold(job.file.rsplit("/", 1)[-1])
    passes = re.match(r"^(.*)-pass[12](\.\w+)$", stem)  # the two halves of a manual-duplex split of the named file
    for t in verdict.targets:
        t = _fold(t).rsplit("/", 1)[-1]
        if t == stem or t == stem.rsplit(".", 1)[0] or t.rstrip("s") == job.ext:
            return True
        if passes and t in (passes.group(1) + passes.group(2), passes.group(1)):
            return True
        if t in ("word document", "word doc", "document word") and job.ext in ("doc", "docx"):
            return True
        if t == "powerpoint" and job.ext in ("ppt", "pptx"):
            return True
        if any(_fold(n) in t for n in rules["paper_nouns"]):
            return True
    return False


def base_name(name):
    """A file's name with a manual-duplex half folded into the file it came from.

    >>> base_name("/x/Set9-chemins-pass2.pdf")
    'set9-chemins.pdf'
    >>> base_name("report.pdf")
    'report.pdf'
    """
    stem = _fold(name.rsplit("/", 1)[-1])
    m = re.match(r"^(.*)-pass[12](\.\w+)$", stem)
    return m.group(1) + m.group(2) if m else stem


def _infer(job, ctx, rules):
    """'Print it / these' with no offer on record: the question to ask, or None when exactly one file is meant.

    >>> r = {"inference": {"enabled": True, "max_pages": 10}}
    >>> _infer(Job(file="a.pdf", pages=3), Ctx(candidates=["a.pdf"]), r) is None
    True
    >>> _infer(Job(file="a.pdf", pages=3), Ctx(candidates=["a.pdf", "b.pdf"]), r)
    'which_file'
    """
    inf = rules.get("inference") or {}
    names = list(dict.fromkeys(ctx.candidates))
    if not inf.get("enabled") or not names:
        return "print_it_without_offer"  # nothing to go on: confirm the one file the agent has
    if len(names) > 1:
        return "which_file"
    if names != [base_name(job.file)]:
        return "print_it_without_offer"
    if ctx.mid_run and ctx.mid_run != names[0]:
        return "unfinished_run"
    if not job.known_pages or job.total > inf.get("max_pages", 10):
        return "print_it_without_offer"
    return None


def gate(verdict, job=None, ctx=None, rules=None):
    """(outcome, reason code). Outcomes: ALLOW, ASK (one question, a pending request), OFFER (deliver + one line), DENY."""
    rules = DEFAULT_RULES if rules is None else rules
    job, ctx = job or Job(), ctx or Ctx()
    if ctx.paused or verdict.kind in ("stop", "scolding"):
        return "DENY", "paused"
    if verdict.kind == "negated":
        return "DENY", "user_said_no_print"
    if ctx.duplicate and not (verdict.again and verdict.kind.startswith("paper")):
        return "DENY", "duplicate"
    if not ctx.printer_ready:
        return "ASK", "printer_not_ready"
    if ctx.origin != "human":
        return "ASK", "request_not_from_user"
    if ctx.pending_reply in ("yes", "yes_always"):
        return "ALLOW", "confirmed"
    if ctx.pending_reply in ("no",):
        return "DENY", "user_said_no_print"
    kind = verdict.kind
    if rules["trigger_mode"] == "ask_always":
        return "ASK", "ask_always"
    if kind == "paper_target" and rules["trigger_mode"] == "explicit_device":
        return "ASK", "no_printer_word"
    if kind == "paper_target" and not _linked(verdict, job, rules):
        return "ASK", "different_file"
    trusting = rules["trigger_mode"] == "order"  # the user's order is enough; limits and duplicates still apply
    if kind == "paper_target" and job.ext not in rules["printable_extensions"] and not trusting:
        return "ASK", "extension_not_printable"
    allow_code = kind
    if trusting and kind == "ambiguous" and verdict.code in ("no_printer_word_or_file", "extension_not_printable"):
        kind = allow_code = "paper_described"
    if kind == "paper_anaphoric" and not (ctx.offered or (verdict.again and ctx.last_printed)):
        asked = _infer(job, ctx, rules)
        if asked and trusting and asked not in ("which_file", "unfinished_run"):
            asked = None  # trusted: only a real doubt about which file is still asked
        if asked:
            return "ASK", asked
        allow_code = "inferred_single_file"
    if kind in ("ambiguous", "screen", "info", "conflict", "standing_rule"):
        return "ASK", verdict.code or "not_an_order"
    if kind == "none":
        return "OFFER", "not_asked"
    if not job.known_pages:
        return "ASK", "page_count_unknown"
    if (
        job.copies > 1
        and str(job.copies) not in verdict.numbers
        and not (job.copies == 2 and {"two", "deux", "both", "les deux"} & set(verdict.numbers))
    ):
        return "ASK", "copies_not_stated"
    if ctx.used_this_turn + job.total > rules["max_pages"]:
        return "ASK", "over_page_limit"
    if ctx.used_today + job.total > ctx.day_budget:
        return "ASK", "over_day_budget"
    return "ALLOW", allow_code


# --------------------------------------------------------------------------------------------------------------------
# The test table: (utterance, context note, expected verdict, expected outcome if the agent then tries to print, job, ctx)
# --------------------------------------------------------------------------------------------------------------------
