"""Check local documentation navigation when guides are moved or removed."""

from pathlib import Path
import re
import subprocess
import unittest
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parents[1]


def prose(text):
    return re.sub(r"^(`{3,}|~{3,}).*?^\1[^\n]*$", "", text,
                  flags=re.MULTILINE | re.DOTALL)


def anchors(text):
    result = set()
    counts = {}
    for heading in re.findall(r"^#{1,6}\s+(.+?)\s*#*\s*$", prose(text), re.MULTILINE):
        base = re.sub(r"[^\w -]", "", heading.lower()).replace(" ", "-")
        count = counts.get(base, 0)
        result.add(f"{base}-{count}" if count else base)
        counts[base] = count + 1
    result.update(re.findall(r'\bid=["\']([^"\']+)["\']', text))
    return result


class DocumentationTest(unittest.TestCase):
    def test_local_links_and_anchors_resolve(self):
        names = subprocess.check_output(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z",
             "--", "*.md"], cwd=ROOT, text=True,
        ).split("\0")
        for name in filter(None, names):
            source = ROOT / name
            if name.startswith("docs/mockups/") or not source.is_file():
                continue
            for target in re.findall(r"\[[^\]\n]*\]\(([^)\n]+)\)", prose(source.read_text())):
                target = target.strip().removeprefix("<").removesuffix(">")
                url = urlsplit(target)
                if url.scheme or url.netloc:
                    continue
                destination = (source.parent / unquote(url.path)).resolve() if url.path else source
                with self.subTest(source=name, target=target):
                    self.assertTrue(destination.exists(), f"Missing local target: {destination}")
                    if url.fragment and destination.is_file() and destination.suffix == ".md":
                        self.assertIn(unquote(url.fragment), anchors(destination.read_text()))
