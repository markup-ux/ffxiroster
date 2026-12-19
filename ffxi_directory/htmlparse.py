"""Minimal table parser for the server-rendered roster pages."""

from __future__ import annotations

from dataclasses import dataclass, field
from html.parser import HTMLParser

from ffxi_directory.fields import whitespace


@dataclass
class Cell:
    text: str
    anchors: list[str] = field(default_factory=list)
    imgs: list[str] = field(default_factory=list)
    hidden: bool = False


@dataclass
class ParsedTable:
    headers: list[str] = field(default_factory=list)
    rows: list[tuple[list[Cell], bool]] = field(default_factory=list)


class TableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[ParsedTable] = []
        self._stack: list[ParsedTable] = []
        self._ignore = 0
        self._cell_parts: list[str] | None = None
        self._cell_anchors: list[str] | None = None
        self._cell_imgs: list[str] | None = None
        self._cell_hidden = False
        self._row_cells: list[Cell] | None = None
        self._row_headers: list[str] | None = None
        self._row_online = False
        self._anchor_parts: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._start(tag, attrs)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._start(tag, attrs)

    def _start(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style"}:
            self._ignore += 1
            return
        if self._ignore:
            return
        attr = {key: value or "" for key, value in attrs}
        if tag == "table":
            self._stack.append(ParsedTable())
            return
        if not self._stack:
            return
        if tag == "tr":
            self._row_cells = []
            self._row_headers = []
            self._row_online = False
            return
        if self._row_cells is None:
            return
        if tag in {"td", "th"}:
            classes = attr.get("class", "").split()
            self._cell_parts = []
            self._cell_anchors = []
            self._cell_imgs = []
            self._cell_hidden = "hide" in classes
            return
        if self._cell_parts is None:
            return
        if tag == "a":
            self._anchor_parts = []
        elif tag == "img":
            src = attr.get("src", "")
            self._cell_imgs.append(src)
            if "online.png" in src:
                self._row_online = True
        elif tag == "span":
            classes = attr.get("class", "").split()
            if "dot-on" in classes:
                self._row_online = True
        elif tag == "br":
            self._cell_parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"} and self._ignore:
            self._ignore -= 1
            return
        if self._ignore:
            return
        if tag == "a" and self._anchor_parts is not None:
            text = whitespace("".join(self._anchor_parts))
            if text and self._cell_anchors is not None:
                self._cell_anchors.append(text)
            self._anchor_parts = None
            return
        if tag in {"td", "th"} and self._cell_parts is not None:
            text = whitespace("".join(self._cell_parts))
            if tag == "th":
                if self._row_headers is not None:
                    self._row_headers.append(text)
            elif self._row_cells is not None:
                self._row_cells.append(
                    Cell(
                        text=text,
                        anchors=list(self._cell_anchors or []),
                        imgs=list(self._cell_imgs or []),
                        hidden=self._cell_hidden,
                    )
                )
            self._cell_parts = None
            return
        if tag == "tr" and self._row_cells is not None and self._stack:
            table = self._stack[-1]
            if self._row_headers and not self._row_cells:
                table.headers = list(self._row_headers)
            elif self._row_cells:
                table.rows.append((self._row_cells, self._row_online))
            self._row_cells = None
            self._row_headers = None
            return
        if tag == "table" and self._stack:
            self.tables.append(self._stack.pop())

    def handle_data(self, data: str) -> None:
        if self._ignore or self._cell_parts is None:
            return
        self._cell_parts.append(data)
        if self._anchor_parts is not None:
            self._anchor_parts.append(data)


def parse_tables(html: str) -> list[ParsedTable]:
    parser = TableParser()
    parser.feed(html)
    parser.close()
    return parser.tables
