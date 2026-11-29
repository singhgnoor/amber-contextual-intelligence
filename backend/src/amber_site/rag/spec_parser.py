"""Split construction specifications by clause, not by character count.

Specs are numbered (CSI MasterFormat style):

    SECTION 26 24 13 - SWITCHBOARDS        -> section "26 24 13"
    PART 2 - PRODUCTS                      -> part 2
    2.3 RATINGS                            -> article 2.3
    C. Switchboards shall have ...         -> paragraph   26 24 13 §2.3.C
       1. ...                              -> subparagraph 26 24 13 §2.3.C.1
          a. ...                           -> item        26 24 13 §2.3.C.1.a

Every numbered unit becomes one Clause with its own text (wrapped lines joined), its file and line range,
and its parent. The searchable text of a clause is its own text prefixed with its parents' lead-in
sentences, so "1. ..." keeps the meaning given by "B. Shop drawings, including:" without the parent's
body being repeated in every child.

Lines may be markdown headings (#, ##, ###) or plain text; plain article/part/section lines must be in
capitals to count as headings, so prose such as "1.2 m clear in front" is never mistaken for an article.
Structural problems are reported as issues (letters out of order, an article outside its part); a
duplicate clause number is an error, because two clauses with one citation would make citations ambiguous.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .loader import SourceFile

_SECTION = re.compile(r"^(#{1,6}\s*)?(?i:SECTION)\s+(\d{2})\s?(\d{2})\s?(\d{2})\s*(?:[-–—:]\s*(.+?))?\s*#*\s*$")
_PART = re.compile(r"^#{0,6}\s*PART\s+(\d+)\s*(?:[-–—:]\s*(.+?))?\s*#*\s*$", re.I)
_ARTICLE = re.compile(r"^(#{1,6}\s*)?(\d+)\.(\d+)\s+(.+?)\s*#*\s*$")
_PARAGRAPH = re.compile(r"^\s*([A-Z])\.\s+(.*\S)\s*$")
_SUBPARAGRAPH = re.compile(r"^\s*(\d+)\.\s+(.*\S)\s*$")
_ITEM = re.compile(r"^\s*([a-z])\.\s+(.*\S)\s*$")
_END = re.compile(r"^(#{1,6}\s*)?(?i:END\s+OF\s+SECTION)\b")

LEVELS = ("paragraph", "subparagraph", "item")


class SpecParseError(ValueError):
    pass


@dataclass
class Clause:
    locator: str  # "26 24 13 §2.3.C"
    section: str  # "26 24 13"
    section_title: str
    part: int
    part_title: str
    article: str  # "2.3"
    article_title: str
    label: str  # "C", "C.1", "C.1.a"
    level: str  # paragraph | subparagraph | item
    parent_locator: str | None
    doc: str  # file path relative to the project folder
    start_line: int
    end_line: int
    lines: list[str] = field(default_factory=list)  # own text lines, marker stripped
    lead_in: list[str] = field(default_factory=list)  # ancestors' own texts, outermost first

    @property
    def text(self) -> str:
        return " ".join(" ".join(self.lines).split())

    @property
    def citation_label(self) -> str:
        return f"Spec {self.locator}"

    @property
    def breadcrumb(self) -> str:
        return f"Spec {self.section} {self.section_title.title()} > Part {self.part} {self.part_title.title()} > " \
               f"{self.article} {self.article_title.title()}"

    @property
    def search_text(self) -> str:
        """What gets embedded and indexed: where it sits, its parents' lead-in, then its own words."""
        lead = " ".join(self.lead_in)
        return f"{self.breadcrumb} > {self.label}. {lead + ' ' if lead else ''}{self.text}"


@dataclass
class ParseResult:
    clauses: list[Clause]
    issues: list[str]
    section: str | None
    section_title: str | None


def _is_heading(prefix: str | None, title: str) -> bool:
    letters = re.sub(r"[^A-Za-z]", "", title)
    return bool(prefix) or (bool(letters) and letters.isupper())


