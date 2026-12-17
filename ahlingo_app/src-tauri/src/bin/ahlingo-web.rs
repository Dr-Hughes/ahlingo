//! AhLingo in a browser: serves the web build of the front end (`npm run
//! build:web`, into `dist-web/`) and answers the same commands the Tauri app
//! does, as `POST /api/<command>` with the invoke arguments as JSON. Meant for
//! testing on your own devices over a private network such as a tailnet: it has
//! no login, and everyone who can reach it shares one set of users and progress.
//!
//!   cargo run --release --features web --bin ahlingo-web -- \
//!       [--addr 127.0.0.1:5180] [--data DIR] [--dist DIR]
//!
//! The tutor's AI server is reached through `/llm?target=<url>`, but only for
//! hosts listed in AHLINGO_WEB_LLM_HOSTS (comma-separated).

use ahlingo_lib::audio::{self, Audio, AudioStore};
use ahlingo_lib::db::{self, DbError};
use ahlingo_lib::queries::{self, Db};
use ahlingo_lib::updates;
use axum::body::{Body, Bytes};
use axum::extract::{Path as UrlPath, Query, State};
use axum::http::{HeaderMap, HeaderValue, Method, StatusCode, header};
use axum::response::{IntoResponse, Response};
use axum::routing::{any, post};
use axum::{Json, Router};
use serde::de::DeserializeOwned;
use serde_json::Value;
use std::collections::HashMap;
use std::path::PathBuf;
use std::sync::{Arc, Mutex};
use tauri_plugin_http::reqwest;
use tower_http::services::{ServeDir, ServeFile};

struct App {
    db: Db,
    audio: Audio,
    dir: PathBuf,
    llm_hosts: Vec<String>,
    http: reqwest::Client,
}

type Shared = Arc<App>;

fn arg_value(a: &[String], flag: &str) -> Option<String> {
    a.iter().position(|x| x == flag).and_then(|i| a.get(i + 1)).cloned()
}

#[tokio::main]
async fn main() {
    let args: Vec<String> = std::env::args().collect();
    let addr = arg_value(&args, "--addr").unwrap_or_else(|| "127.0.0.1:5180".into());
    let home = std::env::var("HOME").unwrap_or_else(|_| ".".into());
    let dir = arg_value(&args, "--data")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(home).join(".local/share/ahlingo-web"));
    let dist = arg_value(&args, "--dist")
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../dist-web"));
    if !dist.join("index.html").exists() {
        eprintln!("no web build at {} (run `npm run build:web` first)", dist.display());
        std::process::exit(1);
    }
    let llm_hosts = std::env::var("AHLINGO_WEB_LLM_HOSTS")
        .unwrap_or_default()
        .split(',')
        .map(|s| s.trim().to_lowercase())
        .filter(|s| !s.is_empty())
        .collect();

    let conn = db::open(&dir).expect("open databases");
    let app = Arc::new(App {
        db: Db(Mutex::new(conn)),
        audio: Audio(Mutex::new(AudioStore::open(&dir))),
        dir: dir.clone(),
        llm_hosts,
        http: reqwest::Client::new(),
    });

    let index = ServeFile::new(dist.join("index.html"));
    let router = Router::new()
        .route("/api/{cmd}", post(command))
        .route("/llm", any(llm))
        .fallback_service(ServeDir::new(&dist).fallback(index))
        .with_state(app);

    println!("AhLingo web: http://{addr} (data {}, front end {})", dir.display(), dist.display());
    let listener = tokio::net::TcpListener::bind(&addr).await.expect("bind");
    axum::serve(listener, router).await.expect("serve");
}

// ---- commands

struct ApiError(String);

impl From<DbError> for ApiError {
    fn from(e: DbError) -> Self {
        ApiError(e.to_string())
    }
}

impl IntoResponse for ApiError {
    fn into_response(self) -> Response {
        (StatusCode::INTERNAL_SERVER_ERROR, Json(Value::String(self.0))).into_response()
    }
}

fn arg<T: DeserializeOwned>(v: &Value, key: &str) -> Result<T, ApiError> {
    serde_json::from_value(v.get(key).cloned().unwrap_or(Value::Null)).map_err(|e| ApiError(format!("argument {key}: {e}")))
}

fn ok<T: serde::Serialize>(v: T) -> Result<Response, ApiError> {
    Ok(Json(serde_json::to_value(v).map_err(|e| ApiError(e.to_string()))?).into_response())
}

fn current_content_version(db: &Db) -> Option<i64> {
    queries::app_info(db).ok().and_then(|v| v["contentVersion"].as_str().and_then(|s| s.parse().ok()))
}

