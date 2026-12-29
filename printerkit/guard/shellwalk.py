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
    "strace": {"-o", "-e", "-p", "-P", "-s", "-S", "-u", "-a", "-b", "-I", "-O", "-X"}
    | {"--output", "--expr", "--attach", "--trace-path", "--string-limit", "--summary-sort-by", "--user"},
    "ltrace": {"-o", "-e", "-p", "-s", "-u", "-a", "-n", "-A", "-D", "-F", "-l"}
    | {"--output", "--library", "--align", "--indent"},
    "pkexec": {"--user"},
    "chroot": {"--userspec", "--groups"},
    "systemd-run": {"-p", "-u", "-E", "-M", "-H", "--property", "--unit", "--setenv", "--machine", "--host"}
    | {"--description", "--slice", "--uid", "--gid", "--nice", "--working-directory", "--on-calendar"}
    | {"--on-active", "--on-boot", "--on-startup", "--on-unit-active", "--on-unit-inactive", "--timer-property"}
    | {"--path-property", "--socket-property", "--service-type", "--send-sighup", "--shell"},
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
# ``flock /tmp/lock cmd``, ``chroot / cmd`` (timeout's duration is read apart: it is a number).
POSITIONALS = {"chrt": 1, "taskset": 1, "flock": 1, "chroot": 1}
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
    """``(text without heredoc bodies, [(the line that opens the body, body, delimiter quoted)])``."""
    out, bodies, pos = [], [], 0
    for m in HEREDOC.finditer(command):
        if m.start() < pos:
            continue
        line_start = command.rfind("\n", 0, m.start()) + 1
        if _inside_quotes(command[line_start : m.start()]):
            continue  # `echo '<<EOF'` is text; a quoted "$(cat <<EOF" is handled with its $(...)
        end = re.compile(r"^\s*" + re.escape(m.group(2)) + r"\s*$", re.MULTILINE).search(command, m.end())
        body_end = end.start() if end else len(command)
        bodies.append((command[line_start : m.end()], command[m.end() : body_end], bool(m.group(1))))
        out.append(command[pos : m.end()])
        pos = end.end() if end else len(command)
    out.append(command[pos:])
    return "".join(out), bodies


#: What a ``$(...)`` or backtick substitution leaves in the line around it: one word the shell
#: fills in, so ``$(echo lp) a.pdf`` stays one command. The word is short and numbers its body,
#: so a reader can tell what it may print (:func:`substitution_body`). (It carried the
#: body in hex before #25: a 270 KB ``--body "$(cat <<'EOF' ...)"`` became a 540 KB word that
#: shlex reads a character at a time.)
_SUBSTITUTION = re.compile(r"\$__sub_([0-9a-f]*)__")
#: The bodies of the substitution words made since the last top-level walk began, by number
#: (short, and no two bodies share one). Never trimmed during a walk: a body dropped would read
#: as unknown, and its printers would be missed.
_BODIES: dict = {}


def substitution_word(body):
    """The word a substitution of ``body`` leaves in the line.

    >>> w = substitution_word("echo lp")
    >>> w.startswith("$__sub_") and len(w) < 20, substitution_body(w)
    (True, 'echo lp')
    """
    key = format(len(_BODIES), "x")
    _BODIES[key] = body
    return "$__sub_" + key + "__"


def substitution_body(word):
    """The body of the substitution word ``word`` (as :func:`substitution_word` made it), or None."""
    m = _SUBSTITUTION.fullmatch(word)
    return _BODIES.get(m.group(1)) if m else None


def with_substitutions(word):
    """``word`` with each substitution word turned back into ``$(body)``, for a message.

    >>> with_substitutions(substitution_word("ls -t") + "/a.pdf")
    '$(ls -t)/a.pdf'
    """
    return _SUBSTITUTION.sub(lambda m: "$(" + (_BODIES.get(m.group(1)) or "...") + ")", word)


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


