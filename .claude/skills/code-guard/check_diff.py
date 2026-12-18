"""List a diff's files and fail when it adds a code comment."""

import io
import re
import subprocess
import sys
import tokenize

C_STYLE = re.compile(r"(^|\s)//|/\*|^\s*\*(/|\s|$)|<!--")
CSS = re.compile(r"/\*|^\s*\*(/|\s|$)")
HASH = re.compile(r"(^|\s)#(?!!)")
HTML = re.compile(r"<!--|^\s*//")
PATTERNS = {
    ".js": C_STYLE, ".mjs": C_STYLE, ".ts": C_STYLE, ".tsx": C_STYLE, ".jsx": C_STYLE,
    ".css": CSS, ".html": HTML, ".sh": HASH, ".yml": HASH, ".yaml": HASH, ".tf": HASH,
    ".toml": HASH, "Dockerfile": HASH,
}


def git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


def python_comments(source: str) -> set[int]:
    tokens = tokenize.generate_tokens(io.StringIO(source).readline)
    return {t.start[0] for t in tokens if t.type == tokenize.COMMENT and not t.string.startswith("#!")}


def main() -> int:
    if len(sys.argv) > 2 or (len(sys.argv) == 2 and "..." not in sys.argv[1]):
        print("usage: check_diff.py [BASE...HEAD]  (default: staged changes)")
        return 2
    refs = sys.argv[1:] or ["--cached"]
    side = refs[0].split("...")[1] or "HEAD" if sys.argv[1:] else ""
    root = git("rev-parse", "--show-toplevel").strip()
    diff = git("-C", root, "-c", "core.quotepath=off", "diff", "--no-ext-diff", "--no-color",
               "--src-prefix=a/", "--dst-prefix=b/", "-U0", *refs)
    files, found = [], []
    path, number, commented, in_header = None, 0, set(), False
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            path, in_header = None, True
        elif in_header and line.startswith("+++ b/"):
            path = line[6:].rstrip("\t")
            files.append(path)
            commented = python_comments(git("show", f"{side}:{path}")) if path.endswith(".py") else set()
        elif line.startswith("@@"):
            in_header = False
            number = int(re.search(r"\+(\d+)", line).group(1))
        elif line.startswith("+") and path and not in_header:
            pattern = next((p for suffix, p in PATTERNS.items() if path.endswith(suffix)), None)
            if number in commented or (pattern and pattern.search(line[1:])):
                found.append(f"{path}:{number}: {line[1:].strip()[:100]}")
            number += 1
    print(f"files: {len(files)}", *files, sep="\n  ")
    print(f"added comment lines: {len(found)}", *found, sep="\n  ")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
