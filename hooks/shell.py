"""Shell reader for the Bash checks: strips heredoc bodies, tokenizes a zsh command line, parses compound
commands, unwraps leading assignments and wrapper programs, and walks the result (`walk`): every simple command with
the directories and variables it may run with, what follows it, and the loops, conditions, branches and subshells
around it. No check splits a command string itself.

Read like the shell does: quoted text, comments and heredoc bodies are data; $(...), `...`, <(...) and ( ... )
hold their own command text. Misses are preferred to false positives: a command this reader cannot parse raises
Unreadable, which the calling check treats as passing.
"""
from __future__ import annotations

from collections.abc import Iterator
import os
import re
from typing import NamedTuple

import hook_io
from vocabulary import SHELLS, WRAPPERS

# A heredoc operator and its delimiter: <<EOF, <<-'END-X', <<\EOF; the caller rules out the here-string <<<.
HEREDOC = re.compile(r"""<<(-?)[ \t]*(?!\d)((?:'[^'\n]*'|"[^"\n]*"|\\.|[^\s;&|<>()'"\\$`])+)""")
IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
PARAMETER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|[0-9@*#?$!-]")
ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\[[^]]*\])?\+?=")
OPERATORS = (";;", ";&", ";|", "&&", "||", "|&", "&|", "&!", ";", "&", "|")
# Words after which `(` opens a subshell; after another word it belongs to a glob, as in `ls (a|b)*`.
BEFORE_COMMAND = {"if", "then", "elif", "else", "while", "until", "do", "in", "time", "!", "{", "always"}
LISTING = {"for", "foreach", "select"}
NO_PARAMETERS = re.compile(r"\(\s*\)")  # of `name()`
CASE_ENDS = {";;", ";&", ";|"}


class Unreadable(Exception):
    pass


class Expansion(str):
    """The "\0" that stands for an expansion in Word.text, with the expansion as written."""
    def __new__(cls, raw: str):
        self = super().__new__(cls, "\0")
        self.raw = raw
        return self


class Word:
    def __init__(self, raw: str, text: str | list[str], subs: list[str],
                 parts: list[tuple[str, str | None]] = (), quoted: bool = False, array: bool = False):
        self.raw = raw      # as written
        self.text = "".join(text)  # quotes removed; each expansion is "\0"
        # quotes removed, expansions as written: `"$A/b"` is $A/b
        self.plain = "".join([getattr(piece, "raw", piece) for piece in text]) if "\0" in self.text else self.text
        self.pieces = text if "\0" in self.text else [self.text]  # an Expansion each, or literal text
        self.subs = subs    # bodies of $(...), `...`, <(...)
        self.parts = list(parts)  # ("lit", None), ("param", name) or ("other", None), unquoted ones only
        self.quoted = quoted      # any quote, escape or $'...' in this word
        self.array = array        # name=( ... )

    @property
    def literal(self) -> str | None:
        return None if "\0" in self.text else self.text

    @property
    def param(self) -> str | None:
        """The name when the whole word is one unquoted $name or ${name}."""
        if len(self.parts) == 1 and self.parts[0][0] == "param" and not self.quoted:
            return self.parts[0][1]
        return None


def arithmetic_end(s: str, i: int) -> int | None:
    """Index just past the `$(( ... ))` or `(( ... ))` at i, or None when it is a subshell in a subshell."""
    try:
        end = closing(s, s.index("((", i) + 2, "(", ")")
    except Unreadable:
        return None
    return end + 1 if s[end:end + 1] == ")" else None


def strip_heredocs(command: str) -> str:
    """The command without heredoc bodies: their text is data for the receiving command, not shell.

    Only an unquoted, uncommented `<<` starts a heredoc, so `echo "<<EOF"` cannot hide the lines after it; inside
    `"$( ... )"` the text is unquoted again, as in `git commit -m "$(cat <<'EOF' ...)"`."""
    out: list[str] = []
    pending: list[tuple[bool, str]] = []
    stack: list[str] = []  # open contexts: ' and " quote, $( and ( do not
    i, n = 0, len(command)
    while i < n:
        c = command[i]
        context = stack[-1] if stack else ""
        if context == "'":
            if c == "'":
                stack.pop()
            out.append(c)
            i += 1
        elif c == "\\":
            out.append(command[i:i + 2])
            i += 2
        elif command.startswith("$((" if context == '"' else ("$((", "(("), i) and (end := arithmetic_end(command, i)):
            out.append(command[i:end])  # its << is a shift
            i = end
        elif command.startswith("$(", i) and context in ('"', "", "$(", "("):
            stack.append("$(")
            out.append("$(")
            i += 2
        elif context == '"':
            if c == '"':
                stack.pop()
            out.append(c)
            i += 1
        elif c in "'\"(":
            stack.append(c)
            out.append(c)
            i += 1
        elif c == ")":
            if stack:
                stack.pop()
            out.append(c)
            i += 1
        elif c == "#" and (i == 0 or command[i - 1] in " \t\n;&|("):
            end = command.find("\n", i)
            end = n if end < 0 else end
            out.append(command[i:end])
            i = end
        elif command.startswith("<<", i) and not command.startswith("<<<", i) and command[i - 1:i] != "<" \
                and (match := HEREDOC.match(command, i)):
            pending.append((match.group(1) == "-", re.sub(r"""\\(.)|['"]""", r"\1", match.group(2))))
            out.append(match.group(0))
            i = match.end()
        elif c == "\n" and pending:
            out.append(c)
            i += 1
            while pending and i < n:  # skip each body through its delimiter line
                end = command.find("\n", i)
                line = command[i:n if end < 0 else end]
                i = n if end < 0 else end + 1
                dash, tag = pending[0]
                if (line.lstrip("\t") if dash else line) == tag:
                    pending.pop(0)
        else:
            out.append(c)
            i += 1
    return "".join(out)