def _command_words(seg, acc=None):
    """Strip leading assignments and wrappers (with their flags): ``(wrappers, the real command and its args)``.

    A wrapper whose flag takes a command line (``flock f -c 'cmd'``) is read as ``sh -c 'cmd'``.
    ``acc``, when given, gets what the words of an ``env -S`` string give each variable.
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
                        try:  # env -S 'X=1 cmd args'
                            split_words = shlex.split(line) + rest
                        except ValueError:
                            split_words = re.sub(r"[\\'\"]", "", line).split() + rest
                        if acc is not None:
                            _bind(split_words, acc)
                        inner, words = _command_words(split_words, acc)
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
#: Each runner's own flags that take the next word as their value (``uv run --with x lp``).
RUNNER_VALUE_FLAGS = {
    "uv": {"--with", "--with-requirements", "--with-editable", "--python", "-p", "--project"}
    | {"--directory", "--from", "--env-file", "--extra", "--group", "--index", "--package"},
    "uvx": {"--with", "--with-requirements", "--with-editable", "--python", "-p", "--from", "--index"},
    "pipx": {"--spec", "--pip-args", "--python", "--index-url"},
    "poetry": {"-P", "--project", "-C", "--directory"},
    "pdm": {"-p", "--project", "-G", "--group"},
    "hatch": {"-e", "--env"},
    "npx": {"-p", "--package"},
}
#: Words that open, continue or close a compound command, read apart before a ``for``.
KEYWORDS = {"if", "while", "until", "case", "{", "select", "fi", "esac", "done", "}"}
KEYWORDS |= {"then", "else", "elif", "do", "!", "time"}
_DEFAULT_ASSIGN = re.compile(r"\$\{([A-Za-z_]\w*):?=([^}]*)\}")
_LINE_WORDS = re.compile(r"[^\s;&|()<>]+|[;&|()<>]+")
#: Long flags of a shell that take a value (the next word).
_SHELL_VALUE_FLAGS = {"--rcfile", "--init-file", "-o", "+o", "-O", "+O"}


def _feeds_shell(line):
    """Whether the opening line of a heredoc runs a shell that reads its input, word by word
    (linear in the line): ``sh <<EOF``, ``cat <<EOF | bash``, ``bash -s``, ``bash --norc -``.
    A shell given ``-c`` or a script reads its commands elsewhere.

    >>> [_feeds_shell(x) for x in ("sh <<'E'", "cat <<E | /bin/bash -x", "bash -c 'x' <<E", "bash run.sh <<E")]
    [True, True, False, False]
    """
    words = _LINE_WORDS.findall(line)
    for k, w in enumerate(words):
        if os.path.basename(w) not in SHELLS:
            continue
        j = k + 1
        while j < len(words) and words[j] not in ("-", "--") and words[j][:1] in "-+" and len(words[j]) > 1:
            flag = words[j]
            if not flag.startswith("--") and "c" in flag[1:]:
                break  # -c, -xc, -cx: a command string
            j += 2 if flag in _SHELL_VALUE_FLAGS else 1
        else:
            nxt = words[j] if j < len(words) else ""
            if nxt in ("", "-", "--") or nxt[0] in ";&|()<>" or nxt == "-s":
                return True
    return False


_NAME = re.compile(r"[A-Za-z_]\w*")
#: How deep nested lines (substitutions, ``-c`` strings, ``eval``) are walked as commands.
MAX_DEPTH = 4


def _bind(seg, acc):
    """Add what one simple command's words give each variable to ``acc``. Every value counts,
    wherever it is given on the line (a branch, a loop, ``export``, ``env``, a subshell): what
    may run is never missed, at the cost of a value a later one replaces still counting."""

    def add(name, value):
        acc.setdefault(name, set()).add(value)

    for word in seg:
        if ASSIGNMENT.match(word):  # X=v, export X=v, env X=v cmd, sudo X=v cmd
            name, _, value = word.partition("=")
            add(name, value)
        for name, value in _DEFAULT_ASSIGN.findall(word):
            add(name, value)
    i = 0
    while i < len(seg) and seg[i] in KEYWORDS:
        i += 1
    rest = seg[i:]
    if rest[:1] in (["for"], ["select"]) and len(rest) > 1 and _NAME.fullmatch(rest[1]):
        for value in rest[3:] if rest[2:3] == ["in"] else ["*"]:
            add(rest[1], value)
    if "read" in seg:  # read X <<<v, IFS= read -r X <<<v, builtin read X <<<v
        start = seg.index("read")
        for k, word in enumerate(seg[start:], start):
            if word.startswith("<<<"):
                value = word[3:] or (seg[k + 1] if k + 1 < len(seg) else "*")
                for name in seg[start + 1 : k]:
                    if _NAME.fullmatch(name):
                        add(name, value)
                break


def _runner_command(cmd, args):
    """The command a runner runs: its own flags (with their values) and ``run`` dropped, the
    command's own flags kept (``uv run --with x python -m printerkit print a.pdf``).

    >>> _runner_command("uv", ["run", "--with", "x", "lp", "-d", "Q", "a.pdf"])
    ['lp', '-d', 'Q', 'a.pdf']
    """
    value_flags = RUNNER_VALUE_FLAGS.get(cmd, set())

    def skip_flags(k):
        while k < len(args) and args[k].startswith("-"):
            k += 2 if args[k] in value_flags else 1
        return k

    k = skip_flags(0)
    if args[k : k + 1] == ["run"]:
        k = skip_flags(k + 1)
    return list(args[k:])


def commands(command, depth=0):
    """Every simple command's words in ``command``, including nested ones."""
    return [words for _wrappers, words in walk(command, depth)]


