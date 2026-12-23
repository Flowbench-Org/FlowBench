"""Lightweight GitHub Flavored Markdown renderer for Qt QTextBrowser.

Produces clean, compact, theme-aware HTML tuned for desktop release-note dialogs
without adding third-party dependencies. All raw text is HTML-escaped and only
safe ``http://`` / ``https://`` URLs become clickable links.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import List, Optional, Tuple


# ---------------------------------------------------------------------------
# Block-level AST
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class HeadingBlock:
    level: int
    text: str


@dataclass(frozen=True)
class ParagraphBlock:
    text: str


@dataclass(frozen=True)
class BulletItemBlock:
    indent_level: int
    text: str
    checked: Optional[bool] = None


@dataclass(frozen=True)
class OrderedItemBlock:
    indent_level: int
    number: str
    text: str


@dataclass(frozen=True)
class CodeBlock:
    language: str
    code: str


@dataclass(frozen=True)
class BlockquoteBlock:
    blocks: Tuple[object, ...]


@dataclass(frozen=True)
class TableBlock:
    headers: Tuple[str, ...]
    rows: Tuple[Tuple[str, ...], ...]


@dataclass(frozen=True)
class DividerBlock:
    pass


# ---------------------------------------------------------------------------
# Regex definitions
# ---------------------------------------------------------------------------

_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})(?:\s+(.*?)(?:\s+#+)?)?\s*$")
_FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})(.*)$")
_HR_RE = re.compile(r"^\s{0,3}(?:(\*\s*){3,}|(-\s*){3,}|(_\s*){3,})$")
_BULLET_RE = re.compile(r"^([ \t]*)[-*+]\s+(.*)$")
_ORDERED_RE = re.compile(r"^([ \t]*)(\d+)[.)]\s+(.*)$")
_TASK_PREFIX_RE = re.compile(r"^\[([ xX])\]\s+(.*)$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$")
_TABLE_SINGLE_SEP_RE = re.compile(r"^\s*\|\s*:?-{3,}:?\s*\|\s*$")
_BLOCKQUOTE_RE = re.compile(r"^\s{0,3}> ?(.*)$")
_HTML_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_HTML_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_URL_RE = re.compile(r"https?://[^\s<>()\[\]]+(?:\([^\s<>()\[\]]*\)[^\s<>()\[\]]*)*")

_ESCAPABLE_CHARS = set(r"\`*_{}[]()#+-.!~|>")
_MAX_BLOCK_DEPTH = 4
_MAX_INLINE_DEPTH = 8


def is_safe_external_url(url: str) -> bool:
    lower = (url or "").strip().lower()
    return lower.startswith("https://") or lower.startswith("http://")


def _strip_inline_html_comments(text: str) -> str:
    return _HTML_COMMENT_RE.sub("", text) if "<!--" in text else text


def _compute_indent_level(leading: str) -> int:
    spaces = sum(2 if ch == "\t" else 1 for ch in leading)
    return min(3, spaces // 2)


def _is_table_separator(line: str) -> bool:
    return bool(_TABLE_SEP_RE.match(line) or _TABLE_SINGLE_SEP_RE.match(line))


def _split_table_row(line: str) -> Tuple[str, ...]:
    content = line.strip()
    if content.startswith("|"):
        content = content[1:]
    if content.endswith("|") and not content.endswith("\\|"):
        content = content[:-1]
    cells: List[str] = []
    buf: List[str] = []
    i = 0
    n = len(content)
    while i < n:
        c = content[i]
        if c == "\\" and i + 1 < n and content[i + 1] == "|":
            buf.append("|")
            i += 2
        elif c == "|":
            cells.append(_strip_inline_html_comments("".join(buf)).strip())
            buf.clear()
            i += 1
        else:
            buf.append(c)
            i += 1
    cells.append(_strip_inline_html_comments("".join(buf)).strip())
    return tuple(cells)


def _is_block_start(line: str) -> bool:
    trimmed = line.strip()
    if not trimmed or trimmed.startswith("<!--"):
        return True
    return bool(
        _FENCE_RE.match(line)
        or _HEADING_RE.match(line)
        or _HR_RE.match(line)
        or _BLOCKQUOTE_RE.match(line)
        or _BULLET_RE.match(line)
        or _ORDERED_RE.match(line)
    )


def _is_list_continuation(line: str) -> bool:
    if not line.strip():
        return False
    if not (line.startswith(" ") or line.startswith("\t")):
        return False
    return not _is_block_start(line)


def parse_markdown_blocks(markdown: str, depth: int = 0) -> List[object]:
    """Parse GitHub Flavored Markdown into structured block AST nodes."""
    if not markdown or not markdown.strip():
        return []
    normalized = markdown.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    blocks: List[object] = []
    i = 0
    total = len(lines)

    while i < total:
        raw = lines[i]
        trimmed = raw.strip()

        if not trimmed:
            i += 1
            continue

        # Standalone HTML comment block
        if trimmed.startswith("<!--"):
            while i < total and "-->" not in lines[i]:
                i += 1
            i += 1
            continue

        # Fenced code block
        fence_m = _FENCE_RE.match(raw)
        if fence_m:
            token = fence_m.group(1)
            fchar = token[0]
            flen = len(token)
            lang = fence_m.group(2).strip().split(" ", 1)[0]
            code_lines: List[str] = []
            i += 1
            while i < total:
                ct = lines[i].strip()
                if len(ct) >= flen and all(ch == fchar for ch in ct):
                    i += 1
                    break
                code_lines.append(lines[i])
                i += 1
            blocks.append(CodeBlock(language=lang, code="\n".join(code_lines)))
            continue

        # Heading
        head_m = _HEADING_RE.match(raw)
        if head_m:
            level = min(6, max(1, len(head_m.group(1))))
            text = _strip_inline_html_comments(head_m.group(2) or "").strip()
            if text:
                blocks.append(HeadingBlock(level=level, text=text))
            i += 1
            continue

        # Horizontal divider
        if _HR_RE.match(raw):
            blocks.append(DividerBlock())
            i += 1
            continue

        # Blockquote
        if _BLOCKQUOTE_RE.match(raw) and depth < _MAX_BLOCK_DEPTH:
            quote_lines: List[str] = []
            while i < total:
                qm = _BLOCKQUOTE_RE.match(lines[i])
                if not qm:
                    break
                quote_lines.append(qm.group(1))
                i += 1
            inner = tuple(parse_markdown_blocks("\n".join(quote_lines), depth + 1))
            if inner:
                blocks.append(BlockquoteBlock(blocks=inner))
            continue

        # GFM Table
        if i + 1 < total and "|" in raw and _is_table_separator(lines[i + 1]):
            headers = _split_table_row(raw)
            i += 2
            rows: List[Tuple[str, ...]] = []
            while i < total and lines[i].strip() and "|" in lines[i]:
                if _is_block_start(lines[i]):
                    break
                rows.append(_split_table_row(lines[i]))
                i += 1
            if headers:
                blocks.append(TableBlock(headers=headers, rows=tuple(rows)))
            continue

        # Bullet / task list item
        bullet_m = _BULLET_RE.match(raw)
        if bullet_m:
            indent = _compute_indent_level(bullet_m.group(1))
            parts = [bullet_m.group(2).strip()]
            i += 1
            while i < total and _is_list_continuation(lines[i]):
                parts.append(lines[i].strip())
                i += 1
            full_text = _strip_inline_html_comments(" ".join(parts)).strip()
            task_m = _TASK_PREFIX_RE.match(full_text)
            if task_m:
                blocks.append(BulletItemBlock(
                    indent_level=indent,
                    text=task_m.group(2).strip(),
                    checked=task_m.group(1).lower() == "x",
                ))
            else:
                blocks.append(BulletItemBlock(indent_level=indent, text=full_text))
            continue

        # Ordered list item
        ord_m = _ORDERED_RE.match(raw)
        if ord_m:
            indent = _compute_indent_level(ord_m.group(1))
            number = ord_m.group(2)
            parts = [ord_m.group(3).strip()]
            i += 1
            while i < total and _is_list_continuation(lines[i]):
                parts.append(lines[i].strip())
                i += 1
            blocks.append(OrderedItemBlock(
                indent_level=indent,
                number=number,
                text=_strip_inline_html_comments(" ".join(parts)).strip(),
            ))
            continue

        # Paragraph
        para_lines: List[str] = []
        while i < total and lines[i].strip():
            if para_lines and (
                _is_block_start(lines[i])
                or (i + 1 < total and "|" in lines[i] and _is_table_separator(lines[i + 1]))
            ):
                break
            para_lines.append(lines[i].rstrip())
            i += 1
        cleaned = _strip_inline_html_comments("\n".join(para_lines)).strip()
        if cleaned:
            blocks.append(ParagraphBlock(text=cleaned))

    return blocks


# ---------------------------------------------------------------------------
# Inline parser -> safe HTML
# ---------------------------------------------------------------------------

def _is_ascii_word(ch: str) -> bool:
    return ("a" <= ch <= "z") or ("A" <= ch <= "Z") or ("0" <= ch <= "9")


def _can_open_underscore(text: str, index: int) -> bool:
    return index == 0 or not _is_ascii_word(text[index - 1])


def _can_close_underscore(text: str, end_exclusive: int) -> bool:
    return end_exclusive >= len(text) or not _is_ascii_word(text[end_exclusive])


def _find_inline_code_close(text: str, open_index: int) -> int:
    n = len(text)
    ticks = 0
    while open_index + ticks < n and text[open_index + ticks] == "`":
        ticks += 1
    if ticks == 0:
        return -1
    delim = "`" * ticks
    close_idx = text.find(delim, open_index + ticks)
    return close_idx + ticks if close_idx != -1 else -1


def _find_closing_bracket(text: str, open_index: int) -> int:
    depth = 0
    i = open_index
    n = len(text)
    while i < n:
        c = text[i]
        if c == "\\" and i + 1 < n:
            i += 2
            continue
        if c == "`":
            nxt = _find_inline_code_close(text, i)
            if nxt != -1:
                i = nxt
                continue
        if c == "[":
            depth += 1
        elif c == "]":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def _find_closing_paren(text: str, open_index: int) -> int:
    depth = 0
    i = open_index
    n = len(text)
    while i < n:
        c = text[i]
        if c == "\\" and i + 1 < n:
            i += 2
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def _extract_url_from_target(raw_target: str) -> str:
    raw_target = raw_target.strip()
    if not raw_target:
        return ""
    if raw_target.startswith("<") and ">" in raw_target:
        return raw_target[1:raw_target.index(">")].strip()
    return raw_target.split(" ", 1)[0].strip()


def _find_closing_delimiter(text: str, start: int, delim: str, word_boundary: bool) -> int:
    i = start
    dlen = len(delim)
    limit = len(text) - dlen
    while i <= limit:
        c = text[i]
        if c == "\\" and i + 1 < len(text):
            i += 2
            continue
        if c == "`":
            nxt = _find_inline_code_close(text, i)
            if nxt != -1:
                i = nxt
                continue
        if text.startswith(delim, i):
            if not word_boundary or _can_close_underscore(text, i + dlen):
                return i
        i += 1
    return -1


def _find_closing_single(text: str, start: int, marker: str) -> int:
    i = start
    n = len(text)
    while i < n:
        c = text[i]
        if c == "\\" and i + 1 < n:
            i += 2
            continue
        if c == "`":
            nxt = _find_inline_code_close(text, i)
            if nxt != -1:
                i = nxt
                continue
        if c == marker:
            if i + 1 < n and text[i + 1] == marker:
                i += 2
                continue
            prev_ok = not text[i - 1].isspace()
            bound_ok = (marker == "*") or _can_close_underscore(text, i + 1)
            if prev_ok and bound_ok:
                return i
        i += 1
    return -1


def _trim_trailing_url_punct(url: str) -> str:
    end = len(url)
    trailing = set(".,;:!?'\"。，；！？、）》】")
    while end > 0:
        last = url[end - 1]
        if last in trailing:
            end -= 1
        elif last == ")":
            sub = url[:end]
            if sub.count(")") > sub.count("("):
                end -= 1
            else:
                break
        else:
            break
    return url[:end]


def _escape_with_br(text: str) -> str:
    return html.escape(text, quote=True).replace("\n", "<br/>")


def render_inline_html(text: str, palette: dict, depth: int = 0) -> str:
    """Convert inline Markdown spans into safe Qt-compatible HTML."""
    if not text:
        return ""
    if depth > _MAX_INLINE_DEPTH:
        return _escape_with_br(text)

    normalized = _HTML_BR_RE.sub("\n", text) if "<br" in text.lower() else text
    out: List[str] = []
    buf: List[str] = []

    def flush():
        if buf:
            out.append(_escape_with_br("".join(buf)))
            buf.clear()

    i = 0
    n = len(normalized)
    code_style = (
        f"font-family: Consolas, 'Cascadia Mono', 'Courier New', monospace; "
        f"font-size: 11.5px; background-color: {palette['code_bg']}; color: {palette['code_fg']};"
    )
    link_style = f"color: {palette['link']}; text-decoration: underline;"

    while i < n:
        ch = normalized[i]

        # 1. Backslash escape
        if ch == "\\" and i + 1 < n and normalized[i + 1] in _ESCAPABLE_CHARS:
            buf.append(normalized[i + 1])
            i += 2
            continue

        # 2. Inline code
        if ch == "`":
            ticks = 0
            while i + ticks < n and normalized[i + ticks] == "`":
                ticks += 1
            delim = "`" * ticks
            close_idx = normalized.find(delim, i + ticks)
            if close_idx > i + ticks:
                flush()
                raw_code = normalized[i + ticks:close_idx]
                if len(raw_code) >= 2 and raw_code.startswith(" ") and raw_code.endswith(" ") and raw_code.strip():
                    raw_code = raw_code[1:-1]
                out.append(f'<span style="{code_style}">&#8201;{html.escape(raw_code, quote=True)}&#8201;</span>')
                i = close_idx + ticks
                continue

        # 3. Image ![alt](url) -> render alt text cleanly without fetching external images
        if ch == "!" and i + 1 < n and normalized[i + 1] == "[":
            close_b = _find_closing_bracket(normalized, i + 1)
            if close_b != -1 and close_b + 1 < n and normalized[close_b + 1] == "(":
                close_p = _find_closing_paren(normalized, close_b + 1)
                if close_p != -1:
                    alt = normalized[i + 2:close_b].strip()
                    if alt:
                        buf.append(alt)
                    i = close_p + 1
                    continue

        # 4. Link [label](url)
        if ch == "[":
            close_b = _find_closing_bracket(normalized, i)
            if close_b != -1 and close_b + 1 < n and normalized[close_b + 1] == "(":
                close_p = _find_closing_paren(normalized, close_b + 1)
                if close_p != -1:
                    label = normalized[i + 1:close_b]
                    url = _extract_url_from_target(normalized[close_b + 2:close_p])
                    if url:
                        flush()
                        inner_html = (
                            render_inline_html(label, palette, depth + 1)
                            if label
                            else html.escape(url, quote=True)
                        )
                        if is_safe_external_url(url):
                            safe_href = html.escape(url, quote=True)
                            out.append(f'<a href="{safe_href}" style="{link_style}">{inner_html}</a>')
                        else:
                            out.append(inner_html)
                        i = close_p + 1
                        continue

        # 5. Bold + Italic (***...*** or ___...___)
        if (
            ch in ("*", "_")
            and i + 2 < n
            and normalized[i + 1] == ch
            and normalized[i + 2] == ch
            and (ch == "*" or _can_open_underscore(normalized, i))
        ):
            marker = ch * 3
            close_idx = _find_closing_delimiter(normalized, i + 3, marker, word_boundary=(ch == "_"))
            if close_idx > i + 3:
                flush()
                inner = render_inline_html(normalized[i + 3:close_idx], palette, depth + 1)
                out.append(f"<b><i>{inner}</i></b>")
                i = close_idx + 3
                continue

        # 6. Bold (**...** or __...__)
        if (
            ch in ("*", "_")
            and i + 1 < n
            and normalized[i + 1] == ch
            and (ch == "*" or _can_open_underscore(normalized, i))
        ):
            marker = ch * 2
            close_idx = _find_closing_delimiter(normalized, i + 2, marker, word_boundary=(ch == "_"))
            if close_idx > i + 2:
                flush()
                inner = render_inline_html(normalized[i + 2:close_idx], palette, depth + 1)
                out.append(f"<b>{inner}</b>")
                i = close_idx + 2
                continue

        # 7. Strikethrough (~~...~~)
        if ch == "~" and i + 1 < n and normalized[i + 1] == "~":
            close_idx = _find_closing_delimiter(normalized, i + 2, "~~", word_boundary=False)
            if close_idx > i + 2:
                flush()
                inner = render_inline_html(normalized[i + 2:close_idx], palette, depth + 1)
                out.append(f"<s>{inner}</s>")
                i = close_idx + 2
                continue

        # 8. Italic (*...* or _..._)
        if (
            ch in ("*", "_")
            and i + 1 < n
            and not normalized[i + 1].isspace()
            and normalized[i + 1] != ch
            and (ch == "*" or _can_open_underscore(normalized, i))
        ):
            close_idx = _find_closing_single(normalized, i + 1, ch)
            if close_idx > i + 1:
                flush()
                inner = render_inline_html(normalized[i + 1:close_idx], palette, depth + 1)
                out.append(f"<i>{inner}</i>")
                i = close_idx + 1
                continue

        # 9. Bare URL auto-link
        if ch == "h" and (normalized.startswith("https://", i) or normalized.startswith("http://", i)):
            url_m = _URL_RE.match(normalized, i)
            if url_m:
                trimmed = _trim_trailing_url_punct(url_m.group(0))
                if len(trimmed) > len("https://"):
                    flush()
                    safe_url = html.escape(trimmed, quote=True)
                    out.append(f'<a href="{safe_url}" style="{link_style}">{safe_url}</a>')
                    i += len(trimmed)
                    continue

        buf.append(ch)
        i += 1

    flush()
    return "".join(out)


# ---------------------------------------------------------------------------
# Theme palette + full HTML document renderer
# ---------------------------------------------------------------------------

def _palette(dark: bool) -> dict:
    if dark:
        return {
            "fg": "#E6EAF2",
            "muted": "#A6AEBC",
            "heading": "#F3F5F9",
            "accent": "#8AB4F8",
            "link": "#8AB4F8",
            "code_bg": "#2B3240",
            "code_fg": "#E6EAF2",
            "code_block_bg": "#1B2029",
            "border": "#363E4D",
            "table_header_bg": "#232934",
            "check": "#81C995",
        }
    return {
        "fg": "#1C2028",
        "muted": "#5A6270",
        "heading": "#141820",
        "accent": "#0B57D0",
        "link": "#0B57D0",
        "code_bg": "#EAEFF7",
        "code_fg": "#1C2028",
        "code_block_bg": "#F4F6FA",
        "border": "#DCE2EC",
        "table_header_bg": "#F1F4F9",
        "check": "#137333",
    }


def _is_list_block(block: object) -> bool:
    return isinstance(block, (BulletItemBlock, OrderedItemBlock))


def _render_blocks_html(blocks: List[object], palette: dict, default_fg: Optional[str] = None) -> str:
    fg = default_fg or palette["fg"]
    parts: List[str] = []

    for idx, block in enumerate(blocks):
        if idx > 0:
            prev = blocks[idx - 1]
            if isinstance(block, HeadingBlock):
                top_gap = 7
            elif isinstance(prev, HeadingBlock):
                top_gap = 3
            elif _is_list_block(prev) and _is_list_block(block):
                top_gap = 2
            elif isinstance(block, DividerBlock) or isinstance(prev, DividerBlock):
                top_gap = 5
            else:
                top_gap = 5
        else:
            top_gap = 0

        if isinstance(block, HeadingBlock):
            size_map = {1: "15px", 2: "14px", 3: "13px"}
            font_size = size_map.get(block.level, "12.5px")
            color = palette["heading"] if block.level <= 3 else palette["muted"]
            inline = render_inline_html(block.text, palette)
            parts.append(
                f'<div style="margin-top: {top_gap}px; margin-bottom: 1px; '
                f'font-size: {font_size}; font-weight: 700; line-height: 145%; color: {color};">'
                f"{inline}</div>"
            )

        elif isinstance(block, ParagraphBlock):
            inline = render_inline_html(block.text, palette)
            parts.append(
                f'<div style="margin-top: {top_gap}px; margin-bottom: 0; '
                f'font-size: 12.5px; line-height: 142%; color: {fg};">{inline}</div>'
            )

        elif isinstance(block, BulletItemBlock):
            indent_px = block.indent_level * 14
            if block.checked is True:
                marker = "☑"
                mcolor = palette["check"]
                mwidth = 16
            elif block.checked is False:
                marker = "☐"
                mcolor = palette["muted"]
                mwidth = 16
            else:
                marker = ("•", "◦", "▪")[min(block.indent_level, 2)]
                mcolor = palette["accent"] if block.indent_level == 0 else palette["muted"]
                mwidth = 13
            inline = render_inline_html(block.text, palette)
            parts.append(
                f'<table width="100%" cellspacing="0" cellpadding="0" '
                f'style="margin-top: {top_gap}px; margin-left: {indent_px}px;">'
                f'<tr>'
                f'<td width="{mwidth}" valign="top" '
                f'style="font-size: 12.5px; line-height: 142%; font-weight: 700; color: {mcolor};">'
                f'{marker}</td>'
                f'<td style="font-size: 12.5px; line-height: 142%; color: {fg};">{inline}</td>'
                f'</tr></table>'
            )

        elif isinstance(block, OrderedItemBlock):
            indent_px = block.indent_level * 14
            inline = render_inline_html(block.text, palette)
            num_txt = html.escape(f"{block.number}.", quote=True)
            parts.append(
                f'<table width="100%" cellspacing="0" cellpadding="0" '
                f'style="margin-top: {top_gap}px; margin-left: {indent_px}px;">'
                f'<tr>'
                f'<td width="20" valign="top" '
                f'style="font-size: 12px; line-height: 142%; font-weight: 600; color: {palette["muted"]};">'
                f'{num_txt}</td>'
                f'<td style="font-size: 12.5px; line-height: 142%; color: {fg};">{inline}</td>'
                f'</tr></table>'
            )

        elif isinstance(block, CodeBlock):
            lang_html = ""
            if block.language:
                lang_html = (
                    f'<div style="font-family: Consolas, monospace; font-size: 10.5px; '
                    f'color: {palette["muted"]}; margin-bottom: 3px;">'
                    f'{html.escape(block.language, quote=True)}</div>'
                )
            code_html = html.escape(block.code, quote=True)
            parts.append(
                f'<table width="100%" cellspacing="0" cellpadding="7" '
                f'style="margin-top: {top_gap}px; background-color: {palette["code_block_bg"]}; '
                f'border: 1px solid {palette["border"]};">'
                f'<tr><td>{lang_html}'
                f'<pre style="margin: 0; font-family: Consolas, \'Cascadia Mono\', monospace; '
                f'font-size: 11.5px; line-height: 145%; color: {palette["code_fg"]}; '
                f'white-space: pre-wrap;">{code_html}</pre>'
                f'</td></tr></table>'
            )

        elif isinstance(block, BlockquoteBlock):
            inner_html = _render_blocks_html(list(block.blocks), palette, default_fg=palette["muted"])
            parts.append(
                f'<table width="100%" cellspacing="0" cellpadding="0" style="margin-top: {top_gap}px;">'
                f'<tr>'
                f'<td width="3" style="background-color: {palette["accent"]};"></td>'
                f'<td style="padding-left: 9px; color: {palette["muted"]};">{inner_html}</td>'
                f'</tr></table>'
            )

        elif isinstance(block, TableBlock):
            col_count = max(len(block.headers), max((len(r) for r in block.rows), default=0))
            if col_count > 0:
                header_cells = "".join(
                    f'<th align="left" style="padding: 5px 8px; font-size: 12px; font-weight: 600; '
                    f'background-color: {palette["table_header_bg"]}; color: {palette["heading"]}; '
                    f'border-bottom: 1px solid {palette["border"]};">'
                    f'{render_inline_html(block.headers[c] if c < len(block.headers) else "", palette)}</th>'
                    for c in range(col_count)
                )
                body_rows = []
                for row in block.rows:
                    cells = "".join(
                        f'<td style="padding: 4px 8px; font-size: 12px; color: {fg}; '
                        f'border-bottom: 1px solid {palette["border"]};">'
                        f'{render_inline_html(row[c] if c < len(row) else "", palette)}</td>'
                        for c in range(col_count)
                    )
                    body_rows.append(f"<tr>{cells}</tr>")
                parts.append(
                    f'<table width="100%" cellspacing="0" cellpadding="0" '
                    f'style="margin-top: {top_gap}px; border: 1px solid {palette["border"]};">'
                    f"<tr>{header_cells}</tr>{''.join(body_rows)}</table>"
                )

        elif isinstance(block, DividerBlock):
            parts.append(
                f'<table width="100%" cellspacing="0" cellpadding="0" style="margin-top: {top_gap}px;">'
                f'<tr><td height="1" style="background-color: {palette["border"]}; font-size: 1px; '
                f'line-height: 1px;">&nbsp;</td></tr></table>'
            )

    return "".join(parts)


def markdown_to_html(markdown: str, *, dark: bool = False) -> str:
    """Render GitHub Flavored Markdown into a compact HTML document for QTextBrowser."""
    blocks = parse_markdown_blocks(markdown)
    palette = _palette(dark)
    body = _render_blocks_html(blocks, palette)
    return (
        "<!DOCTYPE html><html><head><meta charset=\"utf-8\"></head>"
        f'<body style="margin: 0; padding: 0; '
        f"font-family: 'Segoe UI', 'Microsoft YaHei UI', 'PingFang SC', sans-serif; "
        f'font-size: 12.5px; color: {palette["fg"]};">'
        f"{body}</body></html>"
    )