# ---- tokens ---------------------------------------------------------------------------------------------------

def closing(s: str, i: int, opener: str, close: str, apostrophes: bool = False) -> int:
    """Index just past the `close` that ends a construct whose body starts at i (quotes and nesting respected);
    `apostrophes`: a single quote is text."""
    depth = 1
    while i < len(s):
        c = s[i]
        if c == "\\":
            i += 2
            continue
        if c == "'" and not apostrophes:
            i = single(s, i)
            continue
        if c == '"':
            i = double(s, i, [], [])
            continue
        if c == "`":
            i = backtick(s, i, [])
            continue
        if c == opener:
            depth += 1
        elif c == close:
            depth -= 1
            if depth == 0:
                return i + 1
        i += 1
    raise Unreadable


def single(s: str, i: int) -> int:
    end = s.find("'", i + 1)
    if end < 0:
        raise Unreadable
    return end + 1


def backtick(s: str, i: int, subs: list[str]) -> int:
    j = i + 1
    while j < len(s) and s[j] != "`":
        j += 2 if s[j] == "\\" else 1
    if j >= len(s):
        raise Unreadable
    subs.append(s[i + 1:j])
    return j + 1


def inner_subs(body: str, subs: list[str], apostrophes: bool) -> None:
    """Add the $(...) and `...` bodies in the body of a ${...} or $((...)) to `subs`."""
    i = 0
    while i < len(body):
        if body[i] == "\\":
            i += 2
        elif body[i] == "'" and not apostrophes:
            i = single(body, i)
        elif body[i] == '"':
            i = double(body, i, [], subs)
        elif body[i] == "`":
            i = backtick(body, i, subs)
        elif body[i] == "$":
            i = dollar(body, i, [], subs)
        else:
            i += 1


def dollar(s: str, i: int, text: list[str], subs: list[str],
           parts: list[tuple[str, str | None]] | None = None) -> int:
    if s.startswith("$((", i):
        end = closing(s, i + 3, "(", ")") + 1
        inner_subs(s[i + 3:end - 2], subs, True)
        text.append(Expansion(s[i:end]))
        if parts is not None:
            parts.append(("other", None))
        return end
    if s.startswith("$(", i):
        end = closing(s, i + 2, "(", ")")
        subs.append(s[i + 2:end - 1])
        text.append(Expansion(s[i:end]))
        if parts is not None:
            parts.append(("other", None))
        return end
    if s.startswith("${", i):
        quoted = parts is None  # inside "..." an apostrophe is only text
        end = closing(s, i + 2, "{", "}", quoted)
        inner_subs(s[i + 2:end - 1], subs, quoted)
        text.append(Expansion(s[i:end]))
        if parts is not None:
            body = s[i + 2:end - 1]
            parts.append(("param", body) if IDENTIFIER.match(body) else ("other", None))
        return end
    if s.startswith("$'", i):
        j = i + 2
        while j < len(s) and s[j] != "'":
            j += 2 if s[j] == "\\" else 1
        if j >= len(s):
            raise Unreadable
        text.append(s[i + 2:j])
        if parts is not None:
            parts.append(("other", None))
        return j + 1
    match = PARAMETER.match(s, i + 1)
    if match:
        text.append(Expansion(s[i:match.end()]))
        if parts is not None:
            name = match.group(0)
            parts.append(("param", name) if IDENTIFIER.match(name) else ("other", None))
        return match.end()
    text.append("$")
    if parts is not None:
        parts.append(("lit", None))
    return i + 1


def double(s: str, i: int, text: list[str], subs: list[str]) -> int:
    j = i + 1
    while j < len(s):
        c = s[j]
        if c == '"':
            return j + 1
        if c == "\\" and j + 1 < len(s):  # inside "..." a backslash is itself unless it escapes one of these
            text.append({"\n": ""}.get(s[j + 1], s[j + 1]) if s[j + 1] in '$`"\\\n' else s[j:j + 2])
            j += 2
        elif c == "$":
            j = dollar(s, j, text, subs)
        elif c == "`":
            end = backtick(s, j, subs)
            text.append(Expansion(s[j:end]))
            j = end
        else:
            text.append(c)
            j += 1
    raise Unreadable


