"""PyInstaller entry point for typi3t-client.exe.

Frozen builds cannot use ``python -m typi3t_client`` (relative imports need a
package), so this wrapper imports the package's CLI explicitly.
"""

from typi3t_client.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
