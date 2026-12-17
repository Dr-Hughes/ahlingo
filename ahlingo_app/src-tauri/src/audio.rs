//! Pronunciation audio packs, one optional download per language.
//!
//! The content manifest (see `updates.rs`) carries an `audio` section:
//! `{"fr": {"voice", "mime", "total_size", "packs": [{"id", "file", "url", "sha256", "size", "items"}]}}`.
//! Each pack is a small SQLite file for one unit (language x level x topic) with
//! `audio(key, text, dur_ms, data)` and `meta(k, v)`. Packs live in
//! `<app data>/audio/<lang>/<file>`; file names carry a content hash, so an
//! update only downloads the packs that changed.
//!
//! A clip is found by `key(text)`: sha256 of the normalised display text
//! (NFC, no U+0301 stress marks, single spaces, trimmed), first 32 hex chars.
//! The generator (`content/generation/core/audio_packs.py`) uses the same rule.

use crate::db::{DbError, DbResult};
use rusqlite::{Connection, OpenFlags, OptionalExtension};
use serde::{Deserialize, Serialize};
use sha2::{Digest, Sha256};
use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};
use tauri_plugin_http::reqwest;
use unicode_normalization::UnicodeNormalization;

/// Refuse any single pack larger than this.
const MAX_PACK_BYTES: u64 = 64 * 1024 * 1024;

#[derive(Debug, Clone, Deserialize, Serialize, Default)]
pub struct AudioLang {
    #[serde(default)]
    pub voice: String,
    #[serde(default)]
    pub mime: String,
    #[serde(default)]
    pub total_size: u64,
    #[serde(default)]
    pub packs: Vec<Pack>,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
pub struct Pack {
    pub id: String,
    pub file: String,
    pub url: String,
    pub sha256: String,
    pub size: u64,
    #[serde(default)]
    pub items: u64,
}

#[derive(Debug, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct LangStatus {
    pub lang: String,
    /// Packs and bytes on this device.
    pub installed_packs: usize,
    pub installed_bytes: u64,
    /// What the server offers.
    pub available_packs: usize,
    pub available_bytes: u64,
    /// Bytes still to download to be up to date (0 when current or not offered).
    pub missing_bytes: u64,
}

pub fn key(text: &str) -> String {
    let nfc: String = text.nfc().filter(|c| *c != '\u{0301}').collect();
    let norm = nfc.split_whitespace().collect::<Vec<_>>().join(" ");
    let digest = Sha256::digest(norm.as_bytes());
    digest.iter().take(16).map(|b| format!("{b:02x}")).collect()
}

fn other<E: std::fmt::Display>(e: E) -> DbError {
    DbError::Other(e.to_string())
}

fn safe_name(s: &str) -> bool {
    !s.is_empty() && s.chars().all(|c| c.is_ascii_alphanumeric() || "-_.".contains(c)) && !s.starts_with('.')
}

/// Installed packs and an index of their clips.
pub struct AudioStore {
    root: PathBuf,
    /// lang -> clip key -> pack path
    index: HashMap<String, HashMap<String, PathBuf>>,
    conns: HashMap<PathBuf, Connection>,
}

impl AudioStore {
    pub fn open(app_dir: &Path) -> Self {
        let mut s = AudioStore { root: app_dir.join("audio"), index: HashMap::new(), conns: HashMap::new() };
        s.reload_all();
        s
    }

    fn lang_dir(&self, lang: &str) -> PathBuf {
        self.root.join(lang)
    }

    fn pack_files(&self, lang: &str) -> Vec<PathBuf> {
        let Ok(rd) = fs::read_dir(self.lang_dir(lang)) else { return vec![] };
        let mut v: Vec<PathBuf> = rd
            .filter_map(|e| e.ok().map(|e| e.path()))
            .filter(|p| p.extension().is_some_and(|x| x == "sqlite"))
            .collect();
        v.sort();
        v
    }

    pub fn reload_all(&mut self) {
        self.index.clear();
        self.conns.clear();
        let Ok(rd) = fs::read_dir(&self.root) else { return };
        let langs: Vec<String> = rd.filter_map(|e| e.ok()).filter(|e| e.path().is_dir()).filter_map(|e| e.file_name().into_string().ok()).collect();
        for lang in langs {
            self.reload(&lang);
        }
    }