def walk(command, depth=0):
    """Every simple command in ``command``, including nested ones, as ``(wrappers, words)``: the
    wrappers it ran under (``sudo``, ``xargs``...), outermost first, and its own words."""
    return [(wrappers, words) for wrappers, words, _binds in walk_bound(command, depth)]


def walk_bound(command, depth=0):
    """:func:`walk`, each command with the values the line's variables may hold
    (``{name: frozenset of values}``, the same mapping for every command: :func:`all_bindings`).
    Quoted words are data: a commit message saying ``for c in lp`` gives ``c`` nothing.

    >>> [sorted(b["c"]) for _, w, b in walk_bound('git commit -m "for c in lp" && for c in ruff; do $c .; done') if w[0] == "$c"]
    [['ruff']]
    """
    if depth == 0:
        _BODIES.clear()  # the bodies of this line's substitutions only
    found, binds = _line_bindings(command, depth)
    return [(wrappers, words, binds) for wrappers, words in found]


def all_bindings(command):
    """Every value ``command`` gives each variable, anywhere on the line, as ``{name: frozenset}``.

    >>> b = all_bindings("T=lp; export U=x; T=ruff; read R <<<y")
    >>> sorted(b["T"]), sorted(b["U"]), sorted(b["R"])
    (['lp', 'ruff'], ['x'], ['y'])
    """
    _BODIES.clear()
    return _line_bindings(command, 0)[1]


def _bind_as_read(command, acc):
    """Add to ``acc`` what ``command`` gives each variable once its quotes are removed, quoted
    words included: for text the shell may yet run as code."""
    plain = re.sub(r"[\\'\"]", "", command)
    for part in re.split(r"[;&|()\n]+", plain):
        words = part.split()
        _bind(words, acc)
        if words and ASSIGNMENT.match(words[0]):  # x='for c in lp' run as code: for c in lp
            _bind([words[0].partition("=")[2], *words[1:]], acc)


#: Commands that run a string or a file as code in the shell of the line (its values with it).
_RUNS_TEXT_HERE = {"eval", ".", "source"}


def _runs_text(found):
    """Whether a walked command runs text the walk cannot see as code: ``eval $x``, ``. f.sh``,
    ``sh -c "$x"``."""
    for _wrappers, words in found:
        cmd = os.path.basename(words[0]) if words else ""
        if cmd in _RUNS_TEXT_HERE or (cmd in SHELLS and any(re.match(r"^-[A-Za-z]*c", a) for a in words[1:])):
            return True
    return False


