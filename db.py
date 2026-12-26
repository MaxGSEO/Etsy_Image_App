import json
import os
import re
import sqlite3
import tempfile
from contextlib import closing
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


def sanitize_product_id(raw: Optional[str]) -> str:
    """Normalize a product SKU/ID into a clean filename-safe prefix."""
    if not raw:
        return ""
    cleaned = re.sub(r"\s+", "-", raw.strip())
    cleaned = re.sub(r"[^A-Za-z0-9_-]", "", cleaned)
    cleaned = re.sub(r"[-_]{2,}", "-", cleaned).strip("-_")
    return cleaned[:64]


def sanitize_filename_stem(raw: Optional[str]) -> str:
    """Normalize a user-provided filename (without extension) into a safe filename stem."""
    if not raw:
        return ""
    stem = raw.strip()
    if stem.lower().endswith(".png"):
        stem = stem[:-4]
    elif stem.lower().endswith(".jpg") or stem.lower().endswith(".jpeg"):
        stem = stem.rsplit(".", 1)[0]
    stem = re.sub(r"\s+", "_", stem.strip())
    stem = re.sub(r"[^A-Za-z0-9_-]", "", stem)
    stem = re.sub(r"[-_]{2,}", "_", stem).strip("-_")
    return stem[:96]


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def record_generation(row):
    with closing(get_conn()) as conn, conn:
        conn.execute("""
            INSERT INTO generation_receipts(id, started_at, receipt) VALUES(?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET receipt=excluded.receipt
        """, (row["id"], _now_iso(), json.dumps(row, allow_nan=False)))


