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

import hashlib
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
#: fills in, so ``$(echo lp) a.pdf`` stays one command. The word is short and names its body by
#: a hash, so a reader can tell what it may print (:func:`substitution_body`). (It carried the
#: body in hex before #25: a 270 KB ``--body "$(cat <<'EOF' ...)"`` became a 540 KB word that
#: shlex reads a character at a time.)
_SUBSTITUTION = re.compile(r"\$__sub_([0-9a-f]*)__")
_SUBSTITUTION_HASH_CHARS = 16
#: The bodies of the substitution words made in this process, by hash; a hook call reads one
#: command line, so this stays small (bounded for a long-lived caller).
_BODIES: dict = {}
MAX_REMEMBERED_BODIES = 4096


def substitution_word(body):
    """The word a substitution of ``body`` leaves in the line.

    >>> w = substitution_word("echo lp")
    >>> w.startswith("$__sub_") and len(w) == len("$__sub___") + 16, substitution_body(w)
    (True, 'echo lp')
    """
    key = hashlib.sha1(body.encode(errors="surrogatepass")).hexdigest()[:_SUBSTITUTION_HASH_CHARS]
    if key not in _BODIES and len(_BODIES) >= MAX_REMEMBERED_BODIES:
        _BODIES.pop(next(iter(_BODIES)))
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
#: A runner's flags that take the next word as their value (``uv run --with x lp``).
RUNNER_VALUE_FLAGS = {"--with", "--with-requirements", "--with-editable", "--python", "-p", "--project"}
RUNNER_VALUE_FLAGS |= {"--directory", "--from", "--env-file", "--extra", "--group", "--index", "--package"}
RUNNER_VALUE_FLAGS |= {"--spec", "--pip-args", "-e", "--env", "--cwd", "--config-file"}
#: Words that open, continue or close a compound command; leading ones are read apart from the
#: simple command they introduce (``then P=lp``, ``do $c a.pdf``).
OPENERS = {"if", "while", "until", "case", "{", "select"}
CLOSERS = {"fi", "esac", "done", "}"}
CONTINUERS = {"then", "else", "elif", "do", "!"}
#: A shell function definition: what it assigns happens whenever it is called, so no assignment
#: on such a line replaces an earlier value.
_FUNCTION = re.compile(r"(?:^|[\s;&|(])(?:function\s+[A-Za-z_][\w-]*|[A-Za-z_][\w-]*\s*\(\s*\))")
_DEFAULT_ASSIGN = re.compile(r"\$\{([A-Za-z_]\w*):?=([^}]*)\}")
#: A line that feeds a heredoc to a shell reading its input: ``sh <<EOF``, ``cat <<EOF | bash``.
_SHELL_READS_INPUT = re.compile(
    r"(?:^|[\s;&|(])(?:/\S*/)?(?:bash|sh|zsh|dash|ksh)(?:\s+-[A-Za-z]*[^c\s-])*\s*(?:$|[<|;&)])"
)


class _Scope:
    """The values each variable may hold at each simple command of one line, in order.

    A ``for X in ...`` gives ``X`` exactly its words inside its body (and adds them after it);
    an assignment made unconditionally, at the top level of a line with no function, replaces
    the variable's values; any other assignment (in a branch, a loop, after ``&&``, before a
    command, in a function's line) adds to them, so what may run is never missed.
    """

    def __init__(self, binds, *, functions=False):
        self.binds = dict(binds)
        self.functions = functions
        self.stack = []  # open compound commands: a word, or ("for", name, before, values)

    def _close(self):
        if not self.stack:
            return
        top = self.stack.pop()
        if isinstance(top, tuple):  # a for loop: after it, its values join what was there
            _kind, name, before, values = top
            self.binds[name] = before | values

    def separator(self, tok):
        for c in tok:
            if c == "(":
                self.stack.append("(")
            elif c == ")" and self.stack and self.stack[-1] == "(":
                self.stack.pop()

    def enter(self, seg, sep):
        """Read one simple command's words (``sep``: the separator before it, None at the start);
        return the values in effect for it."""
        i = 0
        while i < len(seg) and seg[i] in OPENERS | CLOSERS | CONTINUERS:
            w = seg[i]
            if w in OPENERS:
                self.stack.append(w)
            elif w in CLOSERS:
                self._close()
            i += 1
        rest = seg[i:]
        conditional = bool(self.stack) or bool(set(sep or "") - {";", "\n"}) or self.functions
        if rest[:1] in (["for"], ["select"]) and len(rest) > 1 and re.fullmatch(r"[A-Za-z_]\w*", rest[1]):
            name = rest[1]
            values = frozenset(rest[3:]) if rest[2:3] == ["in"] else frozenset({"*"})
            before = self.binds.get(name, frozenset())
            self.stack.append(("for", name, before, values))
            self.binds[name] = values
            return dict(self.binds)
        j = 0
        while j < len(rest) and ASSIGNMENT.match(rest[j]):
            j += 1
        for word in rest[:j]:
            name, _, value = word.partition("=")
            if j == len(rest) and not conditional:
                self.binds[name] = frozenset({value})
            else:
                self.add(name, {value})
        for word in rest:
            for name, value in _DEFAULT_ASSIGN.findall(word):
                self.add(name, {value})
        after = rest[j:]
        if after[:1] == ["read"] and "<<<" in after:
            k = after.index("<<<")
            value = after[k + 1 : k + 2]
            for name in after[1:k]:
                if re.fullmatch(r"[A-Za-z_]\w*", name):
                    self.add(name, set(value) or {"*"})
        return dict(self.binds)

    def add(self, name, values):
        self.binds[name] = self.binds.get(name, frozenset()) | frozenset(values)


