"""Read Obsidian vaults, Notion Markdown exports and git repo docs into one scrubbed, linked corpus."""

import errno
import hashlib
import os
import posixpath
import re
import stat
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote

from .redact import scrub

KINDS = ("obsidian", "notion", "repo")
SUFFIXES = (".md", ".markdown", ".mdx", ".rst", ".txt")
SKIP_DIRS = {"node_modules", "vendor", "dist", "build", "__pycache__"}
MAX_BYTES = 1 << 20
STALE = {"superseded", "deprecated", "obsolete", "archived", "rejected", "replaced", "reversed"}

_FENCE = re.compile(r"^([`~]{3,}).*?^\1[^\n]*$|`[^`\n]+`", re.S | re.M)
_WIKI = re.compile(r"!?\[\[([^\]|#\n]*)(?:#[^\]|\n]*)?(?:\|[^\]\n]*)?\]\]")
_MDLINK = re.compile(r"\[[^\]\n]*\]\(<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\)")
_TAG = re.compile(r"(?<![\w/#&])#([A-Za-z][\w/-]*)")
_HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*$")
_PROPERTY = re.compile(r"^[-*]?\s*\*{0,2}([A-Z][\w ]{0,30}?)\*{0,2}:\*{0,2}\s+(.+)$")
_REPLACES = re.compile(
    r"^[\s>*_#-]*(?:\[![\w-]+\][+-]?)?[\s>*_-]*(?:status[\s*]*:[\s*]*)?"
    r"(superseded by|replaced by|supersedes|replaces)\b(.*)$", re.I | re.M)
_NOTION_ID = re.compile(r"\s+[0-9a-f]{32}$")
_DECISION = re.compile(r"^(?:\d+[.)]\s*)?(?:decision|outcome|resolution)\b", re.I)
_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december")
_ISO_DATE = re.compile(r"(?<!\d)(19[89]\d|20[0-3]\d)(?:-(0[1-9]|1[0-2])(?:-(0[1-9]|[12]\d|3[01]))?)?(?!\d)")
_NAMED_DATE = re.compile(rf"\b({'|'.join(_MONTHS)})\s+(\d{{1,2}}),?\s+(19[89]\d|20[0-3]\d)\b", re.I)
DATE_KEYS = ("effective", "decided", "date", "created", "created_time", "created time", "updated", "modified",
             "last_edited", "last_edited_time", "last edited time")


class Refused(ValueError):
    """The path is outside what ColdMemory is allowed to read."""


@dataclass(frozen=True)
class Source:
    kind: str
    label: str
    root: str


@dataclass
class Note:
    key: str
    source: Source
    rel: str
    sha256: str
    signature: tuple
    lines: list
    title: str
    body_start: int
    sections: list
    tags: list
    aliases: list
    status: str
    raw_links: list
    raw_newer: list
    raw_older: list
    links: list = field(default_factory=list)
    backlinks: list = field(default_factory=list)
    superseded_by: list = field(default_factory=list)
    dangling: int = 0
    date: str = ""

    @property
    def path(self):
        return f"{self.source.root}/{self.rel}"

    @property
    def stale(self):
        return bool(self.superseded_by or self.raw_newer) or self.status in STALE


def parse_source(spec):
    kind, _, path = spec.partition(":")
    if kind not in KINDS or not path:
        raise ValueError(f"source must look like kind:/path, where kind is one of {', '.join(KINDS)}")
    root = Path(path).expanduser().resolve(strict=True)
    if not root.is_dir():
        raise ValueError("source is not a directory")
    return Source(kind, root.name, str(root))


def check_rel(rel):
    parts = rel.split("/")
    if any(not p or p.startswith(".") or "\\" in p or not p.isprintable() for p in parts):
        raise Refused("hidden, absolute or parent paths are not allowed")
    if set(parts[:-1]) & SKIP_DIRS or not rel.lower().endswith(SUFFIXES):
        raise Refused("not a supported document")
    if scrub(rel) != rel:
        raise Refused("the file name looks like a secret")
    return parts


def read_bytes(root, rel):
    """Open each path component without following symlinks, so a swapped directory cannot redirect the read."""
    parts = check_rel(rel)
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        parent = os.open(root, flags)
        try:
            for part in parts[:-1]:
                child = os.open(part, flags, dir_fd=parent)
                os.close(parent)
                parent = child
            handle = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
        finally:
            os.close(parent)
    except OSError as error:
        if error.errno in (errno.ELOOP, errno.ENOTDIR):
            raise Refused("symlinks are not followed") from None
        raise
    with os.fdopen(handle, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode):
            raise Refused("not a regular file")
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise Refused("file is larger than 1 MiB")
    return data, _signature(info)