def tokens(s: str) -> list:
    """Words, ("op", text) and ("redirect", text) of a zsh command line; a newline is the op "\\n"."""
    result: list = []
    start, text, subs, parts, quoted, array = None, [], [], [], False, False

    def end_word(i):
        nonlocal start, text, subs, parts, quoted, array
        if start is not None:
            result.append(Word(s[start:i], text, subs, parts, quoted, array))
        start, text, subs, parts, quoted, array = None, [], [], [], False, False

    i = 0
    while i < len(s):
        c = s[i]
        at_start = start is None
        if c in " \t":
            end_word(i)
            i += 1
        elif c == "\n":
            end_word(i)
            result.append(("op", "\n"))
            i += 1
        elif c == "\\":
            if s[i + 1:i + 2] == "\n":
                end_word(i)
            else:
                start = i if at_start else start
                text.append(s[i + 1:i + 2])
                quoted = True
            i += 2
        elif c == "#" and at_start:
            end = s.find("\n", i)
            i = len(s) if end < 0 else end
        elif at_start and (s.startswith("[[ ", i) or s.startswith("[[\t", i)):
            inner: list[str] = []
            end = test_end(s, i + 2, inner)
            result.append(Word(s[i:end], "[[", inner))
            i = end
        elif at_start and s.startswith("((", i):
            end = closing(s, i + 2, "(", ")")
            if s[end:end + 1] != ")":
                raise Unreadable
            result.append(Word(s[i:end + 1], "((", []))
            i = end + 1
        elif c == "'":
            start = i if at_start else start
            end = single(s, i)
            text.append(s[i + 1:end - 1])
            quoted = True
            i = end
        elif c == '"':
            start = i if at_start else start
            quoted = True
            i = double(s, i, text, subs)
        elif c == "`":
            start = i if at_start else start
            end = backtick(s, i, subs)
            text.append(Expansion(s[i:end]))
            i = end
            parts.append(("other", None))
        elif c == "$":
            start = i if at_start else start
            if s.startswith("$'", i):
                quoted = True
            i = dollar(s, i, text, subs, parts)
        elif c in "<>" and s[i + 1:i + 2] == "(":
            start = i if at_start else start
            end = closing(s, i + 2, "(", ")")
            subs.append(s[i + 2:end - 1])
            text.append(Expansion(s[i:end]))
            parts.append(("other", None))
            i = end
        elif c in "<>" or (c == "&" and s[i + 1:i + 2] == ">"):
            if start is not None and not quoted and "".join(text).isdigit():
                start, text, subs, parts, quoted, array = None, [], [], [], False, False  # the fd number of 2>&1
            end_word(i)
            j = i + 1
            while j < len(s) and s[j] in "<>&|-" and j - i < 3:
                j += 1
            result.append(("redirect", s[i:j]))
            i = j
        elif c in ";&|":
            end_word(i)
            op = next(o for o in OPERATORS if s.startswith(o, i))
            result.append(("op", "&" if op in ("&|", "&!") else op))
            i += len(op)
        elif c == "(" and start is not None and "".join(text).endswith("="):
            end = closing(s, i + 1, "(", ")")  # name=( ... ): an array assignment
            if text == ["="]:  # zsh =( ... ): the output of a command as a file
                subs.append(s[i + 1:end - 1])
            else:
                for inner in tokens(s[i + 1:end - 1]):
                    if isinstance(inner, Word):
                        subs.extend(inner.subs)
                array = True
            text.append(Expansion(s[i:end]))
            i = end
        elif c == "(" and in_glob(result, None if at_start else "".join(text)) and not NO_PARAMETERS.match(s, i):
            start = i if at_start else start
            end = closing(s, i + 1, "(", ")")  # *(/), (a|b)*
            text.append(s[i:end])
            i = end
        elif c in "()":
            end_word(i)
            result.append(("op", c))
            i += 1
        else:
            start = i if at_start else start
            text.append(c)
            if not parts or parts[-1][0] != "lit":
                parts.append(("lit", None))
            i += 1
    end_word(len(s))
    return result


def in_glob(before: list, word: str | None) -> bool:
    """Whether a `(` is part of an argument: in `word`, which it touches, or at the start of one after `before`."""
    if word is not None:
        return word not in BEFORE_COMMAND
    if not before or not isinstance(before[-1], Word) or before[-1].literal in BEFORE_COMMAND:
        return False
    # `for f (a b)` lists values, and `repeat 2 (...)` runs a subshell.
    return len(before) < 2 or not isinstance(before[-2], Word) or before[-2].literal not in LISTING | {"repeat"}


def test_end(s: str, i: int, subs: list[str]) -> int:
    """Index just past the `]]` that closes the [[ test whose body starts at i; its $(...) bodies go to `subs`."""
    while i < len(s):
        c = s[i]
        if c == "\\":
            i += 2
        elif c == "'":
            i = single(s, i)
        elif c == '"':
            i = double(s, i, [], subs)
        elif c == "$":
            i = dollar(s, i, [], subs)
        elif c == "`":
            i = backtick(s, i, subs)
        elif s.startswith("]]", i) and s[i - 1] in " \t":
            return i + 2
        else:
            i += 1
    raise Unreadable


# ---- syntax ---------------------------------------------------------------------------------------------------
# A list is [(and_or, separator)]; an and_or is [(pipeline, op)] with op "&&", "||" or None for the last; a
# pipeline is a Pipeline of commands; a command is ("simple", [Word]), ("group", list), ("subshell", list),
# ("if", [(condition, body)], else_body), ("loop", condition, body), ("case", [body], whether an arm always runs) or ("function", body).

class Pipeline(list):
    negated = False  # after `!`


