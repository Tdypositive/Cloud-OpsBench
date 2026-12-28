"""Check module resolution and local links without importing experiment launchers."""
import ast
from importlib.machinery import PathFinder
from pathlib import Path
import re
import sys
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "runtime"))
from rca_layout import module_files, pythonpath


def main():
    import os
    paths = pythonpath(tests=True).split(os.pathsep)
    sources = module_files(ROOT)
    for name, file in sources.items():
        ast.parse(file.read_bytes(), filename=str(file))
        spec = PathFinder.find_spec(name, paths)
        if not spec or Path(spec.origin).resolve() != file:
            raise ValueError(f"Unreachable module {file}")
    count = 0
    for document in ROOT.rglob("*.md"):
        for link in re.findall(r'\]\(([^)\n]+)\)', document.read_text(encoding="utf-8")):
            url = urlsplit(link)
            if url.scheme or url.netloc or not url.path:
                continue
            target = document.parent / unquote(url.path)
            if not target.exists():
                raise ValueError(f"{document}: broken link {link}")
            count += 1
    print(f"{len(sources)} modules resolved, {count} local paths checked")


if __name__ == "__main__":
    main()
