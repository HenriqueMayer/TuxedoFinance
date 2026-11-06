# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Safe Markdown renderer: supported forms and injection fixtures."""
from django.test import SimpleTestCase

from assistant.markdown import MAX_SOURCE_CHARS, clean_text, render


class SupportedMarkdownTests(SimpleTestCase):
    def test_blocks(self):
        html = render('# Title\n\nText\nnext line\n\n- one\n- two\n\n1. first\n\n> quote\n\n---\n\n```\ncode\n```')
        self.assertEqual(html, '<h3>Title</h3><p>Text<br>\nnext line</p><ul><li>one</li><li>two</li></ul>'
                               '<ol><li>first</li></ol><blockquote><p>quote</p></blockquote><hr>'
                               '<pre><code>code</code></pre>')

    def test_inline_forms(self):
        self.assertEqual(render('**a** *b* ~~c~~ `d` \\*e\\*'),
                         '<p><strong>a</strong> <em>b</em> <del>c</del> <code>d</code> *e*</p>')

    def test_underscores_inside_words_stay_text(self):
        self.assertEqual(render('call get_overview or list_accounts, _yes_'),
                         '<p>call get_overview or list_accounts, <em>yes</em></p>')

    def test_table_scrolls_in_a_focusable_region(self):
        html = render('| Month | Amount |\n|---|---:|\n| 2026-11 | 1,200.00 |')
        self.assertIn('<div class="assistant-markdown-table" tabindex="0"><table>', html)
        self.assertIn('<th scope="col">Amount</th>', html)
        self.assertIn('<td>1,200.00</td>', html)


class InjectionTests(SimpleTestCase):
    def test_raw_html_is_text(self):
        html = render('<script>alert(1)</script><img src=x onerror=alert(1)><a href="x">y</a>')
        self.assertNotIn('<script', html)
        self.assertNotIn('<img', html)
        self.assertNotIn('<a ', html)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;', html)

    def test_links_are_inert_text(self):
        for source in ('[click](javascript:alert(1))', '[site](https://example.test/a)',
                       '[x](data:text/html;base64,PHNjcmlwdD4=)', '<https://example.test>'):
            html = render(source)
            self.assertNotIn('href', html, source)
            self.assertNotIn('<a', html, source)
        self.assertEqual(render('[site](https://example.test/a)'), '<p>site (https://example.test/a)</p>')
        self.assertEqual(render('[*guide*](https://example.test/g)'),
                         '<p><em>guide</em> (https://example.test/g)</p>')

    def test_images_never_load(self):
        html = render('![tracking pixel](https://tracker.test/p.png?id=1)')
        self.assertNotIn('<img', html)
        self.assertNotIn('src=', html)
        self.assertEqual(html, '<p>tracking pixel (https://tracker.test/p.png?id=1)</p>')

    def test_entities_are_escaped_again(self):
        self.assertEqual(render('&lt;b&gt; &amp; "q" \'s\''),
                         '<p>&amp;lt;b&amp;gt; &amp;amp; &quot;q&quot; &#x27;s&#x27;</p>')

    def test_markup_in_code_and_tables_is_escaped(self):
        html = render('`<b>`\n\n| <i>a</i> |\n|---|\n| <svg onload=x> |')
        self.assertNotIn('<b>', html)
        self.assertNotIn('<i>', html)
        self.assertNotIn('<svg', html)

    def test_control_and_bidirectional_characters_are_removed(self):
        source = 'a\x00b\x07c\x1b[31md\x7fe\x85f‮g⁦h‏i؜j\tk'
        self.assertEqual(clean_text(source), 'abc[31mdefghij\tk')
        self.assertEqual(render('x‮y\r\nz'), '<p>xy<br>\nz</p>')

    def test_nesting_and_size_are_bounded(self):
        self.assertIn('<blockquote>' * 3, render('>' * 10 + ' deep'))
        self.assertNotIn('<blockquote>' * 4, render('> > > > > deep'))
        self.assertLessEqual(len(render('a' * (MAX_SOURCE_CHARS + 500))), MAX_SOURCE_CHARS + 7)
        render('*' * 5000 + '_' * 5000 + '[' * 2000)