class Parser:
    def __init__(self, items: list):
        self.items = items
        self.braces = 0  # open { ... }, which zsh closes at a `}` anywhere
        self.at = 0

    def peek(self):
        return self.items[self.at] if self.at < len(self.items) else None

    def word(self, value=None) -> bool:
        item = self.peek()
        return isinstance(item, Word) and (value is None or item.literal == value)

    def op(self, *values) -> bool:
        item = self.peek()
        return isinstance(item, tuple) and item[0] == "op" and item[1] in values

    def take(self):
        item = self.peek()
        if item is None:
            raise Unreadable
        self.at += 1
        return item

    def expect_word(self, value: str):
        if not self.word(value):
            raise Unreadable
        self.at += 1

    def expect_op(self, value: str):
        if not self.op(value):
            raise Unreadable
        self.at += 1

    def skip_separators(self):
        while self.op(";", "\n"):
            self.at += 1

    def stopped(self, words, ops) -> bool:
        item = self.peek()
        if item is None:
            return True
        if isinstance(item, Word):
            return item.literal in words
        return item[0] == "op" and item[1] in ops

    def parse_list(self, words=frozenset(), ops=frozenset(), braced=False) -> list:
        """`braced`: a condition, after which zsh takes `{ ... }` in place of then or do."""
        result = []
        while True:
            self.skip_separators()
            if self.stopped(words, ops):
                return result
            and_or = self.parse_and_or()
            separator = None
            if self.op(";", "\n", "&"):
                separator = self.take()[1]
            elif braced and self.word("{"):
                return [*result, (and_or, None)]
            elif not self.stopped(words, ops):
                raise Unreadable
            result.append((and_or, separator))

    def parse_and_or(self) -> list:
        result = []
        while True:
            pipeline = self.parse_pipeline()
            if self.op("&&", "||"):
                op = self.take()[1]
                while self.op("\n"):
                    self.at += 1
                result.append((pipeline, op))
            else:
                result.append((pipeline, None))
                return result

    def parse_pipeline(self) -> list:
        negated = self.word("!")
        if negated:
            self.at += 1
        if self.word("time") and self.at + 1 < len(self.items) and (
                (after := self.items[self.at + 1]) == ("op", "(") or isinstance(after, Word) and after.literal == "{"):
            self.at += 1  # `time ( ... )` times a compound command; before a simple command it is a wrapper
        result = Pipeline([self.parse_command()])
        result.negated = negated
        while self.op("|", "|&"):
            self.at += 1
            while self.op("\n"):
                self.at += 1
            result.append(self.parse_command())
        return result

    def redirections(self):
        while isinstance(self.peek(), tuple) and self.peek()[0] == "redirect":
            self.at += 1
            if isinstance(self.peek(), Word):
                self.at += 1

    def parse_command(self):
        item = self.peek()
        if item is None:
            raise Unreadable
        if self.op("(") and self.items[self.at + 1:self.at + 2] == [("op", ")")]:  # zsh () { ... } arguments
            self.at += 2
            command = ("function", self.parse_function_body())
            while self.word() and not self.word("}"):
                self.at += 1
        elif self.op("("):
            self.at += 1
            body = self.parse_list(ops={")"})
            self.expect_op(")")
            command = ("subshell", body)
        elif self.word("{"):
            body = self.parse_brace()
            if self.word("always"):
                self.at += 1
                body = [*body, *self.parse_brace()]
            command = ("group", body)
        elif self.word("if"):
            command = self.parse_if()
        elif self.word("while") or self.word("until"):
            self.at += 1
            condition = self.parse_list(words={"do"}, braced=True)
            command = ("loop", condition, self.parse_loop_body())
        elif self.word() and item.literal in LISTING:
            command = self.parse_for()
        elif self.word("repeat"):
            self.at += 2
            command = ("loop", [], self.parse_loop_body())
        elif self.word("case"):
            command = self.parse_case()
        elif self.word("function"):
            self.at += 2
            if self.op("("):
                self.at += 1
                self.expect_op(")")
            command = ("function", self.parse_function_body())
        elif isinstance(item, Word) and self.at + 2 < len(self.items) and self.items[self.at + 1] == ("op", "(") \
                and self.items[self.at + 2] == ("op", ")"):
            self.at += 3
            command = ("function", self.parse_function_body())
        else:
            return self.parse_simple()
        self.redirections()
        return command

    def parse_brace(self) -> list:
        self.expect_word("{")
        self.braces += 1
        body = self.parse_list(words={"}"})
        self.braces -= 1
        self.expect_word("}")
        return body

    def parse_function_body(self) -> list:
        self.skip_separators()
        command = self.parse_command()
        return [([(Pipeline([command]), None)], None)]

    def parse_if(self):
        self.expect_word("if")
        clauses, otherwise = [], None
        while True:
            condition = self.parse_list(words={"then"}, braced=True)
            if braced := self.word("{"):
                clauses.append((condition, self.parse_brace()))
            else:
                self.expect_word("then")
                clauses.append((condition, self.parse_list(words={"elif", "else", "fi"})))
            if self.word("elif"):
                self.at += 1
                continue
            if self.word("else"):
                self.at += 1
                otherwise = self.parse_brace() if braced else self.parse_list(words={"fi"})
            if not braced:
                self.expect_word("fi")
            return ("if", clauses, otherwise)

    def parse_for(self):
        header = [self.take()]
        complete = False
        while not complete:
            if self.op("("):  # zsh: for x (a b)
                self.at += 1
                while not self.op(")"):
                    inner = self.take()
                    if isinstance(inner, Word):
                        header.append(inner)
                self.at += 1
                complete = not any(word.literal == "in" for word in header)
            elif self.word() and not self.word("do") and not self.word("{"):
                header.append(self.take())
                complete = header[-1].text == "(("
            else:
                break
        self.skip_separators()
        if header[0].literal == "foreach" and not self.word("do") and not self.word("{"):
            body = self.parse_list(words={"end"})
            self.expect_word("end")
        else:
            body = self.parse_loop_body()
        return ("loop", [], body, header)

    def parse_loop_body(self) -> list:
        """do ... done, or what zsh takes in its place: { ... } or one command."""
        self.skip_separators()
        if self.word("{"):
            return self.parse_brace()
        if not self.word("do"):
            return [(self.parse_and_or(), None)]
        self.at += 1
        body = self.parse_list(words={"done"})
        self.expect_word("done")
        return body

    def parse_case(self):
        self.at += 1
        self.take()
        self.skip_separators()
        self.expect_word("in")
        bodies, always = [], False
        while True:
            self.skip_separators()
            if self.word("esac"):
                self.at += 1
                return ("case", bodies, always)
            if self.op("("):
                self.at += 1
            start = self.at
            while not self.op(")"):
                self.take()
            always = always or any(isinstance(item, Word) and item.raw == "*" for item in self.items[start:self.at])
            self.at += 1
            bodies.append(self.parse_list(words={"esac"}, ops=CASE_ENDS))
            if self.op(*CASE_ENDS):
                self.at += 1

    def parse_simple(self):
        words, redirected = [], False
        while True:
            item = self.peek()
            if isinstance(item, Word):
                if words and (self.braces and item.raw == "}" or words[0].text in ("[[", "((") and item.raw == "{"):
                    break
                words.append(item)
                self.at += 1
            elif isinstance(item, tuple) and item[0] == "redirect":
                self.redirections()
                redirected = True
            else:
                break
        if not words and not redirected:
            raise Unreadable
        return ("simple", words)