def _signature(info):
    return info.st_mtime_ns, info.st_ctime_ns, info.st_size, info.st_ino


def _candidates(source):
    if source.kind == "repo":
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        done = subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", source.root, "ls-files", "-z"],
                              capture_output=True, env=env)
        if done.returncode:
            raise ValueError(f"git could not list the files of repo source {source.label}")
        yield from sorted(set(done.stdout.decode("utf-8", "surrogateescape").split("\0")) - {""})
        return
    for folder, names, files in os.walk(source.root, onerror=_raise):
        names[:] = sorted(n for n in names if not n.startswith(".") and n not in SKIP_DIRS)
        for name in sorted(files):
            yield os.path.relpath(os.path.join(folder, name), source.root).replace(os.sep, "/")


def _raise(error):
    raise error


def _scalar(value):
    return value.strip().strip("\"'")


def _items(value):
    return [_scalar(v) for v in value.strip().strip("[]").split(",") if _scalar(v)]


def frontmatter(lines):
    """Parse `key: value`, `[a, b]` and `- item` lists. Anything more complex is ignored."""
    if not lines or lines[0].strip() != "---":
        return {}, 0
    meta, key = {}, None
    for number, line in enumerate(lines[1:], 1):
        if line.strip() in ("---", "..."):
            return meta, number + 1
        item = re.match(r"^\s*-\s+(.+)$", line)
        pair = re.match(r"^([\w -]+):\s*(.*)$", line)
        if item and key:
            meta[key] = [*meta[key], _scalar(item[1])]
        elif pair:
            key, value = pair[1].strip().lower().replace("-", "_").replace(" ", "_"), pair[2].strip()
            if value.startswith("[["):
                meta[key] = [value]
            else:
                meta[key] = _items(value) if value.startswith("[") else [_scalar(value)] if value else []
    return {}, 0


def note_date(text):
    """Return the first date in text as YYYY, YYYY-MM or YYYY-MM-DD, or ""."""
    named = _NAMED_DATE.search(text)
    if named:
        return f"{named[3]}-{_MONTHS.index(named[1].lower()) + 1:02d}-{int(named[2]):02d}"
    found = _ISO_DATE.search(text)
    return "-".join(part for part in found.groups() if part) if found else ""


def _targets(text):
    wiki = [("wiki", t.strip()) for t in _WIKI.findall(text) if t.strip()]
    return wiki + [("path", unquote(t)) for t in _MDLINK.findall(text)
                   if "://" not in t and not t.startswith(("#", "mailto:", "/"))]


def _named(values):
    return [target for value in values for target in (_targets(value) or [("wiki", value)])]


def parse_note(source, rel, data, signature):
    text = scrub(data.decode("utf-8-sig", "replace").replace("\r\n", "\n"))
    lines = text.split("\n")
    meta, start = frontmatter(lines)
    masked = _FENCE.sub(lambda m: re.sub(r"[^\n]", " ", m.group()), "\n".join(lines[start:]))
    visible = [""] * start + masked.split("\n")

    headings = [(n, m[1]) for n, line in enumerate(visible) if (m := _HEADING.match(line))]
    stem = _NOTION_ID.sub("", posixpath.splitext(posixpath.basename(rel))[0])
    title = (meta.get("title") or [headings[0][1] if headings else stem])[0]

    body_start = headings[0][0] + 1 if headings else start
    properties = {}
    for number in range(body_start, len(lines)):
        pair = _PROPERTY.match(visible[number])
        if pair:
            properties[pair[1].lower()] = pair[2]
        elif visible[number].strip():
            break
        elif properties:
            break
    if properties:
        body_start = number

    bounds = [(start, title)] + [h for h in headings if h[0] > start]
    sections = [(begin, heading, end) for (begin, heading), end
                in zip(bounds, [b[0] for b in bounds[1:]] + [len(lines)])
                if any(line.strip() for line in lines[begin:end])]

    status = " ".join(meta.get("status", [])) or properties.get("status", "")
    if not status:
        for begin, heading, end in sections:
            if heading.lower() == "status":
                status = next((line for line in visible[begin + 1:end] if line.strip()), "")
    status = (re.findall(r"[a-z]+", status.lower()) or [""])[0]

    newer, older = _named(meta.get("superseded_by", [])), _named(meta.get("supersedes", []))
    for relation, rest in _REPLACES.findall(masked):
        (newer if relation.lower().endswith("by") else older).extend(_targets(rest))
    dated = [value for key in DATE_KEYS for value in [*meta.get(key, []), properties.get(key, "")]]
    date = next(filter(None, map(note_date, [*dated, title, stem])), "")
    tags = [t.lstrip("#") for t in meta.get("tags", [])] + _items(properties.get("tags", "")) + _TAG.findall(masked)

    return Note(
        key=f"{source.label}/{rel}", source=source, rel=rel, sha256=hashlib.sha256(data).hexdigest(),
        signature=signature, lines=lines, title=title, body_start=body_start, sections=sections,
        tags=sorted({t.lower() for t in tags}), aliases=meta.get("aliases", []), status=status,
        raw_links=_targets(masked), raw_newer=newer, raw_older=older, date=date)


