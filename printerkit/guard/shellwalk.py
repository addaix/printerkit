r"""A small shell-command walker: the simple commands a Bash command line would run, quote-aware.

Words inside quotes, comments and heredoc bodies are data. It looks inside ``;``, ``&&``, ``|``,
``$(...)``, backticks, wrappers (``sudo``, ``env``, ``xargs``, ``timeout``...), ``bash -c``, ``eval``,
``ssh host '...'`` and ``find -exec``. Stdlib only: the guard hook imports it on every shell call.

>>> [w[0] for w in commands("cd /tmp && echo 'lp x' | sudo lp -d Office a.pdf  # lp")]
['cd', 'echo', 'lp']
>>> [w[0] for w in commands('bash -c "lpr a.pdf"')]
['bash', 'lpr']
>>> commands("cat <<EOF\nlp a.pdf\nEOF")
[['cat', '<<EOF']]
"""

import os
import re
import shlex

SEPARATORS = set(";&|()\n")
# Words that run the next word as a command, with the flags of each that take a value
# (``xargs -I {} rm {}``, ``sudo -u x rm``). Flags not listed take no value.
WRAPPERS = {
    "sudo": {"-u", "-g", "-C", "-h", "-p", "-r", "-t", "-U", "-D"},
    "doas": {"-u", "-C"},
    "xargs": {"-I", "-n", "-P", "-L", "-d", "-E", "-s", "-a"},
    "env": {"-u", "-C", "-S"},
    "nice": {"-n"},
    "timeout": {"-s", "-k"},
    "gtimeout": {"-s", "-k"},
    "nohup": set(),
    "time": set(),
    "exec": set(),
    "builtin": set(),
    "command": set(),
    "caffeinate": set(),
    "busybox": set(),
    "watch": {"-n", "-d"},
    "parallel": {"-j"},
    "{": set(),
    "!": set(),
    "if": set(),
    "then": set(),
    "else": set(),
    "elif": set(),
    "do": set(),
    "while": set(),
    "until": set(),
}
SSH_VALUE_FLAGS = {
    "-p",
    "-i",
    "-o",
    "-l",
    "-F",
    "-J",
    "-L",
    "-R",
    "-D",
    "-b",
    "-c",
    "-E",
    "-e",
    "-m",
    "-O",
    "-Q",
    "-S",
    "-W",
    "-w",
    "-B",
}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
HEREDOC = re.compile(r"(?<!<)<<(?!<)-?\s*(['\"]?)([^\s'\"<>;&|()]+)\1[^\n]*\n")
# A literal argument the shell passes through unchanged: plain characters, or a
# single-quoted string (fully literal), or a double-quoted one without $ ` or \.
# No leading `=` (zsh expands `=cmd` to its path), no `^` or inner `~` (zsh globs).
SAFE_ARG = r"(?:[A-Za-z0-9_@%+:,./-][A-Za-z0-9_@%+=:,./-]*|~/[A-Za-z0-9_@%+=:,./-]*|'[^'\n]*'|\"[^\"$`\\\n]*\")"


def _inside_quotes(line_prefix):
    """Rough check that the end of ``line_prefix`` sits inside a quoted string."""
    single = double = False
    for c in line_prefix:
        if c == "'" and not double:
            single = not single
        elif c == '"' and not single:
            double = not double
    return single or double


def split_heredocs(command):
    """``(text without heredoc bodies, [(line before the body, body, delimiter quoted)])``."""
    out, bodies, pos = [], [], 0
    for m in HEREDOC.finditer(command):
        if m.start() < pos:
            continue
        line_start = command.rfind("\n", 0, m.start()) + 1
        if _inside_quotes(command[line_start : m.start()]):
            continue  # `echo '<<EOF'` is text; a quoted "$(cat <<EOF" is handled with its $(...)
        end = re.compile(r"^\s*" + re.escape(m.group(2)) + r"\s*$", re.MULTILINE).search(command, m.end())
        body_end = end.start() if end else len(command)
        bodies.append((command[line_start : m.start()], command[m.end() : body_end], bool(m.group(1))))
        out.append(command[pos : m.end()])
        pos = end.end() if end else len(command)
    out.append(command[pos:])
    return "".join(out), bodies


