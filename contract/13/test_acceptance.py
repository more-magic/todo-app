import re
import unittest
from pathlib import Path

ROOT = Path.cwd()
AGENTS = ROOT / 'AGENTS.md'
CLAUDE = ROOT / 'CLAUDE.md'
LINK_RE = re.compile(r'\[([^\]]+)\]\(([^)\s]+)\)')

REQUIRED = {
    'vision': 'docs/vision.md',
    'architecture': 'docs/architecture/system.md',
    'decision policy': 'docs/process/decision-log.md',
    'adr index': 'docs/adr/README.md',
}


def read(path):
    if not path.is_file():
        raise AssertionError('missing file: %s' % path.name)
    return path.read_text(encoding='utf-8')


def links():
    return LINK_RE.findall(read(AGENTS))


def targets():
    out = []
    for _, t in links():
        t = t.split('#', 1)[0]
        if t.startswith('./'):
            t = t[2:]
        out.append(t)
    return out


class AgentsContract(unittest.TestCase):
    def test_01_agents_md_exists(self):
        self.assertTrue(read(AGENTS).strip(), 'AGENTS.md is empty')

    def test_02_claude_md_is_only_import(self):
        text = read(CLAUDE)
        self.assertIn(text, ('@AGENTS.md', '@AGENTS.md\n'),
                      'CLAUDE.md must be exactly @AGENTS.md, got %r' % text)

    def _has(self, key):
        self.assertIn(REQUIRED[key], targets(),
                      'AGENTS.md lacks a link to %s' % REQUIRED[key])

    def test_03_links_vision(self):
        self._has('vision')

    def test_04_links_architecture(self):
        self._has('architecture')

    def test_05_links_decision_policy(self):
        self._has('decision policy')

    def test_06_links_adr_index(self):
        self._has('adr index')

    def test_07_links_relative_and_resolve(self):
        found = links()
        self.assertTrue(found, 'AGENTS.md has no Markdown links')
        for _, raw in found:
            self.assertFalse(re.match(r'^[a-zA-Z][a-zA-Z0-9+.-]*:', raw),
                             'not relative: ' + raw)
            self.assertFalse(raw.startswith('/'), 'not relative: ' + raw)
            path = raw.split('#', 1)[0]
            self.assertTrue(path, 'empty path in link: ' + raw)
            self.assertTrue((ROOT / path).exists(), 'broken link: ' + raw)

    def test_08_each_link_explained(self):
        items = [l for l in read(AGENTS).splitlines()
                 if LINK_RE.search(l)]
        self.assertTrue(items, 'no link lines')
        for line in items:
            self.assertRegex(line.strip(), r'^([-*]|\d+\.)\s',
                             'link not in a list item: ' + line)
            rest = LINK_RE.sub('', line)
            words = re.findall(r'[A-Za-z]{2,}', rest)
            self.assertGreaterEqual(len(words), 3,
                                    'link lacks explanation: ' + line)

    def test_09_compact(self):
        lines = read(AGENTS).splitlines()
        self.assertLessEqual(len(lines), 30, 'AGENTS.md too long')
        extra = set(targets()) - set(REQUIRED.values())
        self.assertFalse(extra, 'unexpected links: %s' % sorted(extra))

    def test_10_linked_documents_still_exist(self):
        for t in REQUIRED.values():
            self.assertTrue((ROOT / t).is_file(), 'missing ' + t)


if __name__ == '__main__':
    unittest.main()
