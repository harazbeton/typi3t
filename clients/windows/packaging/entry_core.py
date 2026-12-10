"""PyInstaller entry point for typi3t-core.exe.

Frozen builds cannot use ``python -m voicecore`` (relative imports need a
package), so this wrapper imports the package's CLI explicitly.
"""

from voicecore.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
