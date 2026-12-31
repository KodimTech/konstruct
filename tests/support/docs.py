"""The texts for people: the README and the guides, and how to cut them."""
import re
import subprocess

from support.base import ROOT


def files():
    """What GitHub will have, with its exact case: also what has no commit yet."""
    out = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=ROOT, check=True, capture_output=True, text=True).stdout
    return {name for name in out.split("\0") if name and (ROOT / name).is_file()}


def documents():
    """{path: text} of the README and of every guide."""
    names = sorted(n for n in files() if n == "README.md" or (n.startswith("docs/") and n.endswith(".md")))
    return {n: (ROOT / n).read_text() for n in names}


def sections(text):
    """A document, cut at its headings."""
    return re.split(r"(?m)^(?=##+ )", text)


def blocks(text):
    """Its blocks of code, as somebody copies them."""
    return [re.sub(rf"(?m)^{indent}", "", body) for indent, body in re.findall(r"(?ms)^([ \t]*)```\w*\n(.*?)^[ \t]*```", text)]


def prose(text):
    """Without its blocks of code."""
    return re.sub(r"(?ms)^[ \t]*```.*?^[ \t]*```[ \t]*$", "", text)