def scan(text):
    """``(text without comments, [bodies of $(...) and backticks])``, quote-aware.

    A ``#`` starts a comment only at the start of a word, outside quotes, as in bash.
    Substitutions run inside double quotes too, so their bodies are collected there.
    """
    out, subs, i, n = [], [], 0, len(text)
    single = double = False
    while i < n:
        c = text[i]
        if single:
            single = c != "'"
            out.append(c)
        elif c == "\\" and i + 1 < n:
            out.append(text[i : i + 2])
            i += 1
        elif c == "'" and not double:
            single = True
            out.append(c)
        elif c == '"':
            double = not double
            out.append(c)
        elif c == "#" and not double and (i == 0 or text[i - 1] in " \t\n;&|()"):
            while i < n and text[i] != "\n":
                i += 1
            continue
        elif c == "$" and text[i + 1 : i + 2] == "(":
            depth, j = 1, i + 2
            while j < n and depth:
                depth += {"(": 1, ")": -1}.get(text[j], 0)
                j += 1
            subs.append(text[i + 2 : j - 1])
            out.append(text[i:j])
            i = j
            continue
        elif c == "`":
            j = text.find("`", i + 1)
            j = n if j < 0 else j
            subs.append(text[i + 1 : j])
            out.append(text[i : j + 1])
            i = j + 1
            continue
        else:
            out.append(c)
        i += 1
    return "".join(out), subs


def _substitutions(body):
    """``$(...)`` and backtick bodies in an unquoted heredoc body (quotes there are literal)."""
    return scan(body.replace("'", " ").replace('"', " "))[1]


def tokens(text):
    """Shell words and separators (a separator token is made only of ``;&|()`` or newlines)."""
    lex = shlex.shlex(text, posix=True, punctuation_chars=";&|()\n")
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    lex.commenters = ""  # comments were removed by scan(), the bash way
    return list(lex)


def _is_sep(tok):
    return bool(tok) and set(tok) <= SEPARATORS


def segments(text):
    """The simple commands in ``text`` (comments already removed), each a list of words."""
    seg, out = [], []
    for tok in tokens(text):
        if _is_sep(tok):
            if seg:
                out.append(seg)
            seg = []
        else:
            seg.append(tok)
    if seg:
        out.append(seg)
    return out


def _command_words(seg):
    """Strip leading assignments and wrappers (with their flags): the real command and its args."""
    i = 0
    while i < len(seg):
        w = seg[i]
        name = os.path.basename(w)
        if ASSIGNMENT.match(w):
            i += 1
        elif name in WRAPPERS:
            if name == "command" and seg[i + 1 : i + 2] in (["-v"], ["-V"]):
                return []  # a lookup, runs nothing
            i += 1
            value_flags = WRAPPERS[name]
            while i < len(seg) and (seg[i].startswith("-") or (name == "env" and ASSIGNMENT.match(seg[i]))):
                if name == "env" and seg[i] == "-S" and i + 1 < len(seg):  # env -S 'cmd args'
                    try:
                        return _command_words(shlex.split(seg[i + 1]) + seg[i + 2 :])
                    except ValueError:
                        return seg[i + 1].split() + seg[i + 2 :]
                i += 2 if seg[i] in value_flags else 1
            if name in ("timeout", "gtimeout") and i < len(seg) and re.match(r"^\d", seg[i]):
                i += 1
        else:
            break
    return seg[i:]


def _ssh_payload(args):
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in SSH_VALUE_FLAGS else 1
    return " ".join(args[i + 1 :])  # after the host


RUNNERS = {"uv", "uvx", "pipx", "poetry", "pdm", "hatch", "npx", "arch", "exec"}


def commands(command, depth=0):
    """Every simple command's words in ``command``, including nested ones."""
    if not command or not command.strip():
        return []
    if depth > 4:
        return []
    text, _heredocs = split_heredocs(command)
    text, subs = scan(text)
    out = []
    for sub in subs:
        out += commands(sub, depth + 1)
    try:
        segs = segments(text)
    except ValueError:
        segs = [line.split() for line in re.split(r"[;&|\n]", text)]
    for seg in segs:
        words = _command_words(seg)
        if not words:
            continue
        out.append(words)
        cmd, args = os.path.basename(words[0]), words[1:]
        if cmd in SHELLS:
            for i, a in enumerate(args):
                if re.match(r"^-[A-Za-z]*c$", a) and i + 1 < len(args):
                    out += commands(args[i + 1], depth + 1)
        elif cmd == "eval":
            out += commands(" ".join(args), depth + 1)
        elif cmd == "ssh":
            out += commands(_ssh_payload(args), depth + 1)
        elif cmd == "find":
            for i, a in enumerate(args):
                if a in ("-exec", "-execdir", "-ok", "-okdir"):
                    out.append(args[i + 1 :])
        elif cmd in RUNNERS:
            rest = [w for w in args if not w.startswith("-")]
            if rest and rest[0] == "run":
                rest = rest[1:]
            if rest:
                out.append(rest)
    return out