def parse(command: str) -> list:
    parser = Parser(tokens(command))
    result = parser.parse_list()
    if parser.peek() is not None:
        raise Unreadable
    return result


def read(command: str) -> list:
    """Parse `command` after stripping heredoc bodies; raises Unreadable when it cannot be read."""
    return parse(strip_heredocs(command))


# ---- meaning --------------------------------------------------------------------------------------------------

# Options of the wrappers that take the next word as their value.
WRAPPER_VALUES = {
    "env": {"-u", "--unset", "-C", "--chdir", "-P"},
    "sudo": {"-u", "--user", "-g", "--group", "-h", "--host", "-p", "--prompt", "-C", "-D", "--chdir", "-R", "-T",
             "-U"},
    "nice": {"-n", "--adjustment"},
    "exec": {"-a"},
}


def unwrapped(words: list[Word]) -> tuple[list[Word], list[str], list[Word]]:
    """A simple command as (its assignment words, its wrappers' names, the command's own words)."""
    assignments: list[Word] = []
    wrappers: list[str] = []
    index = 0
    while index < len(words) and ASSIGNMENT.match(words[index].raw):
        assignments.append(words[index])
        index += 1
    while index < len(words) and (words[index].literal or "").rsplit("/", 1)[-1] in WRAPPERS:
        wrapper_at = index
        wrapper = (words[index].literal or "").rsplit("/", 1)[-1]
        wrappers.append(wrapper)
        index += 1
        while index < len(words):
            option = words[index].literal or ""
            if ASSIGNMENT.match(words[index].raw):
                assignments.append(words[index])
                index += 1
            elif option == "--":
                index += 1
                break
            elif wrapper == "env" and option in ("--help", "--version"):
                return assignments, wrappers, []  # display, not execution
            elif (wrapper == "env" and option in ("-S", "--split-string")) or (
                    wrapper in ("command", "builtin") and option in ("-v", "-V")):
                # Don't execute the named words; the wrapper's own failure can still gate a later mutation.
                return assignments, wrappers, words[wrapper_at:]
            elif option in WRAPPER_VALUES.get(wrapper, ()):
                index += 2
            elif option.startswith("-"):
                index += 1
            else:
                break
    return assignments, wrappers, words[index:]


def unwrap(words: list[Word]) -> list[Word]:
    """The command's own words: without leading assignments and wrappers such as env and nohup."""
    return unwrapped(words)[2]


def show(words: list[Word]) -> str:
    text = " ".join(w.raw for w in words)
    return text if len(text) <= 80 else text[:77] + "..."


def program(word: Word) -> str:
    """The word as a path, with "$" for expansions: `$I/tools/lane` reads as `$/tools/lane`."""
    return word.text.replace("\0", "$")


# ---- AST walker -----------------------------------------------------------------------------------------------

SHELL_LONG_VALUE_OPTIONS = frozenset({
    "-rcfile", "--rcfile", "-init-file", "--init-file", "--emulate", "-emulate",
})
SHELL_LONG_FLAG_OPTIONS = frozenset({
    "-norc", "-noprofile", "-posix", "-restricted", "-debugger", "-login", "-interactive",
    "-verbose", "-noediting", "-version", "-help", "-dump-strings", "-dump-po-strings", "-rpm-requires",
})


def shell_script(words: list[Word]) -> str | None:
    """The inline script of `sh|bash|zsh ... -c [--] SCRIPT`, its expansions as written, or None.

    Distinguishes real `-c` / short-option clusters containing `c` (`-lc`, `-ic`, `-ec`, `-c --`) from
    multi-letter single-dash shell options (`-norc`, `-rcfile <file>`, `-init-file <file>`, `-noprofile`,
    `-posix`, `-restricted`, `-debugger`), long value options (`--emulate <sh>`), and option-taking flags
    (`-o`/`+o`/`-O`/`+O <opt>`). Non-literal words before `-c` (`$OPTS`) are stepped over.
    """
    if not words or (words[0].literal or "").rsplit("/", 1)[-1] not in SHELLS:
        return None
    args = words[1:]
    has_c = False
    i = 0
    while i < len(args):
        arg = args[i].literal
        if arg is None:
            if has_c:
                return args[i].plain
            i += 1
            continue
        if arg in SHELL_LONG_VALUE_OPTIONS:
            i += 2
            continue
        if arg in SHELL_LONG_FLAG_OPTIONS:
            i += 1
            continue
        if arg == "--" or arg == "-":
            if has_c and i + 1 < len(args):
                return args[i + 1].plain
            return None
        if arg.startswith("--"):
            i += 1
            continue
        if arg in ("-o", "+o", "-O", "+O"):
            i += 2
            continue
        if re.fullmatch(r"-[A-Za-z]+", arg):
            flags = arg[1:]
            if "c" in flags:
                has_c = True
            i += 2 if ("o" in flags or "O" in flags) else 1
            continue
        if re.fullmatch(r"\+[A-Za-z]+", arg):
            flags = arg[1:]
            i += 2 if ("o" in flags or "O" in flags) else 1
            continue
        return arg if has_c else None
    return None


XARGS_WITH_VALUE = frozenset({"-n", "-I", "-J", "-L", "-P", "-s", "-E", "-R", "-S", "-a", "-d"})
STDIN = "$XARGS"  # stands for the arguments xargs reads from its input