def _scoped_segments(text):
    """``[(words, separator before)]`` for the simple commands in ``text`` (comments removed)."""
    try:
        toks = tokens(text)
    except ValueError:
        return [(line.split(), ";") for line in re.split(r"[;&|\n]", text)]
    out, seg, seps = [], [], None
    for tok in toks:
        if _is_sep(tok):
            if seg:
                out.append((seg, seps))
                seg, seps = [], tok
            else:
                seps = (seps or "") + tok
        else:
            seg.append(tok)
    if seg:
        out.append((seg, seps))
    return out


def _runner_command(args):
    """The command a runner runs: its own flags (with their values) and ``run`` dropped, the
    command's own flags kept (``uv run --with x python -m printerkit print a.pdf``).

    >>> _runner_command(["run", "--with", "x", "lp", "-d", "Q", "a.pdf"])
    ['lp', '-d', 'Q', 'a.pdf']
    """

    def skip_flags(k):
        while k < len(args) and args[k].startswith("-"):
            k += 2 if args[k] in RUNNER_VALUE_FLAGS else 1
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


def walk_bound(command, depth=0, binds=None):
    """:func:`walk`, each command with the values its variables may hold where it runs
    (``{name: frozenset of values}``, :class:`_Scope`).

    >>> [sorted(b["c"]) for _, w, b in walk_bound("for c in ruff mypy; do $c .; done") if w[0] == "$c"]
    [['mypy', 'ruff']]
    >>> [sorted(b["T"]) for _, w, b in walk_bound("T=lp; T=ruff; $T check .") if w[0] == "$T"]
    [['ruff']]
    """
    return _walk(command, depth, binds or {})[0]


def all_bindings(command):
    """Every value each variable holds where a command of ``command`` runs, or after it, as
    ``{name: frozenset}`` (a value replaced before any command used it is not one).

    >>> b = all_bindings("T=lp; $T a; T=ruff; U=x; U=y")
    >>> sorted(b["T"]), sorted(b["U"])
    (['lp', 'ruff'], ['y'])
    """
    found, after = _walk(command, 0, {})
    out = dict(after)
    for _wrappers, _words, binds in found:
        for name, values in binds.items():
            out[name] = out.get(name, frozenset()) | values
    return out


def _walk(command, depth, binds):
    """``(the commands, as walk_bound gives them; the values each variable holds after them)``."""
    if not command or not command.strip() or depth > 4:
        return [], binds
    text, heredocs = split_heredocs(command)
    text, subs = scan(text)
    out = []
    nested = {}

    def inner(line, at):
        """Walk a command line run from here; what it assigns may be seen after it (eval, or
        read loosely: added, never replacing)."""
        found, after = _walk(line, depth + 1, at)
        for name, values in after.items():
            nested[name] = nested.get(name, frozenset()) | values
        return found

    for sub in subs:
        out += inner(sub, binds)
    for line, body, _quoted in heredocs:
        if _SHELL_READS_INPUT.search(line):  # sh <<'EOF' ... ; cat <<EOF | bash
            out += inner(body, binds)
    scope = _Scope(binds, functions=bool(_FUNCTION.search(text)))
    previous = None
    for seg, sep in _scoped_segments(text):
        for tok in sep or "":
            scope.separator(tok)
        for name, values in nested.items():
            scope.add(name, values)
        nested.clear()
        here = scope.enter(seg, sep)
        wrappers, words = _command_words(seg)
        if not words:
            previous = None
            continue
        wrappers = tuple(wrappers)
        out.append((wrappers, words, here))
        cmd, args = os.path.basename(words[0]), words[1:]
        if cmd in SHELLS:
            ran_string = False
            for i, a in enumerate(args):
                if re.match(r"^-[A-Za-z]*c$", a) and i + 1 < len(args):
                    line = args[i + 2] if args[i + 1] == "--" and i + 2 < len(args) else args[i + 1]
                    out += inner(line, here)
                    ran_string = True
            reads_input = not ran_string and not [a for a in args if not a.startswith("-")]
            if reads_input and sep and sep.rstrip("\n").endswith("|") and previous:
                p_cmd, p_args = os.path.basename(previous[0]), previous[1:]
                if p_cmd in ("echo", "printf"):  # echo 'lp a.pdf' | sh
                    out += inner(" ".join(a for a in p_args if not a.startswith("-")), here)
        elif cmd in COMMAND_STRING_FLAGS:  # su -c 'cmd', script -qc 'cmd'
            for i, a in enumerate(args):
                kind, inline = _flag(a, set(), COMMAND_STRING_FLAGS[cmd]) if a.startswith("-") else ("", None)
                if kind == "string":
                    line = inline if inline is not None else (args[i + 1] if i + 1 < len(args) else "")
                    out += inner(line, here)
        elif cmd == "eval":
            out += inner(" ".join(args), here)
        elif cmd == "ssh":
            out += inner(_ssh_payload(args), here)
        elif cmd == "find":
            for i, a in enumerate(args):
                if a in ("-exec", "-execdir", "-ok", "-okdir"):
                    inner_wrappers, run = _command_words(args[i + 1 :])
                    if run:
                        out.append((wrappers + ("find", *inner_wrappers), run, here))
        elif cmd in RUNNERS:
            inner_wrappers, run = _command_words(_runner_command(args))
            if run:
                out.append((wrappers + tuple(inner_wrappers), run, here))
        previous = words
    for name, values in nested.items():
        scope.add(name, values)
    return out, scope.binds
