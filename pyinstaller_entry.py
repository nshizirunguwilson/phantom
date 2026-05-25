"""PyInstaller entry point — uses an absolute import so the binary builds
cleanly (phantom/main.py itself relies on package-relative imports)."""

from phantom.main import cli

if __name__ == "__main__":
    cli()