def xargs_command(own: list[Word]) -> list[Word]:
    """The command `xargs ...` runs, with its wrappers: a word it fills from its input holds STDIN, as does one added at the end when no
    -I or -J says where the input goes."""
    index, marker = 1, None
    while index < len(own) and (option := own[index].literal or "").startswith("-"):
        if option[:2] in ("-I", "-J"):
            marker = option[2:] or (own[index + 1].literal if index + 1 < len(own) else None)
        index += 2 if option in XARGS_WITH_VALUE else 1
    command = own[index:]
    if not command:
        return []
    if marker is None:
        return [*command, Word(STDIN, [Expansion(STDIN)], [])]
    return [Word(w.raw, [Expansion(w.plain.replace(marker, STDIN))], w.subs) if marker and marker in w.plain else w
            for w in command]


# ---- walker ---------------------------------------------------------------------------------------------------

VARIABLE = re.compile(r"\$(?:\{(\w+)\}|(\w+))")
WORLDS = 500         # ways to reach a command that are followed; past them variables that differ become unknown
VALUE_LIMIT = 4096   # characters of a variable's value that are followed
DECLARING = {"export", "local", "declare", "typeset", "readonly"}
LEAVING = {"exit", "return", "break", "continue"}


def resolve(directory: str | None, path: str) -> str | None:
    """`path` as the shell reaches it from `directory`, or None when an expansion or the directory is unknown."""
    if "$" in path:
        path = re.sub(r"^\$(?:HOME\b|\{HOME\})", lambda _: os.path.expanduser("~"), path)
        if re.match(r"\$\{?TMPDIR\b", path):
            import tempfile
            tmpdir = os.environ.get("TMPDIR") or tempfile.gettempdir()
            path = re.sub(r"^\$(?:TMPDIR\b|\{TMPDIR\})", lambda _: tmpdir, path)
    path = os.path.expanduser(path)
    if "$" in path or "`" in path:
        return None
    if not os.path.isabs(path):
        if directory is None:
            return None
        path = os.path.join(directory, path)
    return os.path.realpath(path)


class World(NamedTuple):
    """One way to reach a command: a loop gives one per value, a branch one per outcome, so a directory and the
    variables that led to it stay together."""
    directory: str | None      # None: unknown
    variables: dict[str, str]  # what assignments and loops gave them; a $(...) stays in the value as written
    pipefail: bool = False

    def replaced(self, text: Word | str, value) -> str:
        """`text` with VARIABLE replaced by `value`; in a Word a `$` that quotes keep from expanding stays."""
        if not self.variables:
            return text if isinstance(text, str) else text.plain
        if isinstance(text, str):
            return VARIABLE.sub(value, text)
        return "".join([VARIABLE.sub(value, piece.raw) if isinstance(piece, Expansion) else piece
                        for piece in text.pieces])

    def trace(self, text: Word | str) -> str:
        """`text` with every variable set in the command replaced, also by a $(...) nobody can know the output of."""
        return self.replaced(text, lambda m: self.variables.get(m.group(1) or m.group(2), m.group(0)))

    def expand(self, text: Word | str) -> str:
        """`text` with the variables whose value is known replaced; the others stay as written."""
        def value(match):
            known = self.variables.get(match.group(1) or match.group(2))
            return match.group(0) if known is None or "$" in known or "`" in known else known
        return self.replaced(text, value)

    def assign(self, name: str, value: str | None) -> World:
        variables = {**self.variables}
        if value is None or len(value) > VALUE_LIMIT:
            variables.pop(name, None)
        else:
            variables[name] = value
        return self._replace(variables=variables)


class Place(NamedTuple):
    """Where a command stands in the command line."""
    depth: int = 0
    followed: bool = False      # another command runs after it: next in its list or around it
    into: tuple | None = None   # the command that reads its output through a pipe
    condition: bool = False     # in the condition of an if, while or until
    loop: bool = False          # in a loop's condition or body


class Step(NamedTuple):
    """A simple command and its context."""
    words: list[Word]        # all of it
    wrappers: list[str]      # env, nohup, ... around it
    own: list[Word]          # the command itself, never empty
    worlds: list[World]      # never empty
    place: Place
    pipeline: list           # the parsed commands of its pipeline
    at: int                  # its position there
    argv: list[Word]         # what runs in the end: its own words, or the command that xargs starts

    @property
    def reader(self) -> list[Word]:
        """The own words of the simple command its output is piped into, or []."""
        return unwrap(self.place.into[1]) if self.place.into and self.place.into[0] == "simple" else []

    @property
    def writer(self) -> list[Word]:
        """The words of the simple command piped into it, or []."""
        return self.pipeline[self.at - 1][1] if self.at and self.pipeline[self.at - 1][0] == "simple" else []


def program_name(words: list[Word]) -> str:
    return words[0].plain.rsplit("/", 1)[-1] if words else ""


def distinct(worlds: list[World]) -> list[World]:
    if len(worlds) < 2:
        return worlds
    return list({(w.directory, w.pipefail, *w.variables.items()): w for w in worlds}.values())


def leaves(body: list) -> bool:
    """Whether a branch ends in exit, return, break or continue, so nothing after the compound runs from it."""
    if not body:
        return False
    *earlier, (last, _) = body[-1][0]
    if len(last) != 1 or not all(op == "&&" and all(prints(command) for command in pipeline)
                                 for pipeline, op in earlier):
        return False
    kind, content, *_ = last[0]
    return leaves(content) if kind == "group" else kind == "simple" and program_name(unwrap(content)) in LEAVING


def prints(command: tuple) -> bool:
    """Whether a command only prints, so what `&&` puts after it runs."""
    return command[0] == "simple" and program_name(unwrap(command[1])) in {"echo", "printf", "print", ":", "true"}


