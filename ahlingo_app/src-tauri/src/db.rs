//! Two-database storage, as in the old app:
//! - `content.db`: read-only lessons. A copy is compiled into the binary; the
//!   app data dir holds whichever is newest of that copy, the installed file and
//!   a verified download staged by `updates` (see `ensure_content_db`);
//! - `userdata.db`: read-write progress, settings and chats (never replaced).
//! `content.db` is attached to the userdata connection as schema `content`.

use rusqlite::{types::ValueRef, Connection, OpenFlags, Row};
use serde_json::{Map, Value};
use std::fs;
use std::path::Path;

/// Bundled content database. Populate with `npm run sync:content`.
static CONTENT_DB: &[u8] = include_bytes!("../resources/content.db");
/// The `database_metadata.version` of the bundled content database, written by the sync script.
static CONTENT_VERSION: &str = include_str!("../resources/content_version.txt");

#[derive(Debug, thiserror::Error)]
pub enum DbError {
    #[error("database error: {0}")]
    Sqlite(#[from] rusqlite::Error),
    #[error("io error: {0}")]
    Io(#[from] std::io::Error),
    #[error("{0}")]
    Other(String),
}

impl serde::Serialize for DbError {
    fn serialize<S: serde::Serializer>(&self, s: S) -> Result<S::Ok, S::Error> {
        s.serialize_str(&self.to_string())
    }
}

pub type DbResult<T> = Result<T, DbError>;

/// User schema migrations, applied in order and recorded in `schema_version`.
/// Append only: never edit a migration that has shipped.
const USER_MIGRATIONS: &[(i64, &str)] = &[
    (
        1,
        "CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL UNIQUE,
            last_login TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS user_exercise_attempts (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id),
            exercise_id INTEGER NOT NULL,
            exercise_name TEXT,
            is_correct BOOLEAN NOT NULL,
            attempt_date TIMESTAMP NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_attempts_user_exercise ON user_exercise_attempts(user_id, exercise_id);
        CREATE INDEX IF NOT EXISTS idx_attempts_exercise_name ON user_exercise_attempts(exercise_name);
        CREATE TABLE IF NOT EXISTS user_settings (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id),
            setting_name TEXT NOT NULL,
            setting_value TEXT NOT NULL,
            UNIQUE(user_id, setting_name)
        );
        CREATE TABLE IF NOT EXISTS chat_details (
            id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id),
            language TEXT NOT NULL,
            difficulty TEXT NOT NULL,
            model TEXT NOT NULL,
            chat_name TEXT,
            created_at TIMESTAMP NOT NULL,
            last_updated TIMESTAMP NOT NULL
        );
        CREATE TABLE IF NOT EXISTS chat_histories (
            id INTEGER PRIMARY KEY,
            chat_id INTEGER NOT NULL REFERENCES chat_details(id) ON DELETE CASCADE,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            timestamp TIMESTAMP NOT NULL
        );",
    ),
];

fn content_version() -> i64 {
    CONTENT_VERSION.trim().parse().unwrap_or(0)
}

/// `database_metadata.version` of the content DB at `path`, if it opens and has one.
pub fn installed_content_version(path: &Path) -> Option<i64> {
    if !path.exists() {
        return None;
    }
    let conn = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY).ok()?;
    conn.query_row(
        "SELECT CAST(value AS INTEGER) FROM database_metadata WHERE key = 'version'",
        [],
        |r| r.get(0),
    )
    .ok()
}

/// Make `dir/content.db` the newest of: the installed file, a staged download
/// (`content.next.db`) and the copy bundled in the binary. Downloads are only
/// ever swapped in here, before the DB is attached.
fn ensure_content_db(dir: &Path) -> DbResult<std::path::PathBuf> {
    ensure_content_db_with(dir, CONTENT_DB, content_version())
}

fn ensure_content_db_with(dir: &Path, bundled: &[u8], bundled_version: i64) -> DbResult<std::path::PathBuf> {
    let path = dir.join("content.db");
    let staged = dir.join(crate::updates::STAGED);
    let mut installed = installed_content_version(&path);

    if let Some(v) = installed_content_version(&staged) {
        if Some(v) > installed && v >= bundled_version {
            fs::rename(&staged, &path)?;
            installed = Some(v);
            log::info!("installed downloaded content database version {v}");
        }
    }
    let _ = fs::remove_file(&staged);

    if installed.map_or(true, |v| v < bundled_version) {
        let tmp = dir.join("content.db.tmp");
        fs::write(&tmp, bundled)?;
        fs::rename(&tmp, &path)?;
        log::info!("installed bundled content database version {bundled_version}");
    }
    Ok(path)
}

fn migrate_user_db(conn: &Connection) -> DbResult<()> {
    conn.execute_batch(
        "CREATE TABLE IF NOT EXISTS schema_version (
            version INTEGER PRIMARY KEY,
            applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );",
    )?;
    let current: i64 =
        conn.query_row("SELECT COALESCE(MAX(version), 0) FROM schema_version", [], |r| r.get(0))?;
    for (version, sql) in USER_MIGRATIONS.iter().filter(|(v, _)| *v > current) {
        let tx = conn.unchecked_transaction()?;
        tx.execute_batch(sql)?;
        tx.execute("INSERT INTO schema_version (version) VALUES (?1)", [version])?;
        tx.commit()?;
        log::info!("applied user schema migration {version}");
    }
    Ok(())
}

