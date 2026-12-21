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

:func:`walk` also says which wrappers each command ran under: a consumer that judges a command by
its arguments needs to know when ``xargs`` or ``parallel`` append more from their input.

>>> walk("echo x | stdbuf -oL xargs -n 1 ipptool ipp://p/ipp/print")
[((), ['echo', 'x']), (('stdbuf', 'xargs'), ['ipptool', 'ipp://p/ipp/print'])]
"""

import os
import re
import shlex

SEPARATORS = set(";&|()\n")
# Words that run the next word as a command, with the flags of each that take a value
# (``xargs -I {} rm {}``, ``sudo -u x rm``, ``sudo --user x rm``). Flags not listed take no
# value; a ``--flag=value`` is one word. ``--`` ends a wrapper's flags.
WRAPPERS = {
    "sudo": {"-u", "-g", "-C", "-h", "-p", "-r", "-t", "-U", "-D", "-R", "-T"}
    | {"--user", "--group", "--close-from", "--host", "--prompt", "--role", "--type"}
    | {"--other-user", "--chdir", "--chroot", "--command-timeout"},
    "doas": {"-u", "-C"},
    "xargs": {"-I", "-n", "-P", "-L", "-d", "-E", "-s", "-a"}
    | {"--arg-file", "--delimiter", "--max-args", "--max-procs", "--max-lines", "--max-chars"},
    "env": {"-u", "-C", "-S", "--unset", "--chdir", "--split-string"},
    "nice": {"-n", "--adjustment"},
    "timeout": {"-s", "-k", "--signal", "--kill-after"},
    "gtimeout": {"-s", "-k", "--signal", "--kill-after"},
    "nohup": set(),
    "time": {"-f", "-o", "--format", "--output"},
    "exec": {"-a"},
    "builtin": set(),
    "command": set(),
    "caffeinate": {"-t", "-w"},
    "busybox": set(),
    "watch": {"-n", "--interval"},  # -d takes its optional value attached
    "parallel": {"-j", "--jobs"},
    "stdbuf": {"-i", "-o", "-e", "--input", "--output", "--error"},
    "setsid": set(),
    "unbuffer": set(),
    "ionice": {"-c", "-n", "-p", "-P", "-u", "--class", "--classdata", "--pid", "--pgid", "--uid"},
    "chrt": {"-T", "-P", "-D", "--sched-runtime", "--sched-period", "--sched-deadline"},
    "taskset": set(),
    "flock": {"-w", "-E", "--timeout", "--wait", "--conflict-exit-code"},
    "runuser": {"-u", "-g", "-G", "-s", "-w", "--user", "--group", "--supp-group", "--shell"}
    | {"--whitelist-environment"},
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
# Wrappers that take positional words before the command: ``chrt 10 cmd``, ``taskset 0x1 cmd``,
# ``flock /tmp/lock cmd`` (timeout's duration is read apart: it is a number).
POSITIONALS = {"chrt": 1, "taskset": 1, "flock": 1}
# Words whose flag takes a whole command line, run by a shell: ``su -c 'cmd'``, ``flock f -c 'cmd'``.
COMMAND_STRING_FLAGS = {
    "su": {"-c", "--command", "--session-command"},
    "runuser": {"-c", "--command", "--session-command"},
    "script": {"-c", "--command"},
    "flock": {"-c", "--command"},
}
# Wrappers that append words read from their input to the command they run.
FEEDERS = {"xargs", "parallel"}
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


#: What a ``$(...)`` or backtick substitution leaves in the line around it: one word the shell
#: fills in, so ``$(echo lp) a.pdf`` stays one command. The word carries its body (hex), so a
#: reader can tell what it may print (:func:`substitution_body`).
_SUBSTITUTION = re.compile(r"\$__sub_([0-9a-f]*)__")


def substitution_word(body):
    """The word a substitution of ``body`` leaves in the line.

    >>> substitution_word("echo lp"), substitution_body(substitution_word("echo lp"))
    ('$__sub_6563686f206c70__', 'echo lp')
    """
    return "$__sub_" + body.encode().hex() + "__"


def substitution_body(word):
    """The body of the substitution word ``word`` (as :func:`substitution_word` made it), or None."""
    m = _SUBSTITUTION.fullmatch(word)
    return bytes.fromhex(m.group(1)).decode(errors="replace") if m else None


def scan(text):
    """``(text without comments, [bodies of $(...) and backticks])``, quote-aware.

    A ``#`` starts a comment only at the start of a word, outside quotes, as in bash.
    Substitutions run inside double quotes too, so their bodies are collected there; each
    leaves its :func:`substitution_word` in the text.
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
            out.append(substitution_word(subs[-1]))
            i = j
            continue
        elif c == "`":
            j = text.find("`", i + 1)
            j = n if j < 0 else j
            subs.append(text[i + 1 : j])
            out.append(substitution_word(subs[-1]))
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


def _flag(word, value_flags, strings=(), split=()):
    """How a wrapper reads the flag ``word``: ``(kind, inline value or None)``.

    ``kind`` is ``"string"`` (its value is a command line: ``flock -c``, ``su -lc``), ``"split"``
    (``env -S``), ``"value"`` (it takes a value: the rest of the word, else the next word) or
    ``"bare"``. Short flags are read letter by letter, as getopt does: ``sudo -iu root``.

    >>> _flag("-iu", {"-u"}), _flag("-u0", {"-u"}), _flag("--user=x", {"--user"}), _flag("-qc", set(), {"-c"})
    (('value', None), ('value', '0'), ('bare', None), ('string', None))
    """
    if word.startswith("--"):
        key, eq, value = word.partition("=")
        inline = value if eq else None
        if key in strings:
            return "string", inline
        if key in split:
            return "split", inline
        return ("value", None) if key in value_flags and not eq else ("bare", None)
    letters = word[1:]
    for k, letter in enumerate(letters):
        flag, rest = "-" + letter, letters[k + 1 :] or None
        if flag in strings:
            return "string", rest
        if flag in split:
            return "split", rest
        if flag in value_flags:
            return "value", rest
    return "bare", None