def init_db() -> None:
    OUTPUTS_DIR.mkdir(parents=True, exist_ok=True)
    with closing(get_conn()) as conn, conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS generation_receipts (
            id TEXT PRIMARY KEY, started_at TEXT NOT NULL, receipt TEXT NOT NULL
        )""")
        # Preserve the legacy ledger before the first operation-journal migration.
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "etsy_attempts" in tables and "etsy_operations" not in tables:
            with tempfile.TemporaryDirectory(dir=DB_PATH.parent) as folder:
                snapshot = Path(folder) / "studio.before-operations.sqlite"
                with closing(sqlite3.connect(snapshot)) as copy, closing(sqlite3.connect(":memory:")) as restored:
                    conn.backup(copy)
                    copy.backup(restored)
                    if (restored.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
                            or restored.execute("PRAGMA foreign_key_check").fetchone()):
                        raise RuntimeError("Studio backup did not pass restore checks.")
                    if restored.execute("""SELECT 1 FROM etsy_attempts WHERE remote_id IS NOT NULL
                                           GROUP BY shop, remote_id HAVING COUNT(*) > 1""").fetchone():
                        raise RuntimeError("Resolve duplicate shop draft identities before migrating.")
                snapshot.replace(DB_PATH.with_name(snapshot.name))
                print("Studio pre-migration SQLite backup restored and verified.", flush=True)
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS images (
                id TEXT PRIMARY KEY,
                root_id TEXT NOT NULL,
                parent_id TEXT,
                version_number INTEGER NOT NULL DEFAULT 1,
                product_id TEXT NOT NULL DEFAULT '',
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

        # Lightweight schema migration for existing studio.db files
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(images)").fetchall()}
        if "product_id" not in cols:
            conn.execute("ALTER TABLE images ADD COLUMN product_id TEXT NOT NULL DEFAULT ''")

        conn.execute("CREATE INDEX IF NOT EXISTS idx_images_root ON images(root_id, version_number)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_images_created ON images(created_at DESC)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_images_review ON images(flagged, review_status, rating)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_images_product ON images(product_id)")
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS listing_keyword_fit (
                product_id TEXT NOT NULL, context TEXT NOT NULL, phrase TEXT NOT NULL,
                assessment TEXT NOT NULL, PRIMARY KEY(product_id, phrase)
            );
            CREATE TABLE IF NOT EXISTS listing_versions (
                id TEXT NOT NULL, revision INTEGER NOT NULL, name TEXT NOT NULL,
                body TEXT NOT NULL, saved_at TEXT NOT NULL,
                PRIMARY KEY (id, revision)
            );
            CREATE TABLE IF NOT EXISTS etsy_attempts (
                shop TEXT NOT NULL, id TEXT NOT NULL, revision INTEGER NOT NULL,
                sku TEXT NOT NULL, remote_id TEXT, status TEXT NOT NULL, started_at TEXT NOT NULL,
                PRIMARY KEY(shop,id), UNIQUE(shop,sku)
            );
            CREATE UNIQUE INDEX IF NOT EXISTS idx_etsy_attempts_remote
                ON etsy_attempts(shop,remote_id) WHERE remote_id IS NOT NULL;
            CREATE TABLE IF NOT EXISTS etsy_operations (
                shop TEXT NOT NULL, id TEXT NOT NULL, operation_id TEXT NOT NULL,
                actor TEXT NOT NULL, revision INTEGER NOT NULL, digest TEXT NOT NULL,
                action TEXT NOT NULL, started_at TEXT NOT NULL, checked_at TEXT,
                status TEXT NOT NULL, journal TEXT NOT NULL,
                lease TEXT, lease_until REAL NOT NULL, retry_at REAL,
                PRIMARY KEY (shop,operation_id),
                FOREIGN KEY (shop,id) REFERENCES etsy_attempts(shop,id),
                FOREIGN KEY (id,revision) REFERENCES listing_versions(id,revision)
            );
            CREATE INDEX IF NOT EXISTS idx_etsy_operations_product ON etsy_operations(shop,id);
            CREATE UNIQUE INDEX IF NOT EXISTS idx_etsy_operations_open
                ON etsy_operations(shop,id) WHERE status <> 'verified';
            CREATE TABLE IF NOT EXISTS buyer_photos (
                id TEXT NOT NULL, revision INTEGER NOT NULL, position INTEGER NOT NULL,
                image_id TEXT REFERENCES images(id) ON UPDATE CASCADE ON DELETE SET NULL,
                digest TEXT NOT NULL, alt TEXT NOT NULL, original INTEGER NOT NULL,
                PRIMARY KEY (id, revision, position),
                FOREIGN KEY (id, revision) REFERENCES listing_versions(id, revision)
            );
            CREATE TABLE IF NOT EXISTS listing_photos (
                id TEXT NOT NULL, revision INTEGER NOT NULL, position INTEGER NOT NULL,
                image_id TEXT REFERENCES images(id) ON UPDATE CASCADE ON DELETE SET NULL,
                PRIMARY KEY (id, revision, position),
                FOREIGN KEY (id, revision) REFERENCES listing_versions(id, revision)
            );
        """)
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
                    id, root_id, parent_id, version_number, product_id, label, operation,
                    width, height, transparent, created_at
                ) VALUES (?, ?, NULL, 1, '', ?, ?, ?, ?, ?, ?)
                """,
                (img_id, img_id, lbl, op, w, h, 1 if has_alpha else 0, mtime_iso),
            )
        conn.commit()


def next_product_filename(product_id: str, ext: str = ".png") -> str:
    """Return the next available sequential filename like '<product_id>_01.png'."""
    clean_pid = sanitize_product_id(product_id)
    if not clean_pid:
        raise ValueError("Invalid product ID.")

    pattern = re.compile(rf"^{re.escape(clean_pid)}_(\d+){re.escape(ext)}$", re.IGNORECASE)
    max_num = 0

    with get_conn() as conn:
        rows = conn.execute("SELECT id FROM images WHERE id LIKE ?", (f"{clean_pid}_%",)).fetchall()
        for r in rows:
            m = pattern.match(r["id"])
            if m:
                max_num = max(max_num, int(m.group(1)))

    if OUTPUTS_DIR.exists():
        for p in OUTPUTS_DIR.iterdir():
            m = pattern.match(p.name)
            if m:
                max_num = max(max_num, int(m.group(1)))

    next_num = max_num + 1
    candidate = f"{clean_pid}_{next_num:02d}{ext}"
    while (OUTPUTS_DIR / candidate).exists():
        next_num += 1
        candidate = f"{clean_pid}_{next_num:02d}{ext}"
    return candidate


def _row_to_dict(row: sqlite3.Row, version_count: Optional[int] = None) -> Dict[str, Any]:
    d = dict(row)
    d["image_id"] = d["id"]
    d["filename"] = d["id"]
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
    product_id: str = "",
    prompt: str = "",
    component_title: str = "",
    model: str = "",
    image_size: str = "",
    transparent: bool = False,
    estimated_cost_usd: float = 0.0,
) -> Dict[str, Any]:
    clean_pid = sanitize_product_id(product_id)
    with get_conn() as conn:
        root_id = image_id
        version_number = 1

        if parent_id:
            parent = conn.execute("SELECT root_id, product_id FROM images WHERE id = ?", (parent_id,)).fetchone()
            if parent:
                root_id = parent["root_id"]
                if not clean_pid and parent["product_id"]:
                    clean_pid = parent["product_id"]
                max_v = conn.execute(
                    "SELECT COALESCE(MAX(version_number), 0) AS mv FROM images WHERE root_id = ?",
                    (root_id,),
                ).fetchone()["mv"]
                version_number = int(max_v) + 1

        now = _now_iso()
        conn.execute(
            """
            INSERT INTO images (
                id, root_id, parent_id, version_number, product_id, label, operation,
                prompt, component_title, model, image_size,
                width, height, transparent, estimated_cost_usd, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                image_id,
                root_id,
                parent_id,
                version_number,
                clean_pid,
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
    product_id: Optional[str] = None,
    search: str = "",
    latest_per_group: bool = False,
) -> Dict[str, Any]:
    with get_conn() as conn:
        counts = {
            r["root_id"]: r["c"]
            for r in conn.execute("SELECT root_id, COUNT(*) AS c FROM images GROUP BY root_id").fetchall()
        }

        product_ids = [
            r["product_id"]
            for r in conn.execute(
                "SELECT DISTINCT product_id FROM images WHERE product_id != '' ORDER BY product_id ASC"
            ).fetchall()
        ]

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
        if product_id:
            clauses.append("product_id = ?")
            params.append(product_id)
        if search.strip():
            like = f"%{search.strip()}%"
            clauses.append(
                "(id LIKE ? OR product_id LIKE ? OR label LIKE ? OR prompt LIKE ? OR review_note LIKE ? OR component_title LIKE ?)"
            )
            params.extend([like, like, like, like, like, like])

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
            "product_ids": product_ids,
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
    product_id: Optional[str] = None,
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
    if product_id is not None:
        updates.append("product_id = ?")
        params.append(sanitize_product_id(product_id))

    if not updates:
        return get_image_record(image_id)

    params.append(image_id)
    with get_conn() as conn:
        cur = conn.execute(f"UPDATE images SET {', '.join(updates)} WHERE id = ?", params)
        if cur.rowcount == 0:
            return None
        conn.commit()
    return get_image_record(image_id)