class Walker:
    def __init__(self, worlds: list[World], recurse_shells: bool, recurse_eval: bool, max_depth: int,
                 check: str | None):
        self.worlds = worlds
        self.recurse_shells, self.recurse_eval, self.max_depth = recurse_shells, recurse_eval, max_depth
        self.check = check
        self.outcomes = worlds, worlds
        self.capped = False

    def bounded(self, worlds: list[World]) -> list[World]:
        """`worlds` without doubles and at most WORLDS of them: past that, one per directory, in which a variable
        whose value differs is unknown. More directories than that cannot be followed at all."""
        worlds = distinct(worlds)
        if len(worlds) <= WORLDS:
            return worlds
        self.cap()
        merged: dict[tuple, dict[str, str]] = {}
        for directory, variables, pipefail in worlds:
            known = merged.setdefault((directory, pipefail), variables)
            merged[directory, pipefail] = {name: value for name, value in known.items() if variables.get(name) == value}
        if len(merged) > WORLDS:
            raise Unreadable
        return [World(directory, variables, pipefail) for (directory, pipefail), variables in merged.items()]

    def cap(self):
        if self.check and not self.capped:
            hook_io.log("guard.log", f"{self.check} more than {WORLDS} ways through a command: variables that differ "
                                     "between them are taken as unknown")
        self.capped = True

    def walk(self, lst: list, place: Place) -> Iterator[Step]:
        """The steps of a list. It goes on as if each `cd` worked, except where a `||` handles its failure;
        `self.outcomes` tells the worlds in which its last and-or list succeeds from those in which it fails, for a
        condition."""
        outcomes = self.worlds, self.worlds
        for at, (and_or, _) in enumerate(lst):
            before_op = None
            for pipeline, op in and_or:
                if before_op == "||":  # runs only where what comes before it failed
                    self.worlds = self.bounded(outcomes[1])
                start = self.worlds
                last = op is None and at + 1 == len(lst)
                here = place if last else place._replace(followed=True, into=None)
                for stage, command in enumerate(pipeline):
                    before = self.worlds
                    into = pipeline[stage + 1] if stage + 1 < len(pipeline) else here.into
                    yield from self.command(command, here._replace(into=into), pipeline, stage)
                    if len(pipeline) > 1:  # each stage is a subshell
                        self.worlds = before
                done = self.worlds
                kind = pipeline[0][0] if len(pipeline) == 1 else None
                if kind == "simple" and done is not start and program_name(unwrap(pipeline[0][1])) == "cd":
                    result = done, start
                else:
                    result = self.outcomes if kind == "group" else (done, done)
                succeeds, fails = reversed(result) if pipeline.negated else result
                if before_op == "&&":
                    fails = [*outcomes[1], *fails]
                elif before_op == "||":
                    succeeds = [*outcomes[0], *succeeds]
                    left = leaves([([(pipeline, None)], None)])  # `cd x || exit`: what follows had the cd work
                    self.worlds = self.bounded(outcomes[0] if left else [*outcomes[0], *self.worlds])
                outcomes, before_op = (succeeds, fails), op
        self.outcomes = outcomes

    def nested(self, text: str, place: Place, script: bool = False,
               decides: bool = False) -> Iterator[Step]:
        """The commands of a $(...) or a script: a shell of its own, whose exit status is judged by itself, unless it
        `decides` that of the command it is in."""
        try:
            parsed = read(text)
        except Unreadable:
            if self.check:
                hook_io.log_unreadable(self.check, text)
            return
        before = self.worlds
        if script:  # a new shell, unlike the subshell of a $(...), starts with its own options
            self.worlds = [world._replace(pipefail=False) for world in before]
        yield from self.walk(parsed, place._replace(depth=place.depth + 1, followed=decides and place.followed,
                                                    into=None))
        self.worlds = before

    def substitutions(self, words: list[Word], place: Place, assigning: bool = False) -> Iterator[Step]:
        """The commands in the substitutions of `words`; the last one's status is that of a command that only
        assigns."""
        if place.depth < self.max_depth:
            subs = [sub for word in words for sub in word.subs]
            for at, sub in enumerate(subs, 1):
                yield from self.nested(sub, place, decides=assigning and at == len(subs))

    def command(self, command: tuple, place: Place, pipeline: list, at: int) -> Iterator[Step]:
        kind = command[0]
        if kind == "simple":
            yield from self.simple(command[1], place, pipeline, at)
        elif kind in ("group", "function"):
            yield from self.walk(command[1], place)
        elif kind == "subshell":
            before = self.worlds
            yield from self.walk(command[1], place)
            self.worlds = before
        elif kind == "if":
            yield from self.branches(command[1], command[2] or [], place)
        elif kind == "case":
            yield from self.branches([([], body) for body in command[1]], [], place, command[2])
        elif kind == "loop":
            yield from self.loop(command, place)

    def branches(self, clauses: list, otherwise: list, place: Place, always: bool = False) -> Iterator[Step]:
        """The branches of an if or case; `always`: one of the clauses runs, whatever `otherwise` holds."""
        place = place._replace(into=None)
        before, ends = self.worlds, []
        for condition, body in clauses if always else [*clauses, ([], otherwise)]:
            yield from self.walk(condition, place._replace(condition=True, followed=True))
            self.worlds, start = map(self.bounded, self.outcomes)
            yield from self.walk(body, place)
            if not leaves(body):
                ends += self.worlds
            self.worlds = start
        self.worlds = self.bounded(ends) or before

    def loop(self, command: tuple, place: Place) -> Iterator[Step]:
        header = command[3] if len(command) > 3 else []
        yield from self.substitutions(header, place)
        before = self.worlds
        inside = place._replace(loop=True, into=None)
        name = header[1].plain if len(header) > 1 and IDENTIFIER.match(header[1].plain) else None
        values = header[2:]
        listed = [word.plain for word in values]
        values = values[1:] if listed[:1] == ["in"] else [] if "in" in listed else values
        if len(values) * len(before) > WORLDS:
            values = []
            self.cap()
        if name and values:
            self.worlds = [world.assign(name, world.trace(value)) for value in values for world in before]
        elif name:
            self.worlds = [world.assign(name, None) for world in before]
        yield from self.walk(command[1], inside._replace(condition=True, followed=True))
        yield from self.walk(command[2], inside)
        if name:  # the last turn is what the rest of the command sees
            last = {world.trace(values[-1]) for world in before} if values else set()
            self.worlds = [w for w in self.worlds if w.variables.get(name) in last] or self.worlds
        else:
            self.worlds = self.bounded([*before, *self.worlds])

    def simple(self, words: list[Word], place: Place, pipeline: list, at: int) -> Iterator[Step]:
        assignments, wrappers, own = unwrapped(words)
        yield from self.substitutions(words, place, assigning=not own and not wrappers)
        if not own:
            if not wrappers:
                self.assign(assignments)
            return
        name = program_name(own)
        if place.depth < self.max_depth:
            script = shell_script(own) if self.recurse_shells and name in SHELLS else None
            if script is not None:
                yield from self.nested(script, place, script=True)
                return
            if self.recurse_eval and name == "eval":
                text = " ".join(w.literal for w in own[1:] if w.literal is not None)
                if text:
                    yield from self.nested(text, place)
                return
        worlds, argv = self.worlds, own
        if name == "xargs":
            _, inner, argv = unwrapped(xargs_command(own))
            wrappers = [*wrappers, *inner]
            source = " | ".join(" ".join(w.raw for w in c[1]) if c[0] == "simple" else "..." for c in pipeline[:at])
            self.worlds = [world.assign(STDIN[1:], f"$({world.trace(source)})") for world in worlds]
        step = Step(words, wrappers, own, self.worlds, place, pipeline, at, argv)
        yield step
        if name == "xargs":
            script = shell_script(step.argv) if self.recurse_shells and place.depth < self.max_depth else None
            if script is not None:
                yield from self.nested(script, place, script=True)
            self.worlds = worlds
        elif name == "cd":
            self.cd(next((w for w in own[1:] if w.plain == "-" or not w.plain.startswith("-")), "~"))
        elif name == "set" and any(w.plain == "pipefail" for w in own) \
                and not any(w.plain.startswith("+") for w in own[1:]):
            self.worlds = [world._replace(pipefail=True) for world in worlds]
        elif name in DECLARING:
            self.assign([w for w in own[1:] if ASSIGNMENT.match(w.raw)])
        elif name == "read":
            for word in own[1:]:
                self.worlds = [world.assign(word.plain, None) for world in self.worlds]

    def assign(self, words: list[Word]):
        for word in words:
            name = word.plain.partition("=")[0]
            known = IDENTIFIER.match(name) and not word.array
            name = re.match(r"\w+", name).group(0)
            self.worlds = [world.assign(name, world.trace(word).partition("=")[2] if known else None) for world in self.worlds]

    def cd(self, path: Word | str):
        back = isinstance(path, Word) and path.plain == "-"
        moved = []
        for world in self.worlds:
            target = world.variables.get("OLDPWD", "$OLDPWD") if back else world.expand(path)
            here = world.assign("OLDPWD", world.directory)
            moved.append(here._replace(directory=resolve(world.directory, target)))
        self.worlds = moved