    pub fn reload(&mut self, lang: &str) {
        self.conns.retain(|p, _| !p.starts_with(self.root.join(lang)));
        let mut map = HashMap::new();
        for path in self.pack_files(lang) {
            match read_keys(&path) {
                Ok(keys) => {
                    for k in keys {
                        map.insert(k, path.clone());
                    }
                }
                Err(e) => log::warn!("skipping unreadable audio pack {}: {e}", path.display()),
            }
        }
        if map.is_empty() {
            self.index.remove(lang);
        } else {
            self.index.insert(lang.to_string(), map);
        }
    }

    pub fn has_language(&self, lang: &str) -> bool {
        self.index.contains_key(lang)
    }

    pub fn languages(&self) -> Vec<String> {
        let mut v: Vec<String> = self.index.keys().cloned().collect();
        v.sort();
        v
    }

    /// The clip for `text`, if an installed pack has it.
    pub fn clip(&mut self, lang: &str, text: &str) -> DbResult<Option<Vec<u8>>> {
        let k = key(text);
        let Some(path) = self.index.get(lang).and_then(|m| m.get(&k)).cloned() else { return Ok(None) };
        if !self.conns.contains_key(&path) {
            let c = Connection::open_with_flags(&path, OpenFlags::SQLITE_OPEN_READ_ONLY)?;
            self.conns.insert(path.clone(), c);
        }
        let conn = &self.conns[&path];
        Ok(conn.query_row("SELECT data FROM audio WHERE key = ?1", [&k], |r| r.get(0)).optional()?)
    }

    pub fn status(&self, lang: &str, offered: Option<&AudioLang>) -> LangStatus {
        let files = self.pack_files(lang);
        let installed_bytes = files.iter().filter_map(|p| fs::metadata(p).ok()).map(|m| m.len()).sum();
        let have: Vec<String> = files.iter().filter_map(|p| p.file_name()?.to_str().map(String::from)).collect();
        let (available_packs, available_bytes, missing_bytes) = match offered {
            Some(a) => (
                a.packs.len(),
                a.packs.iter().map(|p| p.size).sum(),
                a.packs.iter().filter(|p| !have.contains(&p.file)).map(|p| p.size).sum(),
            ),
            None => (0, 0, 0),
        };
        LangStatus { lang: lang.to_string(), installed_packs: files.len(), installed_bytes, available_packs, available_bytes, missing_bytes }
    }

    /// Delete every pack for `lang`.
    pub fn remove(&mut self, lang: &str) -> DbResult<()> {
        if !safe_name(lang) {
            return Err(DbError::Other("bad language code".into()));
        }
        self.conns.retain(|p, _| !p.starts_with(self.root.join(lang)));
        let dir = self.lang_dir(lang);
        if dir.exists() {
            fs::remove_dir_all(&dir)?;
        }
        self.index.remove(lang);
        Ok(())
    }

    /// Paths for a download: (directory, file names wanted, packs to fetch).
    pub fn plan(&self, lang: &str, offered: &AudioLang) -> DbResult<(PathBuf, Vec<Pack>)> {
        if !safe_name(lang) {
            return Err(DbError::Other("bad language code".into()));
        }
        for p in &offered.packs {
            if !safe_name(&p.file) || !p.file.ends_with(".sqlite") {
                return Err(DbError::Other(format!("bad pack name {}", p.file)));
            }
        }
        let dir = self.lang_dir(lang);
        let have: Vec<String> = self.pack_files(lang).iter().filter_map(|p| p.file_name()?.to_str().map(String::from)).collect();
        Ok((dir, offered.packs.iter().filter(|p| !have.contains(&p.file)).cloned().collect()))
    }

    /// After a download: drop packs the manifest no longer lists, then re-index.
    pub fn finish(&mut self, lang: &str, offered: &AudioLang) {
        self.conns.retain(|p, _| !p.starts_with(self.root.join(lang)));
        for path in self.pack_files(lang) {
            let name = path.file_name().and_then(|n| n.to_str()).unwrap_or("").to_string();
            if !offered.packs.iter().any(|p| p.file == name) {
                let _ = fs::remove_file(&path);
            }
        }
        self.reload(lang);
    }
}

fn read_keys(path: &Path) -> DbResult<Vec<String>> {
    let conn = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY)?;
    let mut stmt = conn.prepare("SELECT key FROM audio")?;
    let keys = stmt.query_map([], |r| r.get::<_, String>(0))?.collect::<Result<Vec<_>, _>>()?;
    Ok(keys)
}

