//! Tauri command wrappers; the logic and SQL live in `queries.rs`.

use crate::db::DbResult;
use crate::queries::{self, Db};
use serde_json::{Map, Value};
use tauri::State;

type Rows = Vec<Map<String, Value>>;

#[tauri::command]
pub fn app_info(state: State<'_, Db>) -> DbResult<Value> {
    queries::app_info(&state)
}

#[tauri::command]
pub fn languages(state: State<'_, Db>) -> DbResult<Rows> {
    queries::languages(&state)
}

#[tauri::command]
pub fn difficulties(state: State<'_, Db>) -> DbResult<Rows> {
    queries::difficulties(&state)
}

#[tauri::command]
pub fn recent_user(state: State<'_, Db>) -> DbResult<Option<Map<String, Value>>> {
    queries::recent_user(&state)
}

#[tauri::command]
pub fn login(state: State<'_, Db>, name: String) -> DbResult<Map<String, Value>> {
    queries::login(&state, name)
}

#[tauri::command]
pub fn settings_get(state: State<'_, Db>, user_id: i64) -> DbResult<Map<String, Value>> {
    queries::settings_get(&state, user_id)
}

#[tauri::command]
pub fn settings_set(state: State<'_, Db>, user_id: i64, name: String, value: String) -> DbResult<()> {
    queries::settings_set(&state, user_id, name, value)
}

#[tauri::command]
pub fn topics_with_progress(state: State<'_, Db>, user_id: i64, language: String, difficulty: String, exercise_type: Option<String>) -> DbResult<Rows> {
    queries::topics_with_progress(&state, user_id, language, difficulty, exercise_type)
}

#[tauri::command]
pub fn progress_summary(state: State<'_, Db>, user_id: i64, language: String, difficulty: String) -> DbResult<Value> {
    queries::progress_summary(&state, user_id, language, difficulty)
}

#[tauri::command]
pub fn next_exercise(state: State<'_, Db>, user_id: i64, topic_id: i64, language: String, difficulty: String, exercise_type: String, exclude: Vec<i64>) -> DbResult<Option<Map<String, Value>>> {
    queries::next_exercise(&state, user_id, topic_id, language, difficulty, exercise_type, exclude)
}

#[tauri::command]
pub fn study_set(state: State<'_, Db>, user_id: i64, topic_id: Option<i64>, language: String, difficulty: String, count: i64) -> DbResult<Rows> {
    queries::study_set(&state, user_id, topic_id, language, difficulty, count)
}

#[tauri::command]
pub fn exercise_detail(state: State<'_, Db>, exercise_id: i64) -> DbResult<Value> {
    queries::exercise_detail(&state, exercise_id)
}

#[tauri::command]
pub fn record_attempt(state: State<'_, Db>, user_id: i64, exercise_id: i64, correct: bool) -> DbResult<()> {
    queries::record_attempt(&state, user_id, exercise_id, correct)
}

#[tauri::command]
pub fn failed_exercises(state: State<'_, Db>, user_id: i64, language: String, difficulty: String) -> DbResult<Rows> {
    queries::failed_exercises(&state, user_id, language, difficulty)
}

#[tauri::command]
pub fn reset_progress(state: State<'_, Db>, user_id: i64) -> DbResult<()> {
    queries::reset_progress(&state, user_id)
}

#[tauri::command]
pub fn chat_list(state: State<'_, Db>, user_id: i64) -> DbResult<Rows> {
    queries::chat_list(&state, user_id)
}

#[tauri::command]
pub fn chat_create(state: State<'_, Db>, user_id: i64, language: String, difficulty: String, model: String, name: Option<String>) -> DbResult<i64> {
    queries::chat_create(&state, user_id, language, difficulty, model, name)
}

#[tauri::command]
pub fn chat_messages(state: State<'_, Db>, chat_id: i64) -> DbResult<Rows> {
    queries::chat_messages(&state, chat_id)
}

