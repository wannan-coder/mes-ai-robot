from __future__ import annotations

import asyncio
from pathlib import Path

from models.troubleshooting_models import CodeSearchHit


class CodeSearchTool:
    """Read-only code search over configured local roots."""

    def __init__(self, roots: list[str], max_hits: int = 20):
        self.roots = [Path(root).resolve() for root in roots if root]
        self.max_hits = max_hits

    async def search_many(self, queries: list[str]) -> list[CodeSearchHit]:
        hits: list[CodeSearchHit] = []
        seen: set[tuple[str, int, str]] = set()

        for query in queries:
            if not query:
                continue
            for hit in await self.search(query):
                key = (hit.path, hit.line, hit.preview)
                if key in seen:
                    continue
                seen.add(key)
                hits.append(hit)
                if len(hits) >= self.max_hits:
                    return hits

        return hits

    async def search(self, query: str) -> list[CodeSearchHit]:
        if not self.roots:
            return []

        rg_hits = await self._search_with_rg(query)
        if rg_hits:
            return rg_hits[: self.max_hits]
        return await asyncio.to_thread(self._search_with_python, query)

    async def _search_with_rg(self, query: str) -> list[CodeSearchHit]:
        hits: list[CodeSearchHit] = []
        for root in self.roots:
            if not root.exists():
                continue
            try:
                proc = await asyncio.create_subprocess_exec(
                    "rg",
                    "--line-number",
                    "--fixed-strings",
                    "--no-heading",
                    "--glob",
                    "!*.pyc",
                    query,
                    str(root),
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.DEVNULL,
                )
                stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=5)
            except (FileNotFoundError, TimeoutError, asyncio.TimeoutError):
                return []

            if proc.returncode not in (0, 1):
                continue

            for raw_line in stdout.decode("utf-8", errors="replace").splitlines():
                hit = self._parse_rg_line(raw_line)
                if hit:
                    hits.append(hit)
                    if len(hits) >= self.max_hits:
                        return hits
        return hits

    def _search_with_python(self, query: str) -> list[CodeSearchHit]:
        hits: list[CodeSearchHit] = []
        for root in self.roots:
            if not root.exists():
                continue
            for path in root.rglob("*"):
                if not path.is_file() or path.suffix in {".pyc", ".pyo", ".png", ".jpg", ".jpeg", ".gif"}:
                    continue
                try:
                    for line_no, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                        if query in line:
                            hits.append(
                                CodeSearchHit(
                                    path=str(path),
                                    line=line_no,
                                    preview=line.strip()[:240],
                                )
                            )
                            if len(hits) >= self.max_hits:
                                return hits
                except OSError:
                    continue
        return hits

    @staticmethod
    def _parse_rg_line(raw_line: str) -> CodeSearchHit | None:
        parts = raw_line.split(":", 2)
        if len(parts) != 3:
            return None
        path, line_no, preview = parts
        try:
            line = int(line_no)
        except ValueError:
            return None
        return CodeSearchHit(path=path, line=line, preview=preview.strip()[:240])