class Corpus:
    """The live notes of one bundle. refresh() re-reads only files whose stat changed, then relinks."""

    def __init__(self, sources, pinned=None):
        if not sources:
            raise ValueError("at least one source is required")
        if len({s.label for s in sources}) != len(sources):
            raise ValueError("two sources have the same folder name")
        self.pinned = pinned
        self.sources = sources
        self.notes = {}
        self.skipped = Counter()

    def refresh(self):
        fresh, skipped = {}, Counter()
        for source in self.sources:
            for rel in _candidates(source):
                key = f"{source.label}/{rel}"
                if self.pinned is not None and key not in self.pinned:
                    continue
                if not rel.lower().endswith(SUFFIXES):
                    continue
                try:
                    check_rel(rel)
                    info = os.lstat(os.path.join(source.root, rel))
                    old = self.notes.get(key)
                    note = (old if old and old.signature == _signature(info) and stat.S_ISREG(info.st_mode)
                                  else self.read(source, rel))
                    if self.pinned is None or note.sha256 == self.pinned[key]["sha256"]:
                        fresh[key] = note
                except Refused as reason:
                    skipped[str(reason)] += 1
                except FileNotFoundError:
                    continue
        changed = fresh.keys() != self.notes.keys() or any(fresh[k] is not self.notes[k] for k in fresh)
        self.notes, self.skipped = fresh, skipped
        if changed:
            self._link()
        return changed

    @staticmethod
    def read(source, rel):
        return parse_note(source, rel, *read_bytes(source.root, rel))

    def _link(self):
        local, everywhere = defaultdict(set), defaultdict(set)
        for note in self.notes.values():
            path = posixpath.splitext(note.rel)[0]
            names = {path, posixpath.basename(path), _NOTION_ID.sub("", posixpath.basename(path)),
                     note.title, *note.aliases}
            for name in names:
                local[note.source.label, name.lower()].add(note.key)
                everywhere[name.lower()].add(note.key)
            note.links, note.backlinks, note.superseded_by, note.dangling = [], [], [], 0

        def resolve(note, target):
            kind, value = target
            if kind == "path":
                value = posixpath.normpath(posixpath.join(posixpath.dirname(note.rel), value.partition("#")[0]))
                key = f"{note.source.label}/{value}"
                return key if key in self.notes else None
            name = value.lower().removesuffix(".md")
            found = local[note.source.label, name]
            if not found and len(everywhere[name]) == 1:
                found = everywhere[name]
            here = posixpath.dirname(note.key)
            return min(found, key=lambda k: (posixpath.dirname(k) != here, k.count("/"), k), default=None)

        for note in self.notes.values():
            found = [resolve(note, t) for t in note.raw_links]
            note.links = sorted({k for k in found if k and k != note.key})
            note.dangling = found.count(None)
        for note in self.notes.values():
            for key in note.links:
                self.notes[key].backlinks.append(note.key)
            for key in filter(None, (resolve(note, t) for t in note.raw_newer)):
                if key != note.key:
                    note.superseded_by.append(key)
            for key in filter(None, (resolve(note, t) for t in note.raw_older)):
                if key != note.key:
                    self.notes[key].superseded_by.append(note.key)
        for note in self.notes.values():
            note.superseded_by = sorted(set(note.superseded_by))

    def current(self, key, checked=None):
        """Follow replacements to the newest notes. A cycle has no newest note, so it returns nothing."""
        found, seen, queue = [], {key}, list(self.notes[key].superseded_by)
        while queue:
            item = queue.pop(0)
            if item in seen:
                continue
            seen.add(item)
            note = self.notes[item]
            if note.superseded_by:
                queue.extend(note.superseded_by)
            elif not note.stale:
                found.append(item)
        if checked is not None:
            checked.update(seen)
        return found

    def graph(self):
        return {key: {"sha256": n.sha256, "mtime_ns": n.signature[0], "title": n.title, "tags": n.tags,
                      "status": n.status, "links": n.links, "backlinks": n.backlinks,
                      "superseded_by": n.superseded_by, "dangling": n.dangling}
                for key, n in sorted(self.notes.items())}


