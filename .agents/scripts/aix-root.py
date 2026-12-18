#!/usr/bin/env python3
"""aix-root.py — print the workspace root (the dir that contains .agents/).

cwd-independent: used by workflows/agents so paths resolve no matter where they run.
Cross-platform port of aix-root.sh (stdlib only). Usage: aix-root.py [START_DIR]
"""
import os
import sys


def main() -> int:
    d = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 and sys.argv[1] else os.getcwd())
    while True:
        if os.path.isdir(os.path.join(d, ".agents")):
            print(d)
            return 0
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    print("aix-root.py: workspace root (a dir containing .agents/) not found", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