def parse_spec(src: SourceFile) -> ParseResult:
    issues: list[str] = []
    clauses: list[Clause] = []
    seen: dict[str, int] = {}
    section = section_title = None
    part, part_title = 0, ""
    article, article_title = None, ""
    stack: list[Clause] = []  # open clauses, outermost first
    expect_letter = "A"
    expect_sub: dict[str, int] = {}

    def close_to(depth: int) -> None:
        while len(stack) > depth:
            stack.pop()

    def add(level_idx: int, label_part: str, text: str, line_no: int) -> None:
        nonlocal expect_letter
        if section is None or article is None:
            raise SpecParseError(f"{src.rel_path}:{line_no}: numbered text before a SECTION and article heading")
        close_to(level_idx)
        if level_idx > 0 and len(stack) < level_idx:
            issues.append(f"{src.rel_path}:{line_no}: '{label_part}.' has no parent at the level above; attached to the article")
            level_idx = len(stack)
        parent = stack[-1] if stack else None
        label = f"{parent.label}.{label_part}" if parent else label_part
        locator = f"{section} §{article}.{label}"
        if locator in seen:
            raise SpecParseError(f"{src.rel_path}:{line_no}: duplicate clause {locator} (first at line {seen[locator]})")
        seen[locator] = line_no
        if level_idx == 0:
            if label_part != expect_letter:
                issues.append(f"{src.rel_path}:{line_no}: paragraph {article}.{label_part} follows "
                              f"{article}.{chr(ord(expect_letter) - 1) if expect_letter > 'A' else '(start)'}")
            expect_letter = chr(ord(label_part) + 1)
        elif level_idx == 1:
            want = expect_sub.get(parent.locator, 1)
            if int(label_part) != want:
                issues.append(f"{src.rel_path}:{line_no}: subparagraph {locator} out of order (expected {want})")
            expect_sub[parent.locator] = int(label_part) + 1
        c = Clause(locator, section, section_title or "", part, part_title, article, article_title, label,
                   LEVELS[level_idx], parent.locator if parent else None, src.rel_path, line_no, line_no, [text],
                   [*parent.lead_in, parent.text] if parent else [])
        clauses.append(c)
        stack.append(c)

    for line_no, raw in enumerate(src.text.split("\n"), start=1):
        line = raw.rstrip()
        if not line.strip():
            continue
        m = _END.match(line)
        if m and (m.group(1) or line.lstrip().startswith("END")):
            close_to(0)
            article = None
            continue
        m = _SECTION.match(line)
        if m and (m.group(1) or line.lstrip().startswith("SECTION")):
            if section is not None:
                raise SpecParseError(f"{src.rel_path}:{line_no}: a second SECTION heading; use one file per section")
            section = f"{m.group(2)} {m.group(3)} {m.group(4)}"
            section_title = (m.group(5) or "").strip()
            continue
        m = _PART.match(line)
        if m and _is_heading("#" if line.lstrip().startswith("#") else None, line):
            close_to(0)
            part, part_title, article = int(m.group(1)), (m.group(2) or "").strip(), None
            continue
        m = _ARTICLE.match(line)
        if m and _is_heading(m.group(1), m.group(4)):
            close_to(0)
            article, article_title = f"{m.group(2)}.{m.group(3)}", m.group(4).strip()
            expect_letter = "A"
            if part and int(m.group(2)) != part:
                issues.append(f"{src.rel_path}:{line_no}: article {article} is under PART {part}")
            continue
        m = _PARAGRAPH.match(line)
        if m:  # add() raises if there is no article yet: a lettered clause must never be silently dropped
            add(0, m.group(1), m.group(2), line_no)
            continue
        m = _SUBPARAGRAPH.match(line)
        if m and stack:
            add(1, m.group(1), m.group(2), line_no)
            continue
        m = _ITEM.match(line)
        if m and len(stack) >= 2:
            add(2, m.group(1), m.group(2), line_no)
            continue
        if stack:  # wrapped continuation of the open clause
            stack[-1].lines.append(line.strip())
            stack[-1].end_line = line_no
        # anything else (a preamble line under the section title) is not a clause
    if section is None:
        raise SpecParseError(f"{src.rel_path}: no 'SECTION nn nn nn - TITLE' heading")
    for c in clauses:  # a parent's lead-in for its children was captured before its wrapped lines were read
        if c.parent_locator:
            chain, p = [], next(x for x in clauses if x.locator == c.parent_locator)
            while p is not None:
                chain.insert(0, p.text)
                p = next((x for x in clauses if x.locator == p.parent_locator), None) if p.parent_locator else None
            c.lead_in = chain
    return ParseResult(clauses, issues, section, section_title)