def render_prompt(question):
    """Training and serving must build the prompt the same way, so both call this."""
    return f"### Memory question\n{question.strip()}\n\n### Memory answer\n"


def render_answer(text, keys):
    return f"{text.strip()}\nSources: {'; '.join(keys)}"


def parse_answer(text):
    body, _, tail = text.partition("\nSources:")
    keys = [k.strip() for k in tail.strip().split("\n")[0].split(";") if k.strip()]
    return " ".join(body.split()), list(dict.fromkeys(keys))


def sentences(text):
    return [s for s in re.split(r"(?<=[.!?])\s+", text.strip()) if s]


def _paragraph(note, start, end):
    block = []
    for line in note.lines[start:end]:
        if line.strip() and not _HEADING.match(line):
            block.append(line.strip())
        elif block:
            break
    chosen, words = [], 0
    for sentence in sentences(" ".join(block)):
        words += len(sentence.split())
        if chosen and words > 120:
            break
        chosen.append(sentence)
    return " ".join(chosen)


def decision_section(note):
    return next((s for s in note.sections if _DECISION.match(s[1])), None)


def compile_dataset(corpus, approved=()):
    """Return (train, val) rows. Each fact is trained on two wordings and checked on a third."""
    notes = corpus.notes
    repeats = Counter(n.title for n in notes.values())

    def name(note):
        return note.title if repeats[note.title] == 1 else f"{note.title} ({note.key})"

    facts, tagged = [], defaultdict(list)
    for key, note in sorted(notes.items()):
        title = name(note)
        if note.stale:
            newer = corpus.current(key)
            answer = f"No. {title} is out of date."
            if newer:
                answer += f" Use {'; '.join(name(notes[k]) for k in newer)}."
            facts.append((f"stale:{key}", answer, [*newer, key],
                          [f"Is {title} still current?", f"Can I rely on {title}?", f"Is {title} out of date?"]))
            continue
        for tag in note.tags:
            tagged[tag].append(key)
        lead = _paragraph(note, note.body_start, len(note.lines))
        if lead:
            facts.append((f"about:{key}", lead, [key],
                          [f"What is {title}?", f"Summarize {title}.", f"Tell me about {title}."]))
        section = decision_section(note)
        decision = _paragraph(note, section[0] + 1, section[2]) if section else ""
        if decision:
            facts.append((f"decision:{key}", decision, [key],
                          [f"What did we decide in {title}?", f"What is the current decision in {title}?",
                           f"What was the outcome of {title}?"]))
        related = [name(notes[k]) for k in sorted({*note.links, *note.backlinks}) if not notes[k].stale][:8]
        facts.append((f"where:{key}", f"{title}." + (f" Related: {'; '.join(related)}." if related else ""), [key],
                      [f"Where is {title} documented?", f"Which file covers {title}?",
                       f"Where should I look for {title}?"]))
    for tag, keys in sorted(tagged.items()):
        facts.append((f"tag:{tag}", "; ".join(name(notes[k]) for k in keys[:10]) + ".", keys[:10],
                      [f"Which notes are tagged {tag}?", f"List the {tag} notes.", f"What notes cover {tag}?"]))
    for entry in approved:
        facts.append((f"approved:{entry['id']}", entry["decision"], [s["key"] for s in entry["sources"]],
                      [f"What did we decide about {entry['title']}?", f"What is our decision on {entry['title']}?",
                       f"What was agreed about {entry['title']}?"]))

    train, val = [], []
    for fact, answer, keys, questions in facts:
        group = hashlib.sha256(fact.encode()).hexdigest()[:16]
        for number, question in enumerate(questions):
            row = {"id": f"{group}-{number}", "group": group, "prompt": scrub(render_prompt(question)),
                   "text": scrub(render_answer(answer, keys))}
            (val if number == len(questions) - 1 else train).append(row)
    return train, val
