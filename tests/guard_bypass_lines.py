"""Lines that reach a printer and that a version of #25 let through (its reviews): each must
stay refused. Kept apart as data, read by test_guard_routes."""

import shlex

BODIES_FILLER = "".join(f"x{n}=$(: {n}); " for n in range(4200))
MANY_VARIABLES = "".join(f"V{n}=a; " for n in range(20_000)) + ":; " * 20_000 + "lp a.pdf"
#: A heredoc's opening line a backtracking pattern reads in quadratic time (past the hook's timeout).
PARENS_LINE = "lp a.pdf; echo '" + "(/" * 50_000 + "' <<E\nx\nE"


def _nested_eval(inner, levels):
    for _ in range(levels):
        inner = "eval " + shlex.quote(inner)
    return inner


_DECOYS = " ".join(f"$A{n}" for n in range(32))
_LITERAL_DECOYS = "; ".join(f"P=a{n}" for n in range(40))

#: Round 2: values hidden behind many others, read builtins, unreadable lines, env -S, deep eval,
#: a name that looks like a substitution word.
BYPASS_LINES_2 = [
    "".join(f"P=$A{n}; " for n in range(32)) + "P=lp; $P a.pdf",
    f"for c in {_DECOYS} lp; do $c a.pdf; done",
    "x=$(echo " + " ".join(f"P=a{n}" for n in range(32)) + "); P=lp; $P a.pdf",
    ": " + " ".join(f"${{P:=a{n}}}" for n in range(32)) + "; P=lp; $P a.pdf",
    f"{_LITERAL_DECOYS}; P=lp; $P a.pdf",
    "IFS= read -r P <<< lp; $P a.pdf",
    "builtin read P <<< lp; $P a.pdf",
    "command read P <<< lp; $P a.pdf",
    "P='lp'; $P a.pdf; echo $'it\\'s'",
    "P=\"lp\"; $P a.pdf; echo $'it\\'s'",
    "for c in 'lp'; do $c a.pdf; done; echo $'it\\'s'",
    "env -S \"X=1 P=lp sh -c '\\$P a.pdf'\"",
    _nested_eval("P=lp", 6) + "; $P a.pdf",
    "__sub_6563686f206c70__=lp; $__sub_6563686f206c70__ a.pdf",
    "__sub_0__=lp; $__sub_0__ a.pdf",
]

BYPASS_LINES = [
    # a value set earlier on the line, used inside a substitution
    "P=lp; x=$($P a.pdf)",
    "P=lp; echo `$P a.pdf`",
    "for c in lp; do echo $($c a.pdf); done",
    "P=lp; [[ $($P a.pdf) ]]",
    "P=lp; echo ${X:-$($P a.pdf)}",
    # assignments after a declaration builtin or a wrapper
    "export P=lp; $P a.pdf",
    "declare P=lp; $P a.pdf",
    "declare -x P=lp; $P a.pdf",
    "local P=lp; $P a.pdf",
    "readonly P=lp; $P a.pdf",
    "typeset P=lp; $P a.pdf",
    "builtin export P=lp; $P a.pdf",
    "command export P=lp; $P a.pdf",
    "env P=lp sh -c '$P a.pdf'",
    "sudo P=lp sh -c '$P a.pdf'",
    "time P=lp; $P a.pdf",
    # an assignment that runs in a subshell does not replace
    "P=lp; P=ruff & $P a.pdf",
    "P=lp; P=ruff& $P a.pdf",
    "P=lp; P=ruff | cat; $P a.pdf",
    "P=lp; P=ruff |& cat; $P a.pdf",
    "P=lp\nP=ruff | true\n$P a.pdf",
    # quoted or escaped keywords
    'P=lp; if false; then "fi"; P=ruff; fi; $P a.pdf',
    "P=lp; if false; then \\fi; P=ruff; fi; $P a.pdf",
    'P=lp; if false; then f""i; P=ruff; fi; $P a.pdf',
    "P=lp; while false; do 'done'; P=ruff; done; $P a.pdf",
    'P=lp; { "}"; P=ruff; } && false; $P a.pdf',
    # a line shlex cannot read
    "P=lp; false && P=ruff; $P a.pdf; echo $'it\\'s'",
    "P=lp; P=ruff & $P a.pdf; echo $'it\\'s'",
    # many substitutions before the use
    "$(command -v lp) a.pdf; " + BODIES_FILLER,
    "$(echo lp) a.pdf; " + BODIES_FILLER,
    "P=$(command -v lp); $P a.pdf; " + BODIES_FILLER,
    # read with its word attached
    "read P <<<lp; $P a.pdf",
    # a heredoc a shell reads, using a variable of the line
    "P=lp; sh <<EOF\n$P a.pdf\nEOF",
]

#: Round 3: a path or empty value behind a decoy that matches a route only in part, and quoted
#: text the line runs as code.
BYPASS_LINES_3 = [
    "A=/usr/bin/; A=c; B=lp; " + "; ".join(f"B=z{n}" for n in range(40)) + "; $A$B a.pdf",
    "A=; A=c; B=lp; " + "; ".join(f"B=z{n}" for n in range(40)) + "; ${A}${B} a.pdf",
    "A=./; A=s; B=lp; " + "; ".join(f"B=z{n}" for n in range(40)) + "; $A$B a.pdf",
    "x='true; P=lp'; eval $x; $P a.pdf",
    "x='true; P=lp'; eval \"$x\"; $P a.pdf",
    "x='for c in lp; do :; done'; eval $x; $c a.pdf",
    "x='read P <<< lp'; eval $x; $P a.pdf",
    "echo 'true; P=lp' > f.sh; . ./f.sh; $P a.pdf",
]
#: Many distinct words over one large loop: each word's values are not sorted again.
MANY_WORDS_OVER_MANY_VALUES = (
    "for c in "
    + " ".join(f"v{n}" for n in range(5000))
    + " lp; do :; done; "
    + "; ".join(f"${{c}}{n} x" for n in range(1000))
    + "; $c a.pdf"
)
