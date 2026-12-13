"""Bot-wide controls and UTC activity counters. Never store messages or media here."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS people(
 uid INTEGER PRIMARY KEY, username TEXT, name TEXT DEFAULT '', first_seen TEXT, last_seen TEXT,
 blocked INTEGER DEFAULT 0, vip INTEGER DEFAULT 0, ai INTEGER, stickers INTEGER);
CREATE INDEX IF NOT EXISTS people_latest ON people(last_seen);
CREATE TABLE IF NOT EXISTS switches(key TEXT PRIMARY KEY, value INTEGER);
CREATE TABLE IF NOT EXISTS visits(day TEXT, uid INTEGER, PRIMARY KEY(day,uid));
CREATE TABLE IF NOT EXISTS uploads(day TEXT, uid INTEGER, source TEXT, amount INTEGER,
 PRIMARY KEY(day,uid,source));
CREATE TABLE IF NOT EXISTS journal(id INTEGER PRIMARY KEY, stamp TEXT DEFAULT CURRENT_TIMESTAMP,
 uid INTEGER, kind TEXT, amount INTEGER, slug TEXT);
CREATE INDEX IF NOT EXISTS recent_events ON journal(uid,kind,stamp);
INSERT OR IGNORE INTO people(uid) SELECT owner_user_id FROM owners UNION SELECT user_id FROM user_languages
 UNION SELECT uid FROM daily_ai;
"""
SOURCES = ("7tv", "tiktok", "telegram", "files")


class AdminStore:
    def rows(self, sql, args=()):
        with self._connect() as con:
            return con.execute(sql, args).fetchall()

    def scalar(self, sql, args=(), default=0):
        rows = self.rows(sql, args)
        return rows[0][0] if rows else default

    def setting(self, key, default=0):
        return self.scalar("SELECT value FROM switches WHERE key=?", (key,), default)

    def set_setting(self, key, value):
        with self._connect() as con:
            con.execute("INSERT OR REPLACE INTO switches VALUES (?,?)", (key, value))

    def visit(self, user):
        with self._connect() as con:
            new = con.execute(
                """INSERT OR IGNORE INTO people(uid,first_seen)
                                 VALUES (?,CURRENT_TIMESTAMP)""",
                (user.id,),
            ).rowcount
            con.execute(
                "UPDATE people SET username=?,name=?,last_seen=CURRENT_TIMESTAMP WHERE uid=?",
                (user.username, user.full_name, user.id),
            )
            con.execute("INSERT OR IGNORE INTO visits VALUES(date('now'),?)", (user.id,))
            return bool(new)

    def person(self, uid):
        rows = self.rows("SELECT * FROM people WHERE uid=?", (uid,))
        return rows[0] if rows else None

    def edit_person(self, uid, field, value):
        if field not in ("blocked", "vip", "ai", "stickers"):
            raise ValueError("Invalid user setting")
        with self._connect() as con:
            con.execute(f"UPDATE people SET {field}=? WHERE uid=?", (value, uid))

    def limits(self, uid, cfg):
        person = self.person(uid)
        ai = self.setting("ai_limit", cfg.ai_daily_limit)
        stickers = self.setting("sticker_limit", 0)
        if person:
            multiplier = 3 if person["vip"] else 1
            ai = ai * multiplier if person["ai"] is None else person["ai"]
            stickers = stickers * multiplier if person["stickers"] is None else person["stickers"]
        return ai, stickers

    def denial(self, uid, cfg):
        if uid == cfg.admin_user_id:
            return None
        if self.scalar("SELECT blocked FROM people WHERE uid=?", (uid,)):
            return "denied"
        if self.setting("maintenance"):
            return "maintenance"

    def upload_guard(self, uid, cfg, source):
        denial = self.denial(uid, cfg)
        if denial:
            return denial
        if self.setting("disable_" + source):
            return "source_off"
        limit = self.limits(uid, cfg)[1]
        if limit and self.uploaded(uid) >= limit:
            return "sticker_limit"

    def uploaded(self, uid):
        return self.scalar(
            "SELECT coalesce(sum(amount),0) FROM uploads WHERE uid=? AND day=date('now')", (uid,)
        )

    def upload(self, uid, source):
        with self._connect() as con:
            con.execute(
                """INSERT INTO uploads VALUES(date('now'),?,?,1)
                ON CONFLICT(day,uid,source) DO UPDATE SET amount=amount+1""",
                (uid, source),
            )

    def record_events(self, uid, events):
        with self._connect() as con:
            con.executemany(
                "INSERT INTO journal(uid,kind,amount,slug) VALUES(?,?,?,?)", [(uid, *e) for e in events]
            )
            con.execute("DELETE FROM journal WHERE id <= (SELECT max(id)-1000 FROM journal)")

    def audience(self, cfg):
        return [
            r[0]
            for r in self.rows("SELECT uid FROM people WHERE blocked=0")
            if r[0] != cfg.admin_user_id and cfg.is_user_allowed(r[0])
        ]

    def totals(self):
        return self.rows(
            """SELECT (SELECT count(*) FROM people),
            (SELECT count(*) FROM people WHERE first_seen>=date('now')),
            (SELECT count(*) FROM packs),(SELECT count(*) FROM packs WHERE created_at>=date('now')),
            (SELECT count(*) FROM stickers),(SELECT coalesce(sum(amount),0) FROM uploads WHERE day=date('now'))"""
        )[0]

    def ai_cost(self, days, uid=None):
        sql = "SELECT coalesce(sum(cost),0) FROM daily_ai WHERE day>=date('now',?)"
        args = (f"-{days-1} days",)
        if uid is not None:
            sql += " AND uid=?"
            args += (uid,)
        return self.scalar(sql, args)
