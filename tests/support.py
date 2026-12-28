"""Fixtures for isolated pack tests. Only the stdlib is required."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT/'vendor') not in sys.path:
    sys.path.insert(0, str(ROOT/'vendor'))

class Sandbox:
    def __init__(self, tempdir, tools=None):
        self.root = ROOT
        self.workspace = Path(tempdir).resolve()
        self.output = self.workspace / 'out'
        self.output.mkdir(exist_ok=True)
        self.tools = tools or {}
    def file(self, value):
        p = (self.workspace / value).resolve()
        if not p.is_relative_to(self.workspace) or not p.is_file():
            raise ValueError("Invalid file")
        return p
    def directory(self, value):
        p = (self.workspace / value).resolve()
        if not p.is_relative_to(self.workspace) or not p.is_dir():
            raise ValueError("Invalid directory")
        return p
    def out(self, value):
        if Path(value).name != value or value in ('', '.', '..'):
            raise ValueError("Simple basename required")
        return self.output/value
    def tool(self, name):
        if name not in self.tools:
            raise RuntimeError(f"{name} not configured")
        return Path(self.tools[name])