#[tauri::command]
pub fn chat_add_message(state: State<'_, Db>, chat_id: i64, role: String, content: String) -> DbResult<()> {
    queries::chat_add_message(&state, chat_id, role, content)
}

#[tauri::command]
pub fn chat_rename(state: State<'_, Db>, chat_id: i64, name: String) -> DbResult<()> {
    queries::chat_rename(&state, chat_id, name)
}

#[tauri::command]
pub fn chat_delete(state: State<'_, Db>, user_id: i64, chat_id: i64) -> DbResult<()> {
    queries::chat_delete(&state, user_id, chat_id)
}

// ---- content updates (see updates.rs)

fn current_content_version(state: &Db) -> Option<i64> {
    queries::app_info(state)
        .ok()
        .and_then(|v| v["contentVersion"].as_str().and_then(|s| s.parse().ok()))
}

#[tauri::command]
pub async fn content_update_check(
    app: tauri::AppHandle,
    state: State<'_, Db>,
) -> DbResult<crate::updates::UpdateStatus> {
    let current = current_content_version(&state);
    let dir = app_dir(&app)?;
    let manifest = crate::updates::fetch_manifest().await?;
    Ok(crate::updates::status(&dir, current, &manifest))
}

/// Download and stage the newest content if there is one; returns the status afterwards.
#[tauri::command]
pub async fn content_update_download(
    app: tauri::AppHandle,
    state: State<'_, Db>,
) -> DbResult<crate::updates::UpdateStatus> {
    let current = current_content_version(&state);
    let dir = app_dir(&app)?;
    let manifest = crate::updates::fetch_manifest().await?;
    if crate::updates::status(&dir, current, &manifest).update_available {
        crate::updates::download(&dir, &manifest).await?;
    }
    Ok(crate::updates::status(&dir, current, &manifest))
}

#[tauri::command]
pub fn restart_app(app: tauri::AppHandle) {
    app.restart();
}

fn app_dir(app: &tauri::AppHandle) -> DbResult<std::path::PathBuf> {
    use tauri::Manager;
    app.path()
        .app_data_dir()
        .map_err(|e| crate::db::DbError::Other(e.to_string()))
}

#[tauri::command]
pub fn home_summary(state: State<'_, Db>, user_id: i64, language: String, difficulty: String) -> DbResult<Value> {
    queries::home_summary(&state, user_id, language, difficulty)
}

// ---- pronunciation audio (see audio.rs)

fn language_codes(state: &Db) -> DbResult<Vec<String>> {
    Ok(queries::languages(state)?
        .iter()
        .filter_map(|r| r.get("code").and_then(|c| c.as_str()).map(String::from))
        .collect())
}

#[tauri::command]
pub async fn audio_status(state: State<'_, Db>, audio: State<'_, crate::audio::Audio>) -> DbResult<Value> {
    let langs = language_codes(&state)?;
    Ok(crate::audio::status_all(&audio, &langs).await)
}

#[tauri::command]
pub async fn audio_download(audio: State<'_, crate::audio::Audio>, lang: String) -> DbResult<crate::audio::LangStatus> {
    crate::audio::download(&audio, &lang).await
}

#[tauri::command]
pub fn audio_remove(audio: State<'_, crate::audio::Audio>, lang: String) -> DbResult<()> {
    audio.0.lock().unwrap().remove(&lang)
}

/// Language codes with audio installed.
#[tauri::command]
pub fn audio_languages(audio: State<'_, crate::audio::Audio>) -> Vec<String> {
    audio.0.lock().unwrap().languages()
}

/// The clip for `text` as raw bytes (an ArrayBuffer in JS); empty when there is none.
#[tauri::command]
pub fn audio_clip(audio: State<'_, crate::audio::Audio>, lang: String, text: String) -> DbResult<tauri::ipc::Response> {
    let bytes = audio.0.lock().unwrap().clip(&lang, &text)?.unwrap_or_default();
    Ok(tauri::ipc::Response::new(bytes))
}
