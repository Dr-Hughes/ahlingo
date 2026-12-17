mod commands;
pub mod queries;
pub mod db;
pub mod updates;
pub mod audio;

use queries::Db;
use std::sync::Mutex;
use tauri::Manager;

#[cfg_attr(mobile, tauri::mobile_entry_point)]
pub fn run() {
  tauri::Builder::default()
    .plugin(tauri_plugin_http::init())
    .plugin(tauri_plugin_opener::init())
    .setup(|app| {
      if cfg!(debug_assertions) {
        app.handle().plugin(
          tauri_plugin_log::Builder::default()
            .level(log::LevelFilter::Info)
            .build(),
        )?;
      }
      let dir = app.path().app_data_dir()?;
      let conn = db::open(&dir)?;
      app.manage(Db(Mutex::new(conn)));
      app.manage(audio::Audio(Mutex::new(audio::AudioStore::open(&dir))));
      Ok(())
    })
    .invoke_handler(tauri::generate_handler![
      commands::app_info,
      commands::languages,
      commands::difficulties,
      commands::recent_user,
      commands::login,
      commands::settings_get,
      commands::settings_set,
      commands::topics_with_progress,
      commands::progress_summary,
      commands::next_exercise,
      commands::study_set,
      commands::exercise_detail,
      commands::record_attempt,
      commands::failed_exercises,
      commands::reset_progress,
      commands::chat_list,
      commands::chat_create,
      commands::chat_messages,
      commands::chat_add_message,
      commands::chat_rename,
      commands::chat_delete,
      commands::content_update_check,
      commands::content_update_download,
      commands::restart_app,
      commands::home_summary,
      commands::audio_status,
      commands::audio_download,
      commands::audio_remove,
      commands::audio_languages,
      commands::audio_clip,
    ])
    .run(tauri::generate_context!())
    .expect("error while building tauri application");
}