def _command_words(seg):
    """Strip leading assignments and wrappers (with their flags): ``(wrappers, the real command and its args)``.

    A wrapper whose flag takes a command line (``flock f -c 'cmd'``) is read as ``sh -c 'cmd'``.
    """
    i, wrappers = 0, []
    while i < len(seg):
        w = seg[i]
        name = os.path.basename(w)
        if ASSIGNMENT.match(w):
            i += 1
        elif name in WRAPPERS:
            if name == "command" and seg[i + 1 : i + 2] in (["-v"], ["-V"]):
                return wrappers, []  # a lookup, runs nothing
            wrappers.append(name)
            i += 1
            value_flags = WRAPPERS[name]
            strings = COMMAND_STRING_FLAGS.get(name, set())
            split = {"-S", "--split-string"} if name == "env" else set()
            positionals = POSITIONALS.get(name, 0)
            if name == "runuser" and not _has_user_flag(seg[i:], value_flags):
                positionals = 1  # `runuser [options] USER -c cmd`; with -u, the command follows
            while i < len(seg):
                a = seg[i]
                if a == "--":
                    i += 1
                    break
                if a.startswith("-") or (name == "env" and ASSIGNMENT.match(a)):
                    kind, inline = _flag(a, value_flags, strings, split) if a.startswith("-") else ("bare", None)
                    if kind in ("string", "split"):
                        line = inline if inline is not None else (seg[i + 1] if i + 1 < len(seg) else "")
                        rest = seg[i + (1 if inline is not None else 2) :]
                        if kind == "string":
                            return wrappers, ["sh", "-c", line]
                        try:  # env -S 'cmd args'
                            inner, words = _command_words(shlex.split(line) + rest)
                        except ValueError:
                            inner, words = _command_words(line.split() + rest)
                        return wrappers + inner, words
                    i += 2 if kind == "value" and inline is None else 1
                elif positionals:  # chrt's priority, taskset's mask, flock's file: then flags again
                    positionals -= 1
                    i += 1
                else:
                    break
            if name in ("timeout", "gtimeout") and i < len(seg) and re.match(r"^\d", seg[i]):
                i += 1
        else:
            break
    return wrappers, seg[i:]


def _has_user_flag(words, value_flags):
    """Whether runuser's own flags (up to its first other word) hold ``-u`` / ``--user``."""
    i = 0
    while i < len(words) and words[i].startswith("-") and words[i] != "--":
        if words[i] in ("-u", "--user") or words[i].startswith("--user="):
            return True
        kind, inline = _flag(words[i], value_flags)
        i += 2 if kind == "value" and inline is None else 1
    return False


def _ssh_payload(args):
    i = 0
    while i < len(args) and args[i].startswith("-"):
        i += 2 if args[i] in SSH_VALUE_FLAGS else 1
    return " ".join(args[i + 1 :])  # after the host


RUNNERS = {"uv", "uvx", "pipx", "poetry", "pdm", "hatch", "npx", "arch", "exec"}


def commands(command, depth=0):
    """Every simple command's words in ``command``, including nested ones."""
    return [words for _wrappers, words in walk(command, depth)]


def walk(command, depth=0):
    """Every simple command in ``command``, including nested ones, as ``(wrappers, words)``: the
    wrappers it ran under (``sudo``, ``xargs``...), outermost first, and its own words."""
    if not command or not command.strip():
        return []
    if depth > 4:
        return []
    text, _heredocs = split_heredocs(command)
    text, subs = scan(text)
    out = []
    for sub in subs:
        out += walk(sub, depth + 1)
    try:
        segs = segments(text)
    except ValueError:
        segs = [line.split() for line in re.split(r"[;&|\n]", text)]
    for seg in segs:
        wrappers, words = _command_words(seg)
        if not words:
            continue
        wrappers = tuple(wrappers)
        out.append((wrappers, words))
        cmd, args = os.path.basename(words[0]), words[1:]
        if cmd in SHELLS:
            for i, a in enumerate(args):
                if re.match(r"^-[A-Za-z]*c$", a) and i + 1 < len(args):
                    out += walk(args[i + 1], depth + 1)
        elif cmd in COMMAND_STRING_FLAGS:  # su -c 'cmd', script -qc 'cmd'
            for i, a in enumerate(args):
                kind, inline = _flag(a, set(), COMMAND_STRING_FLAGS[cmd]) if a.startswith("-") else ("", None)
                if kind == "string":
                    line = inline if inline is not None else (args[i + 1] if i + 1 < len(args) else "")
                    out += walk(line, depth + 1)
        elif cmd == "eval":
            out += walk(" ".join(args), depth + 1)
        elif cmd == "ssh":
            out += walk(_ssh_payload(args), depth + 1)
        elif cmd == "find":
            for i, a in enumerate(args):
                if a in ("-exec", "-execdir", "-ok", "-okdir"):
                    inner, run = _command_words(args[i + 1 :])
                    if run:
                        out.append((wrappers + ("find", *inner), run))
        elif cmd in RUNNERS:
            rest = [w for w in args if not w.startswith("-")]
            if rest and rest[0] == "run":
                rest = rest[1:]
            inner, run = _command_words(rest)
            if run:
                out.append((wrappers + tuple(inner), run))
    return out