def walk(
    command: str | list,
    directory: str | None = None,
    *,
    recurse_shells: bool = True,
    recurse_eval: bool = False,
    max_depth: int = 8,
    check: str | None = None,
) -> Iterator[Step]:
    """Every simple command of `command` (its text, or what `read` made of it) run in `directory`, in the order the
    shell reaches them and each once, up to `max_depth` nested layers: in compound commands, $(...), `sh|bash|zsh -c`
    scripts (`recurse_shells`) and `eval` (`recurse_eval`). Raises Unreadable when the command cannot be read; nested
    text that cannot be read is left out, and logged under the name `check`."""
    walker = Walker([World(directory, {})], recurse_shells, recurse_eval, max_depth, check)
    yield from walker.walk(read(command) if isinstance(command, str) else command, Place())


def first_command(parsed: list) -> list[Word]:
    """The words of the first simple command of a parsed list, also inside ( ... ) and { ...; }; [] for another."""
    while parsed:
        command = parsed[0][0][0][0][0]
        if command[0] == "simple":
            return command[1]
        if command[0] not in ("subshell", "group"):
            break
        parsed = command[1]
    return []


def override(parsed: list, variable: str) -> str:
    """The reason in an assignment to `variable`, such as GIT_GUARD_OK, before the first command; "" without one."""
    for word in unwrapped(first_command(parsed))[0]:
        name, _, value = word.plain.partition("=")
        if name == variable:
            return value.strip()
    return ""


def only_command(text: str) -> list[Word] | None:
    """The words of `text` when it is one simple command, else None."""
    parsed = read(text)
    if len(parsed) == 1 and len(parsed[0][0]) == 1 and len(parsed[0][0][0][0]) == 1:
        command = parsed[0][0][0][0][0]
        return command[1] if command[0] == "simple" else None
    return None


def walk_pipelines(command: str, **options) -> Iterator[list[tuple[list[Word], list[Word]]]]:
    """Each pipeline of `walk` as a list of `(raw_words, unwrapped_words)` stages."""
    pipelines: dict[int, list[Step]] = {}
    for step in walk(command, **options):
        pipelines.setdefault(id(step.pipeline), []).append(step)  # the step keeps the pipeline, so its id, alive
    for steps in pipelines.values():
        yield [(step.words, step.own) for step in steps]


def walk_commands(command: str, **options) -> Iterator[tuple[list[Word], list[Word]]]:
    """`(raw_words, unwrapped_words)` of every simple command of `walk`."""
    for step in walk(command, **options):
        yield step.words, step.own