async fn command(State(app): State<Shared>, UrlPath(cmd): UrlPath<String>, body: Option<Json<Value>>) -> Result<Response, ApiError> {
    let a = body.map(|Json(v)| v).unwrap_or(Value::Null);
    let db = &app.db;
    match cmd.as_str() {
        "app_info" => ok(queries::app_info(db)?),
        "languages" => ok(queries::languages(db)?),
        "difficulties" => ok(queries::difficulties(db)?),
        "recent_user" => ok(queries::recent_user(db)?),
        "login" => ok(queries::login(db, arg(&a, "name")?)?),
        "settings_get" => ok(queries::settings_get(db, arg(&a, "userId")?)?),
        "settings_set" => ok(queries::settings_set(db, arg(&a, "userId")?, arg(&a, "name")?, arg(&a, "value")?)?),
        "topics_with_progress" => ok(queries::topics_with_progress(db, arg(&a, "userId")?, arg(&a, "language")?, arg(&a, "difficulty")?, arg(&a, "exerciseType")?)?),
        "progress_summary" => ok(queries::progress_summary(db, arg(&a, "userId")?, arg(&a, "language")?, arg(&a, "difficulty")?)?),
        "home_summary" => ok(queries::home_summary(db, arg(&a, "userId")?, arg(&a, "language")?, arg(&a, "difficulty")?)?),
        "next_exercise" => ok(queries::next_exercise(db, arg(&a, "userId")?, arg(&a, "topicId")?, arg(&a, "language")?, arg(&a, "difficulty")?, arg(&a, "exerciseType")?, arg(&a, "exclude")?)?),
        "study_set" => ok(queries::study_set(db, arg(&a, "userId")?, arg(&a, "topicId")?, arg(&a, "language")?, arg(&a, "difficulty")?, arg(&a, "count")?)?),
        "exercise_detail" => ok(queries::exercise_detail(db, arg(&a, "exerciseId")?)?),
        "record_attempt" => ok(queries::record_attempt(db, arg(&a, "userId")?, arg(&a, "exerciseId")?, arg(&a, "correct")?)?),
        "failed_exercises" => ok(queries::failed_exercises(db, arg(&a, "userId")?, arg(&a, "language")?, arg(&a, "difficulty")?)?),
        "reset_progress" => ok(queries::reset_progress(db, arg(&a, "userId")?)?),
        "chat_list" => ok(queries::chat_list(db, arg(&a, "userId")?)?),
        "chat_create" => ok(queries::chat_create(db, arg(&a, "userId")?, arg(&a, "language")?, arg(&a, "difficulty")?, arg(&a, "model")?, arg(&a, "name")?)?),
        "chat_messages" => ok(queries::chat_messages(db, arg(&a, "chatId")?)?),
        "chat_add_message" => ok(queries::chat_add_message(db, arg(&a, "chatId")?, arg(&a, "role")?, arg(&a, "content")?)?),
        "chat_rename" => ok(queries::chat_rename(db, arg(&a, "chatId")?, arg(&a, "name")?)?),
        "chat_delete" => ok(queries::chat_delete(db, arg(&a, "userId")?, arg(&a, "chatId")?)?),

        "content_update_check" => {
            let m = updates::fetch_manifest().await?;
            ok(updates::status(&app.dir, current_content_version(db), &m))
        }
        "content_update_download" => {
            let current = current_content_version(db);
            let m = updates::fetch_manifest().await?;
            if updates::status(&app.dir, current, &m).update_available {
                updates::download(&app.dir, &m).await?;
            }
            ok(updates::status(&app.dir, current, &m))
        }
        // No process to restart: reopen the databases, which installs a staged download.
        "restart_app" => {
            let conn = db::open(&app.dir)?;
            *app.db.0.lock().unwrap() = conn;
            ok(Value::Null)
        }

        "audio_status" => {
            let langs: Vec<String> = queries::languages(db)?
                .iter()
                .filter_map(|r| r.get("code").and_then(|c| c.as_str()).map(String::from))
                .collect();
            ok(audio::status_all(&app.audio, &langs).await)
        }
        "audio_download" => ok(audio::download(&app.audio, &arg::<String>(&a, "lang")?).await?),
        "audio_remove" => ok(app.audio.0.lock().unwrap().remove(&arg::<String>(&a, "lang")?)?),
        "audio_languages" => ok(app.audio.0.lock().unwrap().languages()),
        "audio_clip" => {
            let bytes = app.audio.0.lock().unwrap().clip(&arg::<String>(&a, "lang")?, &arg::<String>(&a, "text")?)?.unwrap_or_default();
            Ok(([(header::CONTENT_TYPE, "audio/webm")], bytes).into_response())
        }
        // Opener and other plugin calls have no meaning here.
        c if c.starts_with("plugin:") => ok(Value::Null),
        other => Err(ApiError(format!("unknown command {other}"))),
    }
}

// ---- tutor proxy: the browser can't call the AI server directly (CORS), and
// the desktop app goes through Rust anyway. Allowed hosts only.

async fn llm(
    State(app): State<Shared>,
    method: Method,
    Query(q): Query<HashMap<String, String>>,
    headers: HeaderMap,
    body: Bytes,
) -> Response {
    let Some(target) = q.get("target") else { return (StatusCode::BAD_REQUEST, "missing target").into_response() };
    let Ok(url) = reqwest::Url::parse(target) else { return (StatusCode::BAD_REQUEST, "bad target").into_response() };
    let host = url.host_str().unwrap_or("").to_lowercase();
    if !matches!(url.scheme(), "http" | "https") || !app.llm_hosts.contains(&host) {
        return (StatusCode::FORBIDDEN, format!("{host} is not in AHLINGO_WEB_LLM_HOSTS")).into_response();
    }
    let mut req = app.http.request(method, url).body(body.to_vec());
    for name in [header::CONTENT_TYPE, header::AUTHORIZATION, header::ACCEPT] {
        if let Some(v) = headers.get(&name) {
            req = req.header(name.as_str(), v.as_bytes());
        }
    }
    match req.send().await {
        Ok(res) => {
            let status = StatusCode::from_u16(res.status().as_u16()).unwrap_or(StatusCode::BAD_GATEWAY);
            let ctype = res.headers().get("content-type").and_then(|v| HeaderValue::from_bytes(v.as_bytes()).ok());
            let mut out = Response::new(Body::from_stream(res.bytes_stream()));
            *out.status_mut() = status;
            if let Some(c) = ctype {
                out.headers_mut().insert(header::CONTENT_TYPE, c);
            }
            out
        }
        Err(e) => (StatusCode::BAD_GATEWAY, e.to_string()).into_response(),
    }
}
