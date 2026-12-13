from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path


@dataclass
class OwnerSettings:
    owner_key: str
    owner_user_id: int
    pack_title: str
    default_emoji: str
    long_anim_mode: str  # "speedup" | "trim"


@dataclass
class PackRecord:
    id: int
    owner_key: str
    part_number: int
    name: str
    title: str
    is_active: bool
    collection: str


@dataclass
class StickerRecord:
    id: int
    owner_key: str
    pack_name: str
    file_id: str
    file_unique_id: str
    emote_id: str | None
    emote_name: str
    animated: bool
    was_long: bool
    anim_mode: str
    emoji: str


class Storage:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS user_languages (
                    user_id INTEGER PRIMARY KEY,
                    language TEXT NOT NULL CHECK(language IN ('en', 'ru'))
                );

                CREATE TABLE IF NOT EXISTS owners (
                    owner_key TEXT PRIMARY KEY,
                    owner_user_id INTEGER NOT NULL,
                    pack_title TEXT NOT NULL,
                    default_emoji TEXT NOT NULL,
                    long_anim_mode TEXT NOT NULL DEFAULT 'speedup'
                );

                CREATE TABLE IF NOT EXISTS packs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_key TEXT NOT NULL,
                    part_number INTEGER NOT NULL,
                    name TEXT NOT NULL UNIQUE,
                    title TEXT NOT NULL,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );

                CREATE TABLE IF NOT EXISTS stickers (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_key TEXT NOT NULL,
                    pack_name TEXT NOT NULL,
                    file_id TEXT NOT NULL,
                    file_unique_id TEXT NOT NULL,
                    emote_id TEXT,
                    emote_name TEXT NOT NULL,
                    animated INTEGER NOT NULL DEFAULT 0,
                    was_long INTEGER NOT NULL DEFAULT 0,
                    anim_mode TEXT NOT NULL DEFAULT 'speedup',
                    emoji TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );

                CREATE INDEX IF NOT EXISTS idx_packs_owner ON packs(owner_key, is_active);
                CREATE INDEX IF NOT EXISTS idx_stickers_unique ON stickers(owner_key, file_unique_id);
                CREATE INDEX IF NOT EXISTS idx_stickers_pack ON stickers(pack_name);
                CREATE INDEX IF NOT EXISTS idx_emote ON stickers(owner_key, emote_id);
                """
            )
            columns = {r["name"] for r in conn.execute("PRAGMA table_info(packs)")}
            if "collection" not in columns:
                conn.execute("ALTER TABLE packs ADD COLUMN collection TEXT NOT NULL DEFAULT 'default'")
            if "hidden" not in columns:
                conn.execute("ALTER TABLE packs ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0")
            fields = {r["name"] for r in conn.execute("PRAGMA table_info(stickers)")}
            if "digest" not in fields:
                conn.execute("ALTER TABLE stickers ADD COLUMN digest TEXT")
            if "synced" not in fields:
                conn.execute("ALTER TABLE stickers ADD COLUMN synced INTEGER NOT NULL DEFAULT 0")

    def snapshot(self, pack):
        with self._connect() as conn:
            return conn.execute(
                "SELECT * FROM stickers WHERE owner_key=? AND pack_name=? ORDER BY id",
                (pack.owner_key, pack.name),
            ).fetchall()

    def reconcile(self, pack, title, items):
        """Only commit a complete Telegram snapshot. Keep 7TV metadata for matched files."""
        with self._connect() as conn:
            conn.execute(
                "UPDATE packs SET title=? WHERE owner_key=? AND id=?", (title, pack.owner_key, pack.id)
            )
            keep = set()
            for sticker, old, digest in items:
                values = (
                    sticker.file_id,
                    sticker.file_unique_id,
                    sticker.emoji or "⭐",
                    int(sticker.is_video or sticker.is_animated),
                    digest,
                )
                if old is not None:
                    conn.execute(
                        """UPDATE stickers SET file_id=?, file_unique_id=?, emoji=?,
                                 animated=?, digest=?, synced=1 WHERE id=? AND pack_name=?""",
                        (*values, old["id"], pack.name),
                    )
                    keep.add(old["id"])
                else:
                    cur = conn.execute(
                        """INSERT INTO stickers (file_id,file_unique_id,emoji,animated,
                                       digest,owner_key,pack_name,emote_name,synced)
                                       VALUES (?,?,?,?,?,?,?,'Telegram',1)""",
                        (*values, pack.owner_key, pack.name),
                    )
                    keep.add(cur.lastrowid)
            for row in conn.execute("SELECT id FROM stickers WHERE pack_name=?", (pack.name,)).fetchall():
                if row["id"] not in keep:
                    conn.execute("DELETE FROM stickers WHERE id=?", (row["id"],))
        pack.title = title

    def cache_digest(self, unique, digest):
        with self._connect() as conn:
            conn.execute("UPDATE stickers SET digest=? WHERE file_unique_id=?", (digest, unique))

    def hide(self, pack, hidden=True):
        with self._connect() as conn:
            conn.execute(
                "UPDATE packs SET hidden=?,is_active=0 WHERE owner_key=? AND id=?",
                (int(hidden), pack.owner_key, pack.id),
            )
            if hidden and pack.is_active:
                conn.execute(
                    """UPDATE packs SET is_active=1 WHERE id=(
                    SELECT id FROM packs WHERE owner_key=? AND hidden=0 ORDER BY id DESC LIMIT 1)""",
                    (pack.owner_key,),
                )

    def forget(self, pack):
        self.hide(pack)
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM stickers WHERE owner_key=? AND pack_name=?", (pack.owner_key, pack.name)
            )
            conn.execute("DELETE FROM packs WHERE owner_key=? AND id=?", (pack.owner_key, pack.id))

    def get_language(self, user_id: int) -> str | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT language FROM user_languages WHERE user_id=?", (user_id,)
            ).fetchone()
            return row["language"] if row else None

    def set_language(self, user_id: int, language: str) -> None:
        with self._connect() as conn:
            conn.execute(
                """INSERT INTO user_languages (user_id, language) VALUES (?, ?)
                   ON CONFLICT(user_id) DO UPDATE SET language=excluded.language""",
                (user_id, language),
            )

    def collection_parts(self, owner_key: str, collection: str) -> list[PackRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM packs WHERE owner_key=? AND collection=? AND hidden=0 ORDER BY part_number",
                (owner_key, collection),
            )
            return [self._row_to_pack(row) for row in rows]

    def find_emote(self, owner_key: str, collection: str, emote_id: str) -> PackRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                """SELECT p.* FROM packs p JOIN stickers s ON s.pack_name=p.name
                   WHERE p.owner_key=? AND p.collection=? AND p.hidden=0 AND s.emote_id=? LIMIT 1""",
                (owner_key, collection, emote_id),
            ).fetchone()
            return self._row_to_pack(row) if row else None

    def pack_size(self, name: str) -> int:
        with self._connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM stickers WHERE pack_name=?", (name,)).fetchone()[0]

    def get_or_create_owner(
        self,
        owner_key: str,
        user_id: int,
        default_title: str,
        default_emoji: str,
        default_long_anim_mode: str,
    ) -> OwnerSettings:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM owners WHERE owner_key = ?",
                (owner_key,),
            ).fetchone()
            if row is None:
                conn.execute(
                    """
                    INSERT INTO owners (owner_key, owner_user_id, pack_title, default_emoji, long_anim_mode)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (owner_key, user_id, default_title, default_emoji, default_long_anim_mode),
                )
                return OwnerSettings(
                    owner_key=owner_key,
                    owner_user_id=user_id,
                    pack_title=default_title,
                    default_emoji=default_emoji,
                    long_anim_mode=default_long_anim_mode,
                )
            return OwnerSettings(
                owner_key=row["owner_key"],
                owner_user_id=row["owner_user_id"],
                pack_title=row["pack_title"],
                default_emoji=row["default_emoji"],
                long_anim_mode=row["long_anim_mode"],
            )

    def update_owner_settings(
        self,
        owner_key: str,
        *,
        pack_title: str | None = None,
        default_emoji: str | None = None,
        long_anim_mode: str | None = None,
    ) -> None:
        fields: list[str] = []
        values: list[object] = []
        if pack_title is not None:
            fields.append("pack_title = ?")
            values.append(pack_title)
        if default_emoji is not None:
            fields.append("default_emoji = ?")
            values.append(default_emoji)
        if long_anim_mode is not None:
            fields.append("long_anim_mode = ?")
            values.append(long_anim_mode)
        if not fields:
            return
        values.append(owner_key)
        with self._connect() as conn:
            conn.execute(
                f"UPDATE owners SET {', '.join(fields)} WHERE owner_key = ?",
                values,
            )

    def get_active_pack(self, owner_key: str) -> PackRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM packs
                WHERE owner_key = ? AND is_active = 1 AND hidden=0
                ORDER BY part_number DESC
                LIMIT 1
                """,
                (owner_key,),
            ).fetchone()
            return self._row_to_pack(row) if row else None

    def list_packs(self, owner_key: str, hidden=False) -> list[PackRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM packs WHERE owner_key = ? AND hidden=? ORDER BY id ASC",
                (owner_key, int(hidden)),
            ).fetchall()
            return [self._row_to_pack(r) for r in rows]

    def get_pack_by_name(self, owner_key: str, pack_name: str) -> PackRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM packs WHERE owner_key = ? AND hidden=0 AND LOWER(name) = LOWER(?)",
                (owner_key, pack_name),
            ).fetchone()
            return self._row_to_pack(row) if row else None

    def next_part_number(self, owner_key: str) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(MAX(part_number), 0) AS max_part FROM packs WHERE owner_key = ?",
                (owner_key,),
            ).fetchone()
            return int(row["max_part"]) + 1

    def create_pack_record(
        self,
        owner_key: str,
        part_number: int,
        name: str,
        title: str,
        collection: str = "default",
    ) -> PackRecord:
        with self._connect() as conn:
            conn.execute(
                "UPDATE packs SET is_active = 0 WHERE owner_key = ?",
                (owner_key,),
            )
            cur = conn.execute(
                """
                INSERT INTO packs (owner_key, part_number, name, title, is_active, collection)
                VALUES (?, ?, ?, ?, 1, ?)
                """,
                (owner_key, part_number, name, title, collection),
            )
            return PackRecord(
                id=int(cur.lastrowid),
                owner_key=owner_key,
                part_number=part_number,
                name=name,
                title=title,
                is_active=True,
                collection=collection,
            )

    def set_active_pack(self, owner_key: str, pack_id: int) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE packs SET is_active = 0 WHERE owner_key = ?", (owner_key,))
            conn.execute(
                "UPDATE packs SET is_active = 1 WHERE owner_key = ? AND id = ?",
                (owner_key, pack_id),
            )

    def add_sticker_record(
        self,
        *,
        owner_key: str,
        pack_name: str,
        file_id: str,
        file_unique_id: str,
        emote_id: str | None,
        emote_name: str,
        animated: bool,
        was_long: bool,
        anim_mode: str,
        emoji: str,
    ) -> StickerRecord:
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO stickers (
                    owner_key, pack_name, file_id, file_unique_id,
                    emote_id, emote_name, animated, was_long, anim_mode, emoji
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    owner_key,
                    pack_name,
                    file_id,
                    file_unique_id,
                    emote_id,
                    emote_name,
                    int(animated),
                    int(was_long),
                    anim_mode,
                    emoji,
                ),
            )
            return StickerRecord(
                id=int(cur.lastrowid),
                owner_key=owner_key,
                pack_name=pack_name,
                file_id=file_id,
                file_unique_id=file_unique_id,
                emote_id=emote_id,
                emote_name=emote_name,
                animated=animated,
                was_long=was_long,
                anim_mode=anim_mode,
                emoji=emoji,
            )

    def get_sticker_by_id(self, record_id: int) -> StickerRecord | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM stickers WHERE id = ?", (record_id,)).fetchone()
            return self._row_to_sticker(row) if row else None

    def get_sticker_by_unique_id(self, owner_key: str, file_unique_id: str) -> StickerRecord | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM stickers
                WHERE owner_key = ? AND file_unique_id = ?
                ORDER BY id DESC
                LIMIT 1
                """,
                (owner_key, file_unique_id),
            ).fetchone()
            return self._row_to_sticker(row) if row else None

    def update_sticker_record(
        self,
        record_id: int,
        *,
        file_id: str | None = None,
        file_unique_id: str | None = None,
        anim_mode: str | None = None,
        emoji: str | None = None,
    ) -> None:
        fields: list[str] = []
        values: list[object] = []
        if file_id is not None:
            fields.append("file_id = ?")
            values.append(file_id)
        if file_unique_id is not None:
            fields.append("file_unique_id = ?")
            values.append(file_unique_id)
        if anim_mode is not None:
            fields.append("anim_mode = ?")
            values.append(anim_mode)
        if emoji is not None:
            fields.append("emoji = ?")
            values.append(emoji)
        if not fields:
            return
        values.append(record_id)
        with self._connect() as conn:
            conn.execute(
                f"UPDATE stickers SET {', '.join(fields)} WHERE id = ?",
                values,
            )

    def delete_sticker_record(self, record_id: int) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM stickers WHERE id = ?", (record_id,))

    @staticmethod
    def _row_to_pack(row: sqlite3.Row) -> PackRecord:
        return PackRecord(
            id=int(row["id"]),
            owner_key=str(row["owner_key"]),
            part_number=int(row["part_number"]),
            name=str(row["name"]),
            title=str(row["title"]),
            is_active=bool(row["is_active"]),
            collection=str(row["collection"]),
        )

    @staticmethod
    def _row_to_sticker(row: sqlite3.Row) -> StickerRecord:
        return StickerRecord(
            id=int(row["id"]),
            owner_key=str(row["owner_key"]),
            pack_name=str(row["pack_name"]),
            file_id=str(row["file_id"]),
            file_unique_id=str(row["file_unique_id"]),
            emote_id=row["emote_id"],
            emote_name=str(row["emote_name"]),
            animated=bool(row["animated"]),
            was_long=bool(row["was_long"]),
            anim_mode=str(row["anim_mode"]),
            emoji=str(row["emoji"]),
        )
