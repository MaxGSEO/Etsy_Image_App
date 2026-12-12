import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from PIL import Image

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get("DATA_DIR", str(BASE_DIR))).resolve()
DB_PATH = DATA_DIR / "studio.db"
OUTPUTS_DIR = DATA_DIR / "outputs"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def init_db() -> None:
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    with get_conn() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS images (
                id TEXT PRIMARY KEY,
                root_id TEXT NOT NULL,
                parent_id TEXT,
                version_number INTEGER NOT NULL DEFAULT 1,
                label TEXT NOT NULL DEFAULT '',
                operation TEXT NOT NULL DEFAULT 'upload',
                prompt TEXT NOT NULL DEFAULT '',
                component_title TEXT NOT NULL DEFAULT '',
                model TEXT NOT NULL DEFAULT '',
                image_size TEXT NOT NULL DEFAULT '',
                width INTEGER NOT NULL DEFAULT 0,
                height INTEGER NOT NULL DEFAULT 0,
                transparent INTEGER NOT NULL DEFAULT 0,
                estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
                components_json TEXT,
                flagged INTEGER NOT NULL DEFAULT 0,
                review_status TEXT NOT NULL DEFAULT 'pending',
                rating INTEGER NOT NULL DEFAULT 0,
                review_note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_images_root ON images(root_id, version_number)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_images_created ON images(created_at DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_images_review ON images(flagged, review_status, rating)")
        conn.commit()

    sync_untracked_outputs()


def sync_untracked_outputs() -> None:
    """Import any existing PNG/JPG files in outputs/ that are not yet recorded in SQLite."""
    with get_conn() as conn:
        existing_ids = {row["id"] for row in conn.execute("SELECT id FROM images").fetchall()}
        for file_path in sorted(OUTPUTS_DIR.iterdir(), key=lambda p: p.stat().st_mtime):
            if not file_path.is_file():
                continue
            if file_path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp"):
                continue
            img_id = file_path.name
            if img_id in existing_ids:
                continue
            try:
                with Image.open(file_path) as im:
                    w, h = im.size
                    has_alpha = im.mode in ("RGBA", "LA")
            except Exception:
                continue

            prefix = img_id.split("_", 1)[0].lower()
            op_map = {
                "upload": ("upload", "Uploaded photo"),
                "gen": ("generate", "Generated photo"),
                "edit": ("hard_mask", "Saved edit"),
                "cutout": ("cutout", "RGBA cutout"),
            }
            op, lbl = op_map.get(prefix, ("upload", img_id))
            mtime_iso = datetime.fromtimestamp(file_path.stat().st_mtime, tz=timezone.utc).isoformat(timespec="seconds")

            conn.execute(
                """
                INSERT OR IGNORE INTO images (
                    id, root_id, parent_id, version_number, label, operation,
                    width, height, transparent, created_at
                ) VALUES (?, ?, NULL, 1, ?, ?, ?, ?, ?, ?)
                """,
                (img_id, img_id, lbl, op, w, h, 1 if has_alpha else 0, mtime_iso),
            )
        conn.commit()


def _row_to_dict(row: sqlite3.Row, version_count: Optional[int] = None) -> Dict[str, Any]:
    d = dict(row)
    d["image_id"] = d["id"]
    d["url"] = f"/api/outputs/{d['id']}"
    d["flagged"] = bool(d["flagged"])
    d["transparent"] = bool(d["transparent"])
    d["approved"] = d["review_status"] == "approved"
    d["has_components"] = bool(d.get("components_json"))
    d.pop("components_json", None)
    if version_count is not None:
        d["version_count"] = version_count
    return d


def create_image_record(
    image_id: str,
    width: int,
    height: int,
    label: str,
    operation: str,
    parent_id: Optional[str] = None,
    prompt: str = "",
    component_title: str = "",
    model: str = "",
    image_size: str = "",
    transparent: bool = False,
    estimated_cost_usd: float = 0.0,
) -> Dict[str, Any]:
    with get_conn() as conn:
        root_id = image_id
        version_number = 1

        if parent_id:
            parent = conn.execute("SELECT root_id FROM images WHERE id = ?", (parent_id,)).fetchone()
            if parent:
                root_id = parent["root_id"]
                max_v = conn.execute(
                    "SELECT COALESCE(MAX(version_number), 0) AS mv FROM images WHERE root_id = ?",
                    (root_id,),
                ).fetchone()["mv"]
                version_number = int(max_v) + 1

        now = _now_iso()
        conn.execute(
            """
            INSERT INTO images (
                id, root_id, parent_id, version_number, label, operation,
                prompt, component_title, model, image_size,
                width, height, transparent, estimated_cost_usd, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                image_id,
                root_id,
                parent_id,
                version_number,
                label,
                operation,
                prompt,
                component_title,
                model,
                image_size,
                width,
                height,
                1 if transparent else 0,
                float(estimated_cost_usd or 0.0),
                now,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM images WHERE id = ?", (image_id,)).fetchone()
        cnt = conn.execute("SELECT COUNT(*) AS c FROM images WHERE root_id = ?", (root_id,)).fetchone()["c"]
        return _row_to_dict(row, version_count=cnt)


def get_image_record(image_id: str) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM images WHERE id = ?", (image_id,)).fetchone()
        if not row:
            return None
        cnt = conn.execute("SELECT COUNT(*) AS c FROM images WHERE root_id = ?", (row["root_id"],)).fetchone()["c"]
        return _row_to_dict(row, version_count=cnt)


def get_cached_components(image_id: str) -> Optional[List[Dict[str, Any]]]:
    with get_conn() as conn:
        row = conn.execute("SELECT components_json FROM images WHERE id = ?", (image_id,)).fetchone()
        if row and row["components_json"]:
            try:
                return json.loads(row["components_json"])
            except Exception:
                return None
    return None


def save_cached_components(image_id: str, components: List[Dict[str, Any]]) -> None:
    with get_conn() as conn:
        conn.execute(
            "UPDATE images SET components_json = ? WHERE id = ?",
            (json.dumps(components, ensure_ascii=False), image_id),
        )
        conn.commit()


def list_images(
    flagged_only: bool = False,
    review_status: str = "all",
    min_rating: int = 0,
    root_id: Optional[str] = None,
    search: str = "",
    latest_per_group: bool = False,
) -> Dict[str, Any]:
    with get_conn() as conn:
        # Version counts per root_id
        counts = {
            r["root_id"]: r["c"]
            for r in conn.execute("SELECT root_id, COUNT(*) AS c FROM images GROUP BY root_id").fetchall()
        }

        # Global stats (unfiltered)
        stats_row = conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                COUNT(DISTINCT root_id) AS groups,
                SUM(CASE WHEN flagged = 1 THEN 1 ELSE 0 END) AS flagged,
                SUM(CASE WHEN review_status = 'approved' THEN 1 ELSE 0 END) AS approved,
                SUM(CASE WHEN rating = 3 THEN 1 ELSE 0 END) AS rating_3,
                COALESCE(SUM(estimated_cost_usd), 0.0) AS total_cost_usd
            FROM images
            """
        ).fetchone()

        clauses = ["1=1"]
        params: List[Any] = []

        if flagged_only:
            clauses.append("flagged = 1")
        if review_status in ("pending", "approved", "rejected"):
            clauses.append("review_status = ?")
            params.append(review_status)
        if min_rating > 0:
            clauses.append("rating >= ?")
            params.append(min_rating)
        if root_id:
            clauses.append("root_id = ?")
            params.append(root_id)
        if search.strip():
            like = f"%{search.strip()}%"
            clauses.append("(label LIKE ? OR prompt LIKE ? OR review_note LIKE ? OR component_title LIKE ?)")
            params.extend([like, like, like, like])

        if latest_per_group:
            clauses.append(
                """
                version_number = (
                    SELECT MAX(i2.version_number) FROM images i2 WHERE i2.root_id = images.root_id
                )
                """
            )

        order = "version_number ASC" if root_id else "created_at DESC"
        sql = f"SELECT * FROM images WHERE {' AND '.join(clauses)} ORDER BY {order}"
        rows = conn.execute(sql, params).fetchall()
        items = [_row_to_dict(r, version_count=counts.get(r["root_id"], 1)) for r in rows]

        return {
            "images": items,
            "stats": {
                "total": int(stats_row["total"] or 0),
                "groups": int(stats_row["groups"] or 0),
                "flagged": int(stats_row["flagged"] or 0),
                "approved": int(stats_row["approved"] or 0),
                "rating_3": int(stats_row["rating_3"] or 0),
                "total_cost_usd": round(float(stats_row["total_cost_usd"] or 0.0), 4),
            },
        }


def get_version_lineage(image_id: str) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute("SELECT root_id FROM images WHERE id = ?", (image_id,)).fetchone()
        if not row:
            return []
        root_id = row["root_id"]
        rows = conn.execute(
            "SELECT * FROM images WHERE root_id = ? ORDER BY version_number ASC, created_at ASC",
            (root_id,),
        ).fetchall()
        cnt = len(rows)
        return [_row_to_dict(r, version_count=cnt) for r in rows]


def update_review(
    image_id: str,
    flagged: Optional[bool] = None,
    review_status: Optional[str] = None,
    rating: Optional[int] = None,
    review_note: Optional[str] = None,
    label: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    updates: List[str] = []
    params: List[Any] = []

    if flagged is not None:
        updates.append("flagged = ?")
        params.append(1 if flagged else 0)
    if review_status is not None:
        if review_status not in ("pending", "approved", "rejected"):
            raise ValueError("Invalid review_status.")
        updates.append("review_status = ?")
        params.append(review_status)
    if rating is not None:
        if rating < 0 or rating > 3:
            raise ValueError("rating must be between 0 and 3.")
        updates.append("rating = ?")
        params.append(int(rating))
    if review_note is not None:
        updates.append("review_note = ?")
        params.append(review_note.strip())
    if label is not None and label.strip():
        updates.append("label = ?")
        params.append(label.strip())

    if not updates:
        return get_image_record(image_id)

    params.append(image_id)
    with get_conn() as conn:
        cur = conn.execute(f"UPDATE images SET {', '.join(updates)} WHERE id = ?", params)
        if cur.rowcount == 0:
            return None
        conn.commit()
    return get_image_record(image_id)


def delete_image_record(image_id: str) -> bool:
    with get_conn() as conn:
        row = conn.execute("SELECT id, root_id FROM images WHERE id = ?", (image_id,)).fetchone()
        if not row:
            return False

        # If deleting a root that has children, promote earliest remaining child to root_id
        children = conn.execute(
            "SELECT id FROM images WHERE root_id = ? AND id != ? ORDER BY version_number ASC",
            (row["root_id"], image_id),
        ).fetchall()
        if row["root_id"] == image_id and children:
            new_root = children[0]["id"]
            conn.execute("UPDATE images SET root_id = ? WHERE root_id = ?", (new_root, image_id))
            conn.execute("UPDATE images SET parent_id = NULL WHERE id = ?", (new_root,))

        conn.execute("UPDATE images SET parent_id = NULL WHERE parent_id = ?", (image_id,))
        conn.execute("DELETE FROM images WHERE id = ?", (image_id,))
        conn.commit()

    file_path = OUTPUTS_DIR / image_id
    if file_path.exists():
        try:
            file_path.unlink()
        except Exception:
            pass
    return True