/// Fetch, verify and install the packs in `todo` into `dir`. Safe to run
/// without holding the store lock; call `AudioStore::finish` afterwards.
pub async fn fetch_packs(dir: &Path, lang: &str, todo: &[Pack]) -> DbResult<usize> {
    fs::create_dir_all(dir)?;
    let client = reqwest::Client::new();
    for p in todo {
        if p.size > MAX_PACK_BYTES {
            return Err(DbError::Other(format!("audio pack {} is too large", p.file)));
        }
        let bytes = client.get(&p.url).send().await.map_err(other)?.error_for_status().map_err(other)?.bytes().await.map_err(other)?;
        install_pack(dir, lang, p, &bytes)?;
    }
    Ok(todo.len())
}

/// Verify one downloaded pack and move it into place.
pub fn install_pack(dir: &Path, lang: &str, p: &Pack, bytes: &[u8]) -> DbResult<()> {
    if bytes.len() as u64 != p.size {
        return Err(DbError::Other(format!("audio pack {}: size {} does not match manifest {}", p.file, bytes.len(), p.size)));
    }
    let digest: String = Sha256::digest(bytes).iter().map(|b| format!("{b:02x}")).collect();
    if !digest.eq_ignore_ascii_case(p.sha256.trim()) {
        return Err(DbError::Other(format!("audio pack {}: checksum does not match manifest", p.file)));
    }
    fs::create_dir_all(dir)?;
    let part = dir.join(format!("{}.part", p.file));
    fs::write(&part, bytes)?;
    let checked = (|| -> DbResult<()> {
        let conn = Connection::open_with_flags(&part, OpenFlags::SQLITE_OPEN_READ_ONLY)?;
        let ok: String = conn.query_row("PRAGMA quick_check", [], |r| r.get(0))?;
        if ok != "ok" {
            return Err(DbError::Other(format!("audio pack {} failed its integrity check", p.file)));
        }
        let found: Option<String> = conn.query_row("SELECT v FROM meta WHERE k = 'lang'", [], |r| r.get(0)).optional()?;
        if found.as_deref() != Some(lang) {
            return Err(DbError::Other(format!("audio pack {} is for {found:?}, expected {lang}", p.file)));
        }
        conn.query_row("SELECT COUNT(*) FROM audio", [], |r| r.get::<_, i64>(0))?;
        Ok(())
    })();
    if let Err(e) = checked {
        let _ = fs::remove_file(&part);
        return Err(e);
    }
    fs::rename(&part, dir.join(&p.file))?;
    Ok(())
}

#[cfg(test)]
pub(crate) mod tests {
    use super::*;
    use crate::db::tests::scratch_dir;

    pub fn pack_bytes(lang: &str, clips: &[(&str, &[u8])]) -> Vec<u8> {
        static N: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
        let n = N.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        let path = scratch_dir(&format!("audio-pack-src-{n}")).join("p.sqlite");
        let c = Connection::open(&path).unwrap();
        c.execute_batch("CREATE TABLE audio(key TEXT PRIMARY KEY, text TEXT NOT NULL, dur_ms INTEGER NOT NULL, data BLOB NOT NULL); CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);").unwrap();
        c.execute("INSERT INTO meta VALUES ('lang', ?1)", [lang]).unwrap();
        for (text, data) in clips {
            c.execute("INSERT INTO audio VALUES (?1, ?2, 100, ?3)", rusqlite::params![key(text), text, data]).unwrap();
        }
        drop(c);
        fs::read(&path).unwrap()
    }

    fn pack_for(file: &str, bytes: &[u8]) -> Pack {
        Pack {
            id: file.trim_end_matches(".sqlite").into(),
            file: file.into(),
            url: String::new(),
            sha256: Sha256::digest(bytes).iter().map(|b| format!("{b:02x}")).collect(),
            size: bytes.len() as u64,
            items: 1,
        }
    }

    #[test]
    fn key_ignores_stress_case_of_spacing_and_normalisation() {
        assert_eq!(key("Приві́т,  як справи?"), key(" Привіт, як справи? "));
        // decomposed і + combining diaeresis vs precomposed ї
        assert_eq!(key("ї"), key("і\u{0308}"));
        assert_ne!(key("Bonjour"), key("bonjour"));
        assert_eq!(key("x").len(), 32);
        // Shared with content/generation/core/audio_key.py (test vectors from the generator).
        assert_eq!(key("Приві́т,  як справи?"), "8c1f507cc4f6f1ad11c6e1c3a3cff370");
        assert_eq!(key(" Bonjour ! "), "bc7444869484dd1ed34bfc4465724b88");
    }

