"""Persistent floor plan storage under Data/FloorPlans/."""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from rfatlas.archives import write_manifest
from rfatlas.floorplans.models import FloorPlanDocument, new_document, new_id
from rfatlas.floorplans.paths import (
    ensure_floorplans_root,
    plan_assets_dir,
    plan_dir,
    plan_json_path,
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


class FloorPlanStore:

    def __init__(self) -> None:
        ensure_floorplans_root()

    def list_plans(self) -> list[FloorPlanDocument]:
        root = ensure_floorplans_root()
        docs: list[FloorPlanDocument] = []
        for child in sorted(root.iterdir()):
            if not child.is_dir():
                continue
            path = child / "plan.json"
            if not path.is_file():
                continue
            try:
                docs.append(self.load(child.name))
            except (json.JSONDecodeError, KeyError, TypeError):
                continue
        docs.sort(key=lambda d: d.updated_at, reverse=True)
        return docs

    def load(self, plan_id: str) -> FloorPlanDocument:
        data = json.loads(plan_json_path(plan_id).read_text(encoding="utf-8"))
        return FloorPlanDocument.from_dict(data)

    def save(self, doc: FloorPlanDocument) -> None:
        doc.updated_at = _utc_now_iso()
        pdir = plan_dir(doc.plan_id)
        pdir.mkdir(parents=True, exist_ok=True)
        plan_assets_dir(doc.plan_id).mkdir(exist_ok=True)
        _atomic_write_json(plan_json_path(doc.plan_id), doc.to_dict())

    def create(self, *, title: str = "New property") -> FloorPlanDocument:
        doc = new_document(title=title)
        self.save(doc)
        return doc

    def delete(self, plan_id: str) -> None:
        target = plan_dir(plan_id)
        if target.is_dir():
            shutil.rmtree(target)

    def rename_plan(self, plan_id: str, title: str) -> FloorPlanDocument:
        doc = self.load(plan_id)
        doc.title = title.strip() or doc.title
        self.save(doc)
        return doc

    def duplicate(self, plan_id: str) -> FloorPlanDocument:
        src = self.load(plan_id)
        copy_doc = src.deep_copy()
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        copy_doc.plan_id = f"floorplan_{stamp}_{uuid.uuid4().hex[:8]}"
        copy_doc.title = f"{src.title} (copy)"
        copy_doc.created_at = _utc_now_iso()
        dest_dir = plan_dir(copy_doc.plan_id)
        dest_dir.mkdir(parents=True)
        plan_assets_dir(copy_doc.plan_id).mkdir()
        src_assets = plan_assets_dir(plan_id)
        if src_assets.is_dir():
            for asset in src_assets.iterdir():
                if asset.is_file():
                    shutil.copy2(asset, plan_assets_dir(copy_doc.plan_id) / asset.name)
        if copy_doc.floors:
            for floor in copy_doc.floors:
                floor.floor_id = new_id("floor")
                for room in floor.rooms:
                    room.room_id = new_id("room")
                for wall in floor.walls:
                    wall.wall_id = new_id("wall")
                for opening in floor.openings:
                    opening.opening_id = new_id("open")
                for ap in floor.access_points:
                    ap.ap_id = new_id("ap")
        self.save(copy_doc)
        return copy_doc

    def import_background(
        self, plan_id: str, source_image: Path, *, filename: str | None = None
    ) -> Path:
        assets = plan_assets_dir(plan_id)
        assets.mkdir(parents=True, exist_ok=True)
        name = filename or source_image.name
        dest = assets / name
        shutil.copy2(source_image, dest)
        return dest

    def export_archive(self, plan_id: str, dest_zip: Path) -> None:
        src = plan_dir(plan_id)
        dest_zip.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(dest_zip, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(
                "rfatlas_archive.json",
                json.dumps(write_manifest("floorplan", {"plan_id": plan_id}), indent=2) + "\n",
            )
            for path in src.rglob("*"):
                if path.is_file():
                    zf.write(path, path.relative_to(src.parent).as_posix())

    def export_json(self, plan_id: str, dest: Path) -> None:
        doc = self.load(plan_id)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(
            json.dumps(doc.to_dict(), indent=2) + "\n", encoding="utf-8"
        )

    def import_archive(self, source_zip: Path) -> FloorPlanDocument:
        source_zip = Path(source_zip)
        if not source_zip.is_file():
            raise FileNotFoundError(f"Floor plan archive not found: {source_zip}")
        if source_zip.stat().st_size > 100 * 1024 * 1024:
            raise ValueError("Floor plan archive is larger than 100 MB")

        with zipfile.ZipFile(source_zip) as zf:
            members = [_safe_zip_member(info) for info in zf.infolist()]
            seen: set[str] = set()
            for name, _is_dir in members:
                key = name.rstrip("/")
                if key and key in seen:
                    raise ValueError(f"Archive contains a duplicate member: {name}")
                if key:
                    seen.add(key)
            plan_members = [
                name
                for name, is_dir in members
                if not is_dir and (name == "plan.json" or name.endswith("/plan.json"))
            ]
            if len(plan_members) != 1:
                raise ValueError("Archive must contain exactly one plan.json")
            plan_member = plan_members[0]
            prefix = plan_member[: -len("plan.json")]
            if prefix not in {"",} and prefix.count("/") != 1:
                raise ValueError("Archive layout is not a RF Atlas floor plan export")
            extracted: dict[str, bytes] = {}
            total = 0
            for info, (name, is_dir) in zip(zf.infolist(), members):
                if is_dir:
                    continue
                if name in {"rfatlas_archive.json", "wrdt_archive.json"}:
                    continue
                if prefix and not name.startswith(prefix):
                    raise ValueError("Archive contains files outside the floor plan")
                if not prefix and "/" in name:
                    raise ValueError("Archive contains files outside the floor plan")
                data = zf.read(info)
                total += len(data)
                if total > 100 * 1024 * 1024:
                    raise ValueError("Floor plan archive expands beyond 100 MB")
                extracted[name] = data

        try:
            payload = json.loads(extracted[plan_member].decode("utf-8"))
            doc = FloorPlanDocument.from_dict(payload)
        except (KeyError, TypeError, ValueError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError(f"Archive plan.json is not a valid floor plan: {exc}") from exc

        plan_id = doc.plan_id.strip()
        if not _SAFE_PLAN_ID.fullmatch(plan_id) or plan_dir(plan_id).exists():
            plan_id = new_id("floorplan")
            doc.plan_id = plan_id

        dest = plan_dir(plan_id)
        tmp_root = Path(tempfile.mkdtemp(prefix="rfatlas_fp_import_"))
        try:
            tmp_plan = tmp_root / plan_id
            tmp_plan.mkdir()
            (tmp_plan / "assets").mkdir()
            for name, data in extracted.items():
                relative = name[len(prefix) :] if prefix else name
                if not relative or relative.endswith("/"):
                    continue
                target = (tmp_plan / relative).resolve()
                if not str(target).startswith(str(tmp_plan.resolve()) + os.sep) and target != tmp_plan.resolve():
                    raise ValueError("Archive member escaped the import directory")
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
            _atomic_write_json(tmp_plan / "plan.json", doc.to_dict())
            if dest.exists():
                raise ValueError("Refusing to overwrite an existing floor plan")
            shutil.move(str(tmp_plan), str(dest))
        finally:
            shutil.rmtree(tmp_root, ignore_errors=True)
        return self.load(plan_id)


_SAFE_PLAN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")


def _safe_zip_member(info: zipfile.ZipInfo) -> tuple[str, bool]:
    from rfatlas.archives import safe_zip_member

    return safe_zip_member(info)