/// Open `userdata.db` in `dir`, migrate it, and attach the content DB read-only.
pub fn open(dir: &Path) -> DbResult<Connection> {
    fs::create_dir_all(dir)?;
    let content = ensure_content_db(dir)?;
    let conn = Connection::open_with_flags(
        dir.join("userdata.db"),
        OpenFlags::SQLITE_OPEN_READ_WRITE | OpenFlags::SQLITE_OPEN_CREATE | OpenFlags::SQLITE_OPEN_URI,
    )?;
    conn.execute_batch("PRAGMA foreign_keys = ON; PRAGMA journal_mode = WAL;")?;
    migrate_user_db(&conn)?;
    let uri = format!("file:{}?mode=ro", content.to_string_lossy());
    conn.execute("ATTACH DATABASE ?1 AS content", [uri])?;
    Ok(conn)
}

fn value_of(v: ValueRef<'_>) -> Value {
    match v {
        ValueRef::Null => Value::Null,
        ValueRef::Integer(i) => Value::from(i),
        ValueRef::Real(f) => Value::from(f),
        ValueRef::Text(t) => Value::from(String::from_utf8_lossy(t).into_owned()),
        // Blobs (e.g. audio) are not sent through JSON; fetch them with a dedicated command.
        ValueRef::Blob(_) => Value::Null,
    }
}

/// A row as a JSON object keyed by column name, so new content columns reach
/// the UI without code changes here.
pub fn row_to_json(row: &Row<'_>) -> rusqlite::Result<Map<String, Value>> {
    let stmt = row.as_ref();
    let mut map = Map::new();
    for i in 0..stmt.column_count() {
        map.insert(stmt.column_name(i)?.to_string(), value_of(row.get_ref(i)?));
    }
    Ok(map)
}

pub fn query_json<P: rusqlite::Params>(
    conn: &Connection,
    sql: &str,
    params: P,
) -> DbResult<Vec<Map<String, Value>>> {
    let mut stmt = conn.prepare(sql)?;
    let rows = stmt.query_map(params, row_to_json)?;
    Ok(rows.collect::<Result<_, _>>()?)
}

/// Whether the attached content DB has `table` (lets the UI use the new
/// schema extras such as `vocabulary` when present).
pub fn content_has_table(conn: &Connection, table: &str) -> bool {
    conn.query_row(
        "SELECT 1 FROM content.sqlite_master WHERE type = 'table' AND name = ?1",
        [table],
        |_| Ok(()),
    )
    .is_ok()
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;

    /// A fresh, empty directory under the system temp dir.
    pub fn scratch_dir(name: &str) -> std::path::PathBuf {
        let dir = std::env::temp_dir().join(format!("ahlingo-test-{}-{name}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        dir
    }

    /// The bundled content DB with its version rewritten, as a file's bytes.
    pub fn content_db_bytes(version: i64) -> Vec<u8> {
        static N: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
        let n = N.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        let dir = scratch_dir(&format!("bytes-{version}-{n}"));
        let path = dir.join("c.db");
        fs::write(&path, CONTENT_DB).unwrap();
        let conn = Connection::open(&path).unwrap();
        conn.execute("UPDATE database_metadata SET value = ?1 WHERE key = 'version'", [version.to_string()])
            .unwrap();
        drop(conn);
        fs::read(&path).unwrap()
    }

    #[test]
    fn picks_newest_of_installed_staged_and_bundled() {
        let staged = crate::updates::STAGED;
        // Fresh install: bundled copy.
        let dir = scratch_dir("pick-fresh");
        let p = ensure_content_db_with(&dir, &content_db_bytes(200), 200).unwrap();
        assert_eq!(installed_content_version(&p), Some(200));
        // A newer staged download wins and is consumed.
        fs::write(dir.join(staged), content_db_bytes(300)).unwrap();
        ensure_content_db_with(&dir, &content_db_bytes(200), 200).unwrap();
        assert_eq!(installed_content_version(&p), Some(300));
        assert!(!dir.join(staged).exists());
        // An older bundle (app not updated) doesn't overwrite downloaded content.
        ensure_content_db_with(&dir, &content_db_bytes(200), 200).unwrap();
        assert_eq!(installed_content_version(&p), Some(300));
        // A newer bundle (app update) replaces it, and a stale staged file is discarded.
        fs::write(dir.join(staged), content_db_bytes(250)).unwrap();
        ensure_content_db_with(&dir, &content_db_bytes(400), 400).unwrap();
        assert_eq!(installed_content_version(&p), Some(400));
        assert!(!dir.join(staged).exists());
    }

    #[test]
    fn opens_migrates_and_attaches() {
        let dir = std::env::temp_dir().join(format!("ahlingo-test-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let conn = open(&dir).expect("open");
        let n: i64 = conn
            .query_row("SELECT COUNT(*) FROM content.exercises_info", [], |r| r.get(0))
            .unwrap();
        assert!(n > 0);
        // Re-opening is idempotent and keeps the installed content.
        drop(conn);
        let conn = open(&dir).expect("reopen");
        let v: i64 = conn.query_row("SELECT MAX(version) FROM schema_version", [], |r| r.get(0)).unwrap();
        assert_eq!(v, USER_MIGRATIONS.last().unwrap().0);
        // Content is read-only.
        assert!(conn.execute("DELETE FROM content.topics", []).is_err());
        let _ = fs::remove_dir_all(&dir);
    }
}
