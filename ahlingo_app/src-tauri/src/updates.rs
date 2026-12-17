//! Content updates without an app release.
//!
//! A small JSON manifest on a fixed URL names the newest `content.db`:
//! `{"version": 161, "url": "...", "sha256": "...", "size": 123, "schema": 1}`.
//! The app downloads it, checks size, hash, version and integrity, and stages it
//! as `content.next.db` in the app data dir. `db::ensure_content_db` swaps it in
//! at the next start, so an open session never sees exercise ids change under it.
//! Progress is keyed on `exercise_name`, so it carries across content versions.

use crate::db::{installed_content_version, DbError, DbResult};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::fs;
use std::path::Path;
use tauri_plugin_http::reqwest;

/// Where the manifest lives. Override at build time with AHLINGO_CONTENT_MANIFEST_URL.
pub const MANIFEST_URL: &str = match option_env!("AHLINGO_CONTENT_MANIFEST_URL") {
    Some(url) => url,
    None => "https://github.com/Dr-Hughes/ahlingo/releases/download/content/content-manifest.json",
};

/// Highest content schema this build can read. A manifest asking for more means
/// the app itself needs updating first. Bump when the app starts depending on a
/// new table or column (additive changes that the app ignores don't need a bump).
pub const CONTENT_SCHEMA: i64 = 1;

/// File name of a verified download waiting to be installed at the next start.
pub const STAGED: &str = "content.next.db";

/// Refuse anything implausibly large rather than filling the disk.
const MAX_BYTES: u64 = 500 * 1024 * 1024;

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct Manifest {
    pub version: i64,
    pub url: String,
    pub sha256: String,
    pub size: u64,
    #[serde(default = "default_schema")]
    pub schema: i64,
    /// Optional pronunciation audio packs per language code (see `audio.rs`).
    #[serde(default)]
    pub audio: std::collections::HashMap<String, crate::audio::AudioLang>,
}