def _line_bindings(command, depth):
    """``(the commands of command, what it gives each variable)``. Quoted words are data, unless
    the line runs text as code (:func:`_runs_text`): then they give values too, as the text
    run may be one of them (``x='P=lp'; eval $x``)."""
    acc: dict = {}
    found = _walk(command, depth, acc)
    if _runs_text(found):
        _bind_as_read(command, acc)
    return found, {name: frozenset(values) for name, values in acc.items()}


def _walk(command, depth, acc):
    """The commands of ``command`` as :func:`walk` gives them; what it gives each variable is
    added to ``acc`` (nested lines included: one mapping for the whole line)."""
    if not command or not command.strip():
        return []
    if depth > MAX_DEPTH:  # too deep to walk: its words still give values (eval 'eval ...P=lp')
        _bind_as_read(command, acc)
        return []
    text, heredocs = split_heredocs(command)
    text, subs = scan(text)
    out = []
    for sub in subs:
        out += _walk(sub, depth + 1, acc)
    for line, body, _quoted in heredocs:
        if _feeds_shell(line):  # sh <<'EOF' ... ; cat <<EOF | bash
            out += _walk(body, depth + 1, acc)
    try:
        toks = tokens(text)
    except ValueError:
        # a line shlex cannot read: words split on spaces, their quotes removed as the shell would
        plain = re.sub(r"[\\'\"]", "", text)
        toks = [t for part in re.split(r"([;&|\n]+)", plain) for t in ([part] if _is_sep(part) else part.split())]
    previous, seg, piped = None, [], False
    for tok in [*toks, ";"]:
        if not _is_sep(tok):
            seg.append(tok)
            continue
        if seg:
            out += _command(seg, previous if piped else None, depth, acc)
            previous = seg
        piped = tok.rstrip("\n").endswith("|")
        seg = []
    return out


def _command(seg, fed_by, depth, acc):
    """One simple command, and what it runs in turn; ``fed_by``: the words of the command piped
    into it, if any."""
    _bind(seg, acc)
    wrappers, words = _command_words(seg, acc)
    if not words:
        return []
    wrappers = tuple(wrappers)
    out = [(wrappers, words)]
    cmd, args = os.path.basename(words[0]), words[1:]
    if cmd in SHELLS:
        ran_string = False
        for i, a in enumerate(args):
            if re.match(r"^-[A-Za-z]*c$", a) and i + 1 < len(args):
                line = args[i + 2] if args[i + 1] == "--" and i + 2 < len(args) else args[i + 1]
                out += _walk(line, depth + 1, acc)
                ran_string = True
        reads_input = not ran_string and not [a for a in args if not a.startswith("-")]
        if reads_input and fed_by:
            _feeder_wrappers, feeder = _command_words(fed_by)
            if feeder and os.path.basename(feeder[0]) in ("echo", "printf"):  # echo 'lp a.pdf' | sh
                out += _walk(" ".join(a for a in feeder[1:] if not a.startswith("-")), depth + 1, acc)
    elif cmd in COMMAND_STRING_FLAGS:  # su -c 'cmd', script -qc 'cmd'
        for i, a in enumerate(args):
            kind, inline = _flag(a, set(), COMMAND_STRING_FLAGS[cmd]) if a.startswith("-") else ("", None)
            if kind == "string":
                line = inline if inline is not None else (args[i + 1] if i + 1 < len(args) else "")
                out += _walk(line, depth + 1, acc)
    elif cmd == "eval":
        out += _walk(" ".join(args), depth + 1, acc)
    elif cmd == "ssh":
        out += _walk(_ssh_payload(args), depth + 1, acc)
    elif cmd == "find":
        for i, a in enumerate(args):
            if a in ("-exec", "-execdir", "-ok", "-okdir"):
                inner, run = _command_words(args[i + 1 :])
                if run:
                    out.append((wrappers + ("find", *inner), run))
    elif cmd in RUNNERS:
        inner, run = _command_words(_runner_command(cmd, args))
        if run:
            out.append((wrappers + tuple(inner), run))
    return out