def rename_image_record(old_id: str, new_name_raw: str) -> Dict[str, Any]:
    """Atomically rename both the file on disk and all lineage references in SQLite."""
    stem = sanitize_filename_stem(new_name_raw)
    if not stem:
        raise ValueError("Please provide a valid filename using letters, numbers, hyphens, or underscores.")

    old_path = OUTPUTS_DIR / old_id
    if not old_path.exists():
        raise FileNotFoundError("Original image file not found on disk.")

    ext = old_path.suffix.lower() or ".png"
    new_id = f"{stem}{ext}"

    if new_id == old_id:
        rec = get_image_record(old_id)
        if not rec:
            raise FileNotFoundError("Image not found in database.")
        return rec

    new_path = OUTPUTS_DIR / new_id
    if new_path.exists():
        raise FileExistsError(f"A file named '{new_id}' already exists.")

    with get_conn() as conn:
        existing = conn.execute("SELECT id FROM images WHERE id = ?", (new_id,)).fetchone()
        if existing:
            raise FileExistsError(f"An image named '{new_id}' already exists in the database.")
        old_row = conn.execute("SELECT * FROM images WHERE id = ?", (old_id,)).fetchone()
        if not old_row:
            raise FileNotFoundError("Image not found in database.")

        # Rename file on disk first; roll back if DB update fails
        old_path.rename(new_path)
        try:
            conn.execute("UPDATE images SET id = ? WHERE id = ?", (new_id, old_id))
            conn.execute("UPDATE images SET root_id = ? WHERE root_id = ?", (new_id, old_id))
            conn.execute("UPDATE images SET parent_id = ? WHERE parent_id = ?", (new_id, old_id))
            # Keep fact-sheet sources aligned with the foreign-key photo references.
            conn.execute("""
                UPDATE listing_versions AS v
                SET body = json_set(v.body, '$.fact_sheet', (
                    SELECT json_group_array(json(CASE WHEN json_extract(f.value, '$.image_id') = ?
                        THEN json_set(f.value, '$.image_id', ?) ELSE f.value END))
                    FROM json_each(v.body, '$.fact_sheet') AS f
                ))
                WHERE EXISTS (SELECT 1 FROM json_each(v.body, '$.fact_sheet') AS f
                              WHERE json_extract(f.value, '$.image_id') = ?)
            """, (old_id, new_id, old_id))
            conn.commit()
        except Exception:
            if new_path.exists() and not old_path.exists():
                new_path.rename(old_path)
            raise

    rec = get_image_record(new_id)
    assert rec is not None
    return rec


class ListingPhotoInUse(Exception):
    """The latest saved version of a product still references this image."""


def delete_image_record(image_id: str) -> bool:
    with closing(get_conn()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("""
            SELECT 1 FROM (
                SELECT id, revision FROM listing_photos WHERE image_id = ?
                UNION ALL
                SELECT id, revision FROM buyer_photos WHERE image_id = ?
            ) p WHERE NOT EXISTS (
                SELECT 1 FROM listing_versions v WHERE v.id = p.id AND v.revision > p.revision
            ) LIMIT 1
        """, (image_id, image_id)).fetchone():
            raise ListingPhotoInUse(image_id)
        row = conn.execute("SELECT id, root_id FROM images WHERE id = ?", (image_id,)).fetchone()
        if not row:
            return False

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
