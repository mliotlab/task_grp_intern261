"""Atomic JSON checkpoints and run-fingerprint verification for safe resume."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any
from uuid import uuid4

from eval.schemas import HarnessError, Result


def read_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError
        return value
    except (OSError, ValueError):
        raise HarnessError("Invalid or unreadable run checkpoint.") from None


def write_json(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with tmp.open("w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


class RunStore:
    def __init__(
        self, root: Path, identity: dict[str, Any], metadata: dict[str, Any], resume: bool
    ):
        self.root = root
        manifest_path = root / "manifest.json"
        if resume:
            self.manifest = read_json(manifest_path)
            if self.manifest.get("identity") != identity:
                raise HarnessError(
                    "Resume fingerprint mismatch: dataset, collection or config changed."
                )
        else:
            if root.exists() and any(root.iterdir()):
                raise HarnessError(
                    "Output directory is not empty; use --resume or a new directory."
                )
            self.manifest = {"identity": identity, "metadata": metadata}
            write_json(manifest_path, self.manifest)

    def load(self, question_id: str) -> Result | None:
        path = self.root / "results" / f"{question_id}.json"
        if not path.exists():
            return None
        try:
            return Result.model_validate(read_json(path))
        except ValueError:
            raise HarnessError("Invalid question result checkpoint.") from None

    def save(self, result: Result) -> None:
        write_json(
            self.root / "results" / f"{result.question.id}.json",
            result.model_dump(mode="json"),
        )