fn default_schema() -> i64 {
    1
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateStatus {
    /// Version currently in use.
    pub current: Option<i64>,
    /// Version downloaded and waiting for a restart, if any.
    pub staged: Option<i64>,
    /// Newest version on the server.
    pub available: i64,
    /// True when the server has something newer than both current and staged.
    pub update_available: bool,
    /// True when the newer content needs a newer app.
    pub app_too_old: bool,
}

fn other<E: std::fmt::Display>(e: E) -> DbError {
    DbError::Other(e.to_string())
}

pub async fn fetch_manifest() -> DbResult<Manifest> {
    reqwest::get(MANIFEST_URL)
        .await
        .map_err(other)?
        .error_for_status()
        .map_err(other)?
        .bytes()
        .await
        .map_err(other)
        .and_then(|b| serde_json::from_slice::<Manifest>(&b).map_err(other))
}

pub fn status(dir: &Path, current: Option<i64>, m: &Manifest) -> UpdateStatus {
    let staged = installed_content_version(&dir.join(STAGED));
    let have = current.unwrap_or(0).max(staged.unwrap_or(0));
    UpdateStatus {
        current,
        staged,
        available: m.version,
        update_available: m.version > have && m.schema <= CONTENT_SCHEMA,
        app_too_old: m.version > have && m.schema > CONTENT_SCHEMA,
    }
}

pub async fn download(dir: &Path, m: &Manifest) -> DbResult<i64> {
    if m.schema > CONTENT_SCHEMA {
        return Err(DbError::Other("this content needs a newer version of the app".into()));
    }
    if m.size > MAX_BYTES {
        return Err(DbError::Other(format!("content download too large ({} bytes)", m.size)));
    }
    let bytes = reqwest::get(&m.url)
        .await
        .map_err(other)?
        .error_for_status()
        .map_err(other)?
        .bytes()
        .await
        .map_err(other)?;
    stage(dir, &bytes, m)
}

/// Verify `bytes` against the manifest and stage them as `content.next.db`.
pub fn stage(dir: &Path, bytes: &[u8], m: &Manifest) -> DbResult<i64> {
    if bytes.len() as u64 != m.size {
        return Err(DbError::Other(format!("download size {} does not match manifest {}", bytes.len(), m.size)));
    }
    let digest: String = Sha256::digest(bytes).iter().map(|b| format!("{b:02x}")).collect();
    if !digest.eq_ignore_ascii_case(m.sha256.trim()) {
        return Err(DbError::Other("download checksum does not match manifest".into()));
    }
    fs::create_dir_all(dir)?;
    let part = dir.join(format!("{STAGED}.part"));
    fs::write(&part, bytes)?;
    if let Err(e) = validate(&part, m.version) {
        let _ = fs::remove_file(&part);
        return Err(e);
    }
    fs::rename(&part, dir.join(STAGED))?;
    log::info!("staged content database version {}", m.version);
    Ok(m.version)
}

fn validate(path: &Path, version: i64) -> DbResult<()> {
    let conn = rusqlite::Connection::open_with_flags(path, rusqlite::OpenFlags::SQLITE_OPEN_READ_ONLY)?;
    let check: String = conn.query_row("PRAGMA quick_check", [], |r| r.get(0))?;
    if check != "ok" {
        return Err(DbError::Other(format!("downloaded database failed its integrity check: {check}")));
    }
    let found = installed_content_version(path);
    if found != Some(version) {
        return Err(DbError::Other(format!("downloaded database is version {found:?}, expected {version}")));
    }
    for table in ["exercises_info", "languages", "topics", "difficulties"] {
        let n: i64 = conn.query_row(
            "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name = ?1",
            [table],
            |r| r.get(0),
        )?;
        if n == 0 {
            return Err(DbError::Other(format!("downloaded database has no {table} table")));
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::db::tests::{content_db_bytes, scratch_dir};

    fn manifest_for(bytes: &[u8], version: i64) -> Manifest {
        Manifest {
            version,
            url: String::new(),
            sha256: Sha256::digest(bytes).iter().map(|b| format!("{b:02x}")).collect(),
            size: bytes.len() as u64,
            schema: 1,
            audio: Default::default(),
        }
    }

    #[test]
    fn stages_a_verified_download() {
        let dir = scratch_dir("stage-ok");
        let bytes = content_db_bytes(500);
        assert_eq!(stage(&dir, &bytes, &manifest_for(&bytes, 500)).unwrap(), 500);
        assert_eq!(installed_content_version(&dir.join(STAGED)), Some(500));
    }

    #[test]
    fn rejects_bad_checksum_size_and_version() {
        let dir = scratch_dir("stage-bad");
        let bytes = content_db_bytes(500);
        let mut m = manifest_for(&bytes, 500);
        m.sha256 = "00".repeat(32);
        assert!(stage(&dir, &bytes, &m).is_err());
        let mut m = manifest_for(&bytes, 500);
        m.size += 1;
        assert!(stage(&dir, &bytes, &m).is_err());
        // Manifest claims a different version from the file's metadata.
        assert!(stage(&dir, &bytes, &manifest_for(&bytes, 501)).is_err());
        assert!(stage(&dir, b"not a database", &manifest_for(b"not a database", 500)).is_err());
        assert!(!dir.join(STAGED).exists());
    }

    #[test]
    fn status_compares_against_current_and_staged() {
        let dir = scratch_dir("status");
        let m = Manifest { version: 300, url: String::new(), sha256: String::new(), size: 0, schema: 1, audio: Default::default() };
        assert!(status(&dir, Some(200), &m).update_available);
        assert!(!status(&dir, Some(300), &m).update_available);
        let newer_schema = Manifest { schema: CONTENT_SCHEMA + 1, ..m.clone() };
        let s = status(&dir, Some(200), &newer_schema);
        assert!(!s.update_available && s.app_too_old);
        let bytes = content_db_bytes(300);
        stage(&dir, &bytes, &manifest_for(&bytes, 300)).unwrap();
        assert!(!status(&dir, Some(200), &m).update_available, "already staged");
    }
}
