"""XML and JSON, as programs write them: what is in one, unfolded into lines that say what they are about. How the
file is laid out changes nothing, and no kind of file has rules of its own here: the model makes sense of what it reads.
This runs in the process of apart.py: it reads what somebody sent.

Both become the same tree (`Node`): an attribute of an XML is a value like the others, and a list in a JSON is a name that is
repeated, as it is in an XML. Then `lines` makes one line of each record, with every value after its name:

    det 3: nItem: 3; prod (xProd: CAFÉ; vProd: 9.90); imposto › ICMS (vBC: 9.90)

A record is whatever has values under a name that is repeated beside it, or stands in a list, or has the same names in
it as another beside it (the purchases of a JSON that are called by their day). It never shares a line with
another one, because a line is one lançamento at most. What is no record has a line too, when no record is
in it and it fits; otherwise its own values have one, and each thing in it goes on by itself.

What cannot be read so far as it is needed is given up (None), and is a text like any other: a damaged one, a web page,
one deeper than DEEPEST, and an XML that declares a type of document (DOCTYPE), which is where entities come from.
Nothing outside the file is ever looked for.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterator
from itertools import groupby, islice
from json.decoder import scanstring  # type: ignore[attr-defined]
from xml.parsers import expat

from .formats import blanked

DEEPEST = 60  # one thing within another
MOST = 200_000  # values and what holds them: far more than what fits the limits of one file (documents.py)
LONGEST = 1000  # letters of a line, unless one value alone has more: none is ever cut
LONGEST_NAME = 80  # of what holds values, where it stands before them
LONGEST_PATH = 200

EMPTY = "(vazio)"
CODE = "(código omitido)"
ADDRESS = "(endereço omitido)"
REMARK = "comentário"
ITEM = "item"  # of a list that has no name
WITHIN = " › "

Path = tuple[str, ...]


class Node:
    """A name with a value, with others under it, or with both."""

    __slots__ = ("inside", "listed", "name", "records", "size", "value")

    def __init__(self, name: str, value: str = "", listed: bool = False) -> None:
        self.name = name
        self.value = value
        self.listed = listed  # it stands in a list of a JSON, be it alone there
        self.inside: list[Node] = []
        self.records = False  # is there one in it?
        self.size = 0  # letters of all that is in it, on one line


class _Given(Exception):
    """It is not to be read as what it seems to be."""


class _Enough(Exception):
    """What was read so far is more than is ever shown."""


class _Tree:
    """The tree while it is read. `cut`: something of the file is not in it."""

    def __init__(self) -> None:
        self.top = Node("")
        self.open = [self.top]
        self.count = 0
        self.cut = False

    def add(self, name: str, value: str = "", listed: bool = False) -> Node:
        self.count += 1
        if self.count > MOST:
            raise _Enough
        node = Node(name, value, listed)
        self.open[-1].inside.append(node)
        return node

    def enter(self, name: str, listed: bool = False) -> None:
        node = self.add(name, listed=listed)
        if len(self.open) > DEEPEST:
            raise _Given
        self.open.append(node)

    def leave(self) -> None:
        if not (left := self.open.pop()).inside and not left.value:
            left.value = EMPTY


def is_unfolded(text: str) -> str | None:
    """ "xml" or "json", when it is one that can be read."""
    start = text.lstrip()[:1]
    format = {"<": "xml", "{": "json", "[": "json"}.get(start)
    return format if format and _tree(text) else None


def _tree(text: str) -> _Tree | None:
    tree = _Tree()
    try:
        (_xml if text.lstrip().startswith("<") else _json)(text, tree)
    except _Enough:
        tree.cut = True
    except (_Given, expat.ExpatError, ValueError):
        return None
    return tree if tree.top.inside else None


# --- what a value is --------------------------------------------------------------------------------


def _clean(written: str) -> str:
    text = " ".join(blanked(written).split())
    try:
        text.encode()
    except UnicodeEncodeError:  # half of a letter, which a JSON can hold and nothing can keep
        text = text.encode("utf-8", "replace").decode()
    return text


_WRAPPED = re.compile(r"-----[A-Z0-9 ]+-----|^data:[^,\s]{0,100};base64,")
_HEX = re.compile(r"(?=.*[0-9])(?=.*[A-Fa-f])[0-9A-Fa-f-]{24,}")
_CODE = re.compile(r"(?=.*[0-9])(?=.*[a-z])(?=.*[A-Z])[A-Za-z0-9+/_.-]{24,}={0,2}")
_CHANGE = re.compile(r"(?<=[a-z])(?=[^a-z])|(?<=[0-9])(?=[^0-9])|(?<=[A-Z])(?=[^A-Za-z])")


def _is_code(value: str) -> bool:
    """Is it something that only machines use: a signature, a certificate, a picture, the hash that is a number of
    a record? The value tells, never its name: 24 letters or more without a space, small ones, capitals and
    digits in no order that a word has. What has only digits is never one, nor is an address, a name or a day."""
    if len(value) < 24:
        return False
    pieces = _WRAPPED.sub(" ", value).split()
    if len(pieces) > 1:  # one that is broken into lines, all as long but the last
        if len(pieces[0]) < 40 or {len(piece) for piece in pieces[:-1]} != {len(pieces[0])}:
            return False
    code = "".join(pieces)
    if _HEX.fullmatch(code):
        return True
    if not _CODE.fullmatch(code):
        return False
    if code.endswith("=") and len(code) % 4 == 0:
        return True
    some = code[:2000]
    return len(code) >= 40 and len(_CHANGE.findall(some)) > 0.35 * len(some)


def _value(written: str) -> str:
    text = _clean(written)
    return CODE if _is_code(text) else text or EMPTY


# --- XML --------------------------------------------------------------------------------------------


def _xml(text: str, tree: _Tree) -> None:
    # Of each thing that is open, what is written in it around the others.
    said: list[list[str]] = [[]]

    def start(name: str, attributes: list[str]) -> None:
        if len(tree.open) == 1 and name.rpartition(":")[2].lower() == "html":
            raise _Given  # a page: people wrote what is in it
        tree.enter(_clean(name))
        said.append([])
        for about, value in zip(attributes[::2], attributes[1::2], strict=True):
            declared = about == "xmlns" or about.startswith("xmlns:")
            tree.add(_clean(about), ADDRESS if declared else _value(value))

    def words(written: str) -> None:
        if written.strip():
            said[-1].append(written)

    def end(_: str) -> None:
        if written := said.pop():
            tree.open[-1].value = _value(" … ".join(map(_clean, written)))
        tree.leave()

    def refused(*_: object) -> None:
        raise _Given

    parser = expat.ParserCreate()
    parser.ordered_attributes = True
    parser.buffer_text = True
    parser.StartDoctypeDeclHandler = refused
    parser.StartElementHandler = start  # type: ignore[assignment]
    parser.EndElementHandler = end
    parser.CharacterDataHandler = words
    parser.CommentHandler = lambda written: tree.add(REMARK, _value(written)) and None
    parser.ProcessingInstructionHandler = lambda name, written: (
        tree.add(f"?{_clean(name)}", _value(written)) and None
    )
    # As a text, whose letters are known by now (formats.decoded): what it declares about them does not count.
    parser.Parse(text.lstrip(), True)


# --- JSON -------------------------------------------------------------------------------------------

# Read here and not by `json`: that one gives numbers without the digits they were written with, forgets a name that comes twice, and
# has to read all of a file, however large, before it gives anything.
_TOKEN = re.compile(
    r'[ \t\r\n]*(?:([{}\[\],:"])|(-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?|true|false|null))'
)


def _json(text: str, tree: _Tree) -> None:
    at = 0

    def token() -> tuple[str, str]:
        """A mark; or "" and a value as it is written; or the mark of a string and what it says."""
        nonlocal at
        if not (found := _TOKEN.match(text, at)):
            raise _Given
        at = found.end()
        if found[1] == '"':
            said, at = scanstring(text, at, True)
            return '"', said
        return found[1] or "", found[2] or ""

    def read(mark: str, said: str, name: str, listed: bool, depth: int) -> None:
        """What begins with this token. A list is nothing by itself, but for one within another: what stands in it has
        its name, as in an XML."""
        if depth > DEEPEST:
            raise _Given
        if mark == '"':
            tree.add(name, _value(said), listed)
        elif not mark:
            tree.add(name, said, listed)
        elif mark in "{[":
            is_list, end = mark == "[", "]" if mark == "[" else "}"
            own = depth > 0 and (listed or not is_list)
            if own:
                tree.enter(name, listed)
            mark, said = token()
            if mark == end:
                if not own and depth:
                    tree.add(name, EMPTY)
            else:
                while True:
                    if is_list:
                        read(mark, said, "" if own else name or ITEM, True, depth + 1)
                    else:
                        if mark != '"' or token()[0] != ":":
                            raise _Given
                        read(*token(), _clean(said) or '""', False, depth + 1)
                    mark, _ = token()
                    if mark == end:
                        break
                    if mark != ",":
                        raise _Given
                    mark, said = token()
            if own:
                tree.leave()
        else:
            raise _Given

    read(*token(), "", False, 0)
    if text[at:].strip():
        raise _Given


# --- the tree into lines ----------------------------------------------------------------------------


def lines(text: str) -> tuple[Iterator[tuple[str, str]], bool]:
    """Each line of a file that `is_unfolded`, after the path of what it stands in; and whether there is more in the file
    than these say."""
    tree = _tree(text) or _Tree()
    _weigh(tree.top)
    return _lines(tree.top, (), (), False), tree.cut


def _weigh(node: Node) -> None:
    for child, record, _ in _told_apart(node):
        _weigh(child)
        node.records |= child.records or record
        node.size += child.size
    node.size += len(node.name) + len(node.value) + 5  # what may stand between them


def _told_apart(node: Node) -> Iterator[tuple[Node, bool, str]]:
    """What is in it: whether each is a record, and what it is called on a line, with its number among those of its name."""
    there = Counter(child.name for child in node.inside)
    alike = Counter(_names_in(child) for child in node.inside if child.inside)
    seen: Counter[str] = Counter()
    for child in node.inside:
        seen[child.name] += 1
        name = _short(child.name)
        if not child.inside:
            yield child, False, name
        elif child.listed or there[child.name] > 1:
            yield child, True, f"{name} {seen[child.name]}".lstrip()
        else:
            yield child, alike[_names_in(child)] > 1, name


def _names_in(node: Node) -> tuple[str, ...]:
    """Enough of them to tell whether two are of a kind."""
    return tuple(child.name for child in node.inside[:20])


def _lines(node: Node, within: Path, path: Path, in_record: bool) -> Iterator[tuple[str, str]]:
    """`path`: what the line begins with. Of what is in a record, it is all from that record on."""
    while not node.records and _only_holds(node):
        node = node.inside[0]
        path = (*path, _short(node.name))
    before = f"{_shown(path)}: " if path else ""
    where = _shown(within) or "/"
    if not node.records and len(before) + node.size <= LONGEST:
        yield where, before + "; ".join(_joined(node))
        return
    for line in _packed(node, before):
        yield where, line
    for child, record, name in _told_apart(node):
        if child.inside:
            if in_record:
                yield from _lines(child, within, (*path, name), True)
            else:
                yield from _lines(child, (*within, *path), (name,), record)


def _only_holds(node: Node) -> bool:
    """Is it nothing but what one other thing stands in?"""
    return not node.value and len(node.inside) == 1 and bool(node.inside[0].inside)


def _joined(node: Node) -> Iterator[str]:
    """All that is in it, for one line."""
    if node.value:
        yield node.value
    for named, group in groupby(node.inside, lambda child: None if child.inside else child.name):
        if named is None:
            yield from map(_held, group)
        else:
            values = " | ".join(child.value for child in group)
            yield f"{named}: {values}" if named else values


def _held(node: Node) -> str:
    """One thing with what is in it, in the middle of a line: "imposto › ICMS (vBC: 9.90)"."""
    names = [node.name]
    while _only_holds(node):
        node = node.inside[0]
        names.append(node.name)
    value = f": {node.value}" if node.value else ""
    inside = "; ".join(islice(_joined(node), 1 if node.value else 0, None))
    return f"{WITHIN.join(names)}{value} ({inside})"


def _packed(node: Node, before: str) -> Iterator[str]:
    """Its own values, in as few lines as they fit. Each line begins with what it is about, and no value is
    without its name."""
    line, last = "", None
    own = [(child.name, child.value) for child in node.inside if not child.inside]
    for name, value in ([("", node.value)] if node.value else []) + own:
        named = f"{name}: {value}" if name else value
        more = f" | {value}" if name == last else f"; {named}"
        if line and len(before) + len(line) + len(more) > LONGEST:
            yield before + line
            line = ""
        line = line + more if line else named
        last = name
    if line:
        yield before + line


def _short(name: str) -> str:
    return name if len(name) <= LONGEST_NAME else name[:LONGEST_NAME] + "…"


def _shown(path: Path) -> str:
    """The end of it, when it is long: what is nearest says most."""
    shown = list(path[-1:])
    for name in reversed(path[:-1]):
        if sum(map(len, shown)) + len(name) > LONGEST_PATH:
            shown.insert(0, "…")
            break
        shown.insert(0, name)
    return WITHIN.join(shown)
