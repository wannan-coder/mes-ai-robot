from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class SkillPack:
    """Read-only representation of a local skill directory."""

    name: str
    path: Path
    system_prompt: str
    references: dict[str, str] = field(default_factory=dict)
    report_template: str = ""
    prompt_template: str = ""


class SkillPackLoader:
    """Loads a local skill as text assets without executing anything."""

    def load(self, skill_path: str | Path, name: str | None = None) -> SkillPack:
        path = Path(skill_path).expanduser().resolve()
        if not path.exists():
            raise FileNotFoundError(f"Skill path does not exist: {path}")
        if not path.is_dir():
            raise NotADirectoryError(f"Skill path is not a directory: {path}")

        skill_md = self._read_optional(path / "SKILL.md")
        references = {
            "checklist": self._read_optional(path / "references" / "checklist.md"),
            "platforms": self._read_optional(path / "references" / "platforms.md"),
            "query_patterns": self._read_optional(path / "references" / "query-patterns.md"),
        }

        return SkillPack(
            name=name or path.name,
            path=path,
            system_prompt=skill_md,
            references={key: value for key, value in references.items() if value},
            report_template=self._read_optional(path / "assets" / "triage-report-template.md"),
            prompt_template=self._read_optional(path / "assets" / "prompt-template.md"),
        )

    @staticmethod
    def _read_optional(path: Path) -> str:
        if not path.exists() or not path.is_file():
            return ""
        return path.read_text(encoding="utf-8", errors="replace")

