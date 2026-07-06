from __future__ import annotations

import asyncio
from collections.abc import Sequence


class SubprocessCliRunner:
    async def run(
        self,
        args: Sequence[str],
        input_text: str | None = None,
        timeout_seconds: float = 30,
    ) -> tuple[int, str, str]:
        process = await asyncio.create_subprocess_exec(
            *[str(arg) for arg in args],
            stdin=asyncio.subprocess.PIPE if input_text is not None else None,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(input_text.encode("utf-8") if input_text is not None else None),
                timeout=timeout_seconds,
            )
        except TimeoutError:
            process.kill()
            await process.wait()
            raise
        return (
            int(process.returncode or 0),
            stdout.decode("utf-8", errors="replace"),
            stderr.decode("utf-8", errors="replace"),
        )