    #[test]
    fn installs_verified_packs_finds_clips_and_prunes() {
        let app = scratch_dir("audio-store");
        let mut store = AudioStore::open(&app);
        let a = pack_bytes("uk", &[("Приві́т", b"clip-a")]);
        let b = pack_bytes("uk", &[("дякую", b"clip-b"), ("так", b"clip-c")]);
        let offered = AudioLang { packs: vec![pack_for("unit-a-1.sqlite", &a), pack_for("unit-b-1.sqlite", &b)], ..Default::default() };

        let (dir, todo) = store.plan("uk", &offered).unwrap();
        assert_eq!(todo.len(), 2);
        install_pack(&dir, "uk", &todo[0], &a).unwrap();
        install_pack(&dir, "uk", &todo[1], &b).unwrap();
        store.finish("uk", &offered);
        assert!(store.has_language("uk"));
        assert_eq!(store.clip("uk", "Привіт").unwrap().as_deref(), Some(&b"clip-a"[..]));
        assert_eq!(store.clip("uk", "так").unwrap().as_deref(), Some(&b"clip-c"[..]));
        assert_eq!(store.clip("uk", "ні").unwrap(), None);
        assert_eq!(store.status("uk", Some(&offered)).missing_bytes, 0);

        // A new manifest without unit-a: nothing to fetch, and unit-a is pruned.
        let newer = AudioLang { packs: vec![offered.packs[1].clone()], ..Default::default() };
        assert!(store.plan("uk", &newer).unwrap().1.is_empty());
        store.finish("uk", &newer);
        assert_eq!(store.clip("uk", "Привіт").unwrap(), None);

        store.remove("uk").unwrap();
        assert!(!store.has_language("uk"));
    }

    #[test]
    fn rejects_bad_packs() {
        let app = scratch_dir("audio-bad");
        let store = AudioStore::open(&app);
        let a = pack_bytes("uk", &[("так", b"x")]);
        let dir = app.join("audio/fr");
        fs::create_dir_all(&dir).unwrap();
        // wrong language
        assert!(install_pack(&dir, "fr", &pack_for("p.sqlite", &a), &a).is_err());
        // wrong hash
        let mut p = pack_for("p.sqlite", &a);
        p.sha256 = "00".repeat(32);
        assert!(install_pack(&dir, "uk", &p, &a).is_err());
        // not a database
        assert!(install_pack(&dir, "uk", &pack_for("p.sqlite", b"nope"), b"nope").is_err());
        assert!(!dir.join("p.sqlite").exists());
        // path tricks in names
        let evil = AudioLang { packs: vec![Pack { file: "../x.sqlite".into(), ..pack_for("p.sqlite", &a) }], ..Default::default() };
        assert!(store.plan("uk", &evil).is_err());
        assert!(store.plan("../uk", &AudioLang::default()).is_err());
    }
}

/// Shared handle used by the Tauri commands and the web server.
pub struct Audio(pub std::sync::Mutex<AudioStore>);

/// Status of every language the content offers, against the server's manifest.
/// `online` is false when the manifest could not be fetched.
pub async fn status_all(audio: &Audio, langs: &[String]) -> serde_json::Value {
    let manifest = crate::updates::fetch_manifest().await;
    let store = audio.0.lock().unwrap();
    let list: Vec<LangStatus> = langs
        .iter()
        .map(|l| store.status(l, manifest.as_ref().ok().and_then(|m| m.audio.get(l))))
        .collect();
    serde_json::json!({ "online": manifest.is_ok(), "languages": list })
}

/// Download whatever `lang` is missing, prune stale packs, re-index.
pub async fn download(audio: &Audio, lang: &str) -> DbResult<LangStatus> {
    let manifest = crate::updates::fetch_manifest().await?;
    let offered = manifest.audio.get(lang).cloned().ok_or_else(|| DbError::Other(format!("no audio is available for {lang} yet")))?;
    let (dir, todo) = audio.0.lock().unwrap().plan(lang, &offered)?;
    fetch_packs(&dir, lang, &todo).await?;
    let mut store = audio.0.lock().unwrap();
    store.finish(lang, &offered);
    Ok(store.status(lang, Some(&offered)))
}
