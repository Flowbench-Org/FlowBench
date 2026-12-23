"""Tests for FlowBench Desktop Markdown release-notes rendering and update dialog."""
import os
import tempfile
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("APPDATA", os.path.join(tempfile.gettempdir(), "FlowBench-updater-md-tests"))

from PySide6.QtWidgets import QApplication, QWidget
from qfluentwidgets import Theme, setTheme

from app.services import updater
from app.ui.i18n import L
from app.ui.markdown_render import (
    BlockquoteBlock,
    BulletItemBlock,
    CodeBlock,
    DividerBlock,
    HeadingBlock,
    OrderedItemBlock,
    ParagraphBlock,
    TableBlock,
    is_safe_external_url,
    markdown_to_html,
    parse_markdown_blocks,
)


def _ensure_app():
    return QApplication.instance() or QApplication([])


class MarkdownRenderTests(unittest.TestCase):
    def test_parses_real_release_notes_blocks(self):
        md = """
        ## FlowBench v1.2.21

        新增更新日志 **Markdown 自动渲染**，采用紧凑字号，并对新版本号增加蓝色圆角描边徽章。

        ---

        ### Added

        - **Release Notes Markdown (`github`)**:
          - Supports headings, inline `code`, nested lists, and [**FlowBench**](https://github.com/Flowbench-Org/FlowBench).
          - Preserves snake_case identifiers like auto_check_updates and ENABLE_IN_APP_UPDATER.
        - [x] Verified light & dark themes
        - [ ] Optional future item

        > Quoted **note**

        1. First step
           wrapped continuation
        2. Second step

        ```python
        x = "**literal**"
        ```

        | Mode | Support |
        | --- | --- |
        | Light | Yes |
        | Dark | Yes |
        """.strip("\n")
        # Dedent cleanly
        lines = [line[8:] if line.startswith("        ") else line for line in md.splitlines()]
        blocks = parse_markdown_blocks("\n".join(lines))

        self.assertEqual(blocks[0], HeadingBlock(2, "FlowBench v1.2.21"))
        self.assertIsInstance(blocks[1], ParagraphBlock)
        self.assertEqual(blocks[2], DividerBlock())
        self.assertEqual(blocks[3], HeadingBlock(3, "Added"))

        bullets = [b for b in blocks if isinstance(b, BulletItemBlock)]
        self.assertEqual(len(bullets), 5)
        self.assertEqual(bullets[0].indent_level, 0)
        self.assertEqual(bullets[1].indent_level, 1)
        self.assertTrue(bullets[3].checked)
        self.assertFalse(bullets[4].checked)

        quotes = [b for b in blocks if isinstance(b, BlockquoteBlock)]
        self.assertEqual(len(quotes), 1)
        ordered = [b for b in blocks if isinstance(b, OrderedItemBlock)]
        self.assertEqual(ordered[0].text, "First step wrapped continuation")
        codes = [b for b in blocks if isinstance(b, CodeBlock)]
        self.assertEqual(codes[0].language, "python")
        self.assertEqual(codes[0].code, 'x = "**literal**"')
        tables = [b for b in blocks if isinstance(b, TableBlock)]
        self.assertEqual(tables[0].headers, ("Mode", "Support"))
        self.assertEqual(len(tables[0].rows), 2)

    def test_html_rendering_escapes_html_and_filters_unsafe_links(self):
        md = (
            "Hello <script>alert(1)</script> and **中文加粗** with `code_val`.\n\n"
            "[**Safe**](https://github.com/Flowbench-Org/FlowBench) "
            "[Bad](javascript:alert(1)) "
            "Keep auto_check_updates intact."
        )
        light_html = markdown_to_html(md, dark=False)
        dark_html = markdown_to_html(md, dark=True)

        self.assertNotIn("<script>", light_html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", light_html)
        self.assertIn("<b>中文加粗</b>", light_html)
        self.assertIn("code_val", light_html)
        self.assertIn('href="https://github.com/Flowbench-Org/FlowBench"', light_html)
        self.assertIn("<b>Safe</b>", light_html)
        self.assertNotIn("javascript:", light_html)
        self.assertIn("Keep auto_check_updates intact.", light_html)
        self.assertNotIn("<i>check</i>", light_html)
        self.assertIn("#0B57D0", light_html)
        self.assertIn("#8AB4F8", dark_html)

    def test_safe_url_check(self):
        self.assertTrue(is_safe_external_url("https://github.com/Flowbench-Org/FlowBench"))
        self.assertTrue(is_safe_external_url("http://example.com"))
        self.assertFalse(is_safe_external_url("javascript:alert(1)"))
        self.assertFalse(is_safe_external_url("file:///C:/Windows/win.ini"))


class DesktopUpdateDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = _ensure_app()

    def tearDown(self):
        setTheme(Theme.LIGHT)

    def test_fetch_latest_release_extracts_markdown_notes(self):
        resp = mock.Mock()
        resp.raise_for_status.return_value = None
        resp.json.return_value = {
            "tag_name": "v99.0.0",
            "html_url": "https://github.com/Flowbench-Org/FlowBench/releases/tag/v99.0.0",
            "body": "### What's New\n\n- **Markdown** support\n",
            "assets": [],
        }
        http = mock.Mock()
        http.get.return_value = resp
        result = updater.fetch_latest_release(http)
        self.assertEqual(result["notes"], "### What's New\n\n- **Markdown** support")
        self.assertTrue(result["newer"])

    def test_update_dialog_renders_blue_badge_and_markdown_notes(self):
        parent = QWidget()
        parent.resize(900, 700)
        info = {
            "tag": "v1.2.21",
            "url": "https://github.com/Flowbench-Org/FlowBench/releases/tag/v1.2.21",
            "newer": True,
            "notes": "## FlowBench v1.2.21\n\n- **Markdown** rendering with `inline_code`\n",
            "asset": {
                "name": "FlowBench-Setup-1.2.21.exe",
                "url": "https://github.com/Flowbench-Org/FlowBench/releases/download/v1.2.21/FlowBench-Setup-1.2.21.exe",
                "size": 44_300_000,
                "sha256": "",
            },
        }
        for theme, expected_blue in ((Theme.LIGHT, "#0B57D0"), (Theme.DARK, "#8AB4F8")):
            with self.subTest(theme=theme):
                setTheme(theme)
                box = updater._make_update_dialog(parent, "v1.2.21", info["url"], L, info)
                self.assertEqual(box.versionBadge.text(), "v1.2.21")
                self.assertIn(expected_blue, box.versionBadge.styleSheet())
                self.assertIsNotNone(box.notesBrowser)
                self.assertIn("Markdown", box.notesBrowser.toPlainText())
                self.assertIn("inline_code", box.notesBrowser.toPlainText())
                box.close()

    def test_update_dialog_hides_notes_card_when_empty(self):
        parent = QWidget()
        box = updater._make_update_dialog(parent, "v1.2.21", updater.LATEST_URL, L, {"notes": ""})
        self.assertIsNone(box.notesBrowser)
        self.assertEqual(box.versionBadge.text(), "v1.2.21")
        box.close()


if __name__ == "__main__":
    unittest.main()
