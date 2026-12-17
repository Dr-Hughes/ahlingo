//! The app's whole data API, as plain functions over `Db` (unit-testable);
//! `commands.rs` exposes each as a Tauri command. Rows come back as JSON objects
//! keyed by column name (see `db::query_json`).

use crate::db::{self, DbError, DbResult};
use rusqlite::{params, Connection, OptionalExtension};
use serde_json::{json, Map, Value};
use std::sync::Mutex;

pub struct Db(pub Mutex<Connection>);

type Rows = Vec<Map<String, Value>>;

fn with<T>(db: &Db, f: impl FnOnce(&Connection) -> DbResult<T>) -> DbResult<T> {
    let conn = db.0.lock().map_err(|_| DbError::Other("database lock poisoned".into()))?;
    f(&conn)
}

const EXERCISE_TYPES: &[(&str, &str)] = &[
    ("pairs", "pair_exercises"),
    ("conversation", "conversation_exercises"),
    ("translation", "translation_exercises"),
    ("fill_in_blank", "fill_in_blank_exercises"),
];

fn detail_table(exercise_type: &str) -> DbResult<&'static str> {
    EXERCISE_TYPES
        .iter()
        .find(|(t, _)| *t == exercise_type)
        .map(|(_, table)| *table)
        .ok_or_else(|| DbError::Other(format!("unknown exercise type {exercise_type}")))
}

/// Exercises for a language and difficulty (optionally one type) that have
/// detail rows. Parameters: ?1 language, ?2 difficulty, ?3 type or NULL.
const EXERCISES_CTE: &str = "
WITH ex AS (
  SELECT ei.* FROM content.exercises_info ei
  JOIN content.languages l ON l.id = ei.language_id
  JOIN content.difficulties d ON d.id = ei.difficulty_id
  WHERE l.language = ?1 AND d.difficulty_level = ?2
    AND (?3 IS NULL OR ei.exercise_type = ?3)
    AND CASE ei.exercise_type
      WHEN 'pairs' THEN EXISTS (SELECT 1 FROM content.pair_exercises x WHERE x.exercise_id = ei.id)
      WHEN 'conversation' THEN EXISTS (SELECT 1 FROM content.conversation_exercises x WHERE x.exercise_id = ei.id)
      WHEN 'translation' THEN EXISTS (SELECT 1 FROM content.translation_exercises x WHERE x.exercise_id = ei.id)
      WHEN 'fill_in_blank' THEN EXISTS (SELECT 1 FROM content.fill_in_blank_exercises x WHERE x.exercise_id = ei.id)
      ELSE 0 END
),
-- Per exercise: attempted / ever correct for user ?4. Attempts match on
-- exercise_name, which survives content regeneration (ids do not).
status AS (
  SELECT ex.id,
    EXISTS (SELECT 1 FROM user_exercise_attempts a WHERE a.user_id = ?4 AND a.exercise_name = ex.exercise_name) AS attempted,
    EXISTS (SELECT 1 FROM user_exercise_attempts a WHERE a.user_id = ?4 AND a.exercise_name = ex.exercise_name AND a.is_correct = 1) AS correct
  FROM ex
)";

pub fn app_info(db: &Db) -> DbResult<Value> {
    with(db, |c| {
        let version: Option<String> = c
            .query_row("SELECT value FROM content.database_metadata WHERE key = 'version'", [], |r| r.get(0))
            .optional()?;
        Ok(json!({
            "contentVersion": version,
            "hasVocabulary": db::content_has_table(c, "vocabulary"),
        }))
    })
}

pub fn languages(db: &Db) -> DbResult<Rows> {
    with(db, |c| db::query_json(c, "SELECT * FROM content.languages ORDER BY language", []))
}

pub fn difficulties(db: &Db) -> DbResult<Rows> {
    with(db, |c| db::query_json(c, "SELECT * FROM content.difficulties ORDER BY id", []))
}

// ---- users and settings ----

pub fn recent_user(db: &Db) -> DbResult<Option<Map<String, Value>>> {
    with(db, |c| {
        Ok(db::query_json(c, "SELECT * FROM users ORDER BY last_login DESC LIMIT 1", [])?.pop())
    })
}

pub fn login(db: &Db, name: String) -> DbResult<Map<String, Value>> {
    let name = name.trim().to_string();
    if name.is_empty() {
        return Err(DbError::Other("name is empty".into()));
    }
    with(db, |c| {
        c.execute(
            "INSERT INTO users (name, last_login) VALUES (?1, datetime('now'))
             ON CONFLICT(name) DO UPDATE SET last_login = datetime('now')",
            [&name],
        )?;
        db::query_json(c, "SELECT * FROM users WHERE name = ?1", [&name])?
            .pop()
            .ok_or_else(|| DbError::Other("user not found".into()))
    })
}

pub fn settings_get(db: &Db, user_id: i64) -> DbResult<Map<String, Value>> {
    with(db, |c| {
        let mut stmt = c.prepare("SELECT setting_name, setting_value FROM user_settings WHERE user_id = ?1")?;
        let rows = stmt.query_map([user_id], |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?)))?;
        let mut out = Map::new();
        for row in rows {
            let (k, v) = row?;
            out.insert(k, Value::String(v));
        }
        Ok(out)
    })
}

pub fn settings_set(db: &Db, user_id: i64, name: String, value: String) -> DbResult<()> {
    with(db, |c| {
        c.execute(
            "INSERT INTO user_settings (user_id, setting_name, setting_value) VALUES (?1, ?2, ?3)
             ON CONFLICT(user_id, setting_name) DO UPDATE SET setting_value = excluded.setting_value",
            params![user_id, name, value],
        )?;
        Ok(())
    })
}

// ---- topics, exercises, progress ----

pub fn topics_with_progress(db: &Db, user_id: i64, language: String, difficulty: String, exercise_type: Option<String>) -> DbResult<Rows> {
    with(db, |c| {
        let sql = format!(
            "{EXERCISES_CTE}
            SELECT t.id, t.topic,
              COUNT(ex.id) AS total,
              COALESCE(SUM(s.attempted), 0) AS attempted,
              COALESCE(SUM(s.correct), 0) AS correct,
              GROUP_CONCAT(DISTINCT ex.exercise_type) AS types
            FROM content.topics t
            JOIN ex ON ex.topic_id = t.id
            JOIN status s ON s.id = ex.id
            GROUP BY t.id, t.topic
            ORDER BY t.topic"
        );
        db::query_json(c, &sql, params![language, difficulty, exercise_type, user_id])
    })
}

pub fn progress_summary(db: &Db, user_id: i64, language: String, difficulty: String) -> DbResult<Value> {
    with(db, |c| {
        let sql = format!(
            "{EXERCISES_CTE}
            SELECT COUNT(*) AS total, COALESCE(SUM(attempted), 0) AS attempted, COALESCE(SUM(correct), 0) AS correct
            FROM status"
        );
        let row = db::query_json(c, &sql, params![language, difficulty, Option::<String>::None, user_id])?;
        Ok(Value::Object(row.into_iter().next().unwrap_or_default()))
    })
}

/// Everything the home screen shows for one language and level: progress per
/// exercise type, how many mistakes are waiting, and the user's practice days
/// (all languages) for the last ~year, as local dates.
pub fn home_summary(db: &Db, user_id: i64, language: String, difficulty: String) -> DbResult<Value> {
    with(db, |c| {
        let sql = format!(
            "{EXERCISES_CTE}
            SELECT ex.exercise_type AS type, COUNT(*) AS total,
              COALESCE(SUM(s.attempted), 0) AS attempted, COALESCE(SUM(s.correct), 0) AS correct,
              COALESCE(SUM(s.attempted AND NOT s.correct), 0) AS mistakes
            FROM ex JOIN status s ON s.id = ex.id
            GROUP BY ex.exercise_type"
        );
        let per_type = db::query_json(c, &sql, params![language, difficulty, Option::<String>::None, user_id])?;
        let activity = db::query_json(
            c,
            "SELECT date(attempt_date, 'localtime') AS day, COUNT(*) AS answered, SUM(is_correct) AS correct
             FROM user_exercise_attempts
             WHERE user_id = ?1 AND attempt_date >= datetime('now', '-371 days')
             GROUP BY day ORDER BY day",
            params![user_id],
        )?;
        let today: String = c.query_row("SELECT date('now', 'localtime')", [], |r| r.get(0))?;
        Ok(json!({ "perType": per_type, "activity": activity, "today": today }))
    })
}

/// A random exercise of one type in a topic, preferring ones the user has not
/// yet got right, and avoiding `exclude` (recently shown ids).
pub fn next_exercise(db: &Db, user_id: i64, topic_id: i64, language: String, difficulty: String, exercise_type: String, exclude: Vec<i64>) -> DbResult<Option<Map<String, Value>>> {
    detail_table(&exercise_type)?;
    let exclude = serde_json::to_string(&exclude).unwrap_or_else(|_| "[]".into());
    with(db, |c| {
        let sql = format!(
            "{EXERCISES_CTE}
            SELECT ex.*, t.topic AS topic_name FROM ex
            JOIN status s ON s.id = ex.id
            JOIN content.topics t ON t.id = ex.topic_id
            WHERE ex.topic_id = ?5
            ORDER BY ex.id IN (SELECT value FROM json_each(?6)), s.correct, RANDOM()
            LIMIT 1"
        );
        Ok(db::query_json(c, &sql, params![language, difficulty, exercise_type, user_id, topic_id, exclude])?.pop())
    })
}

/// A mixed set of exercises across types for one topic (study / shuffle mode).
pub fn study_set(db: &Db, user_id: i64, topic_id: Option<i64>, language: String, difficulty: String, count: i64) -> DbResult<Rows> {
    with(db, |c| {
        let sql = format!(
            "{EXERCISES_CTE}
            SELECT ex.*, t.topic AS topic_name FROM ex
            JOIN status s ON s.id = ex.id
            JOIN content.topics t ON t.id = ex.topic_id
            WHERE ?5 IS NULL OR ex.topic_id = ?5
            ORDER BY s.correct, RANDOM()
            LIMIT ?6"
        );
        db::query_json(c, &sql, params![language, difficulty, Option::<String>::None, user_id, topic_id, count])
    })
}

/// Everything needed to render one exercise: its info row, its detail rows,
/// and for conversations the summary plus distractor summaries.
pub fn exercise_detail(db: &Db, exercise_id: i64) -> DbResult<Value> {
    with(db, |c| {
        let info = db::query_json(
            c,
            "SELECT ei.*, t.topic AS topic_name FROM content.exercises_info ei
             JOIN content.topics t ON t.id = ei.topic_id WHERE ei.id = ?1",
            [exercise_id],
        )?
        .pop()
        .ok_or_else(|| DbError::Other(format!("exercise {exercise_id} not found")))?;
        let exercise_type = info.get("exercise_type").and_then(Value::as_str).unwrap_or("").to_string();
        let table = detail_table(&exercise_type)?;
        let rows = db::query_json(c, &format!("SELECT * FROM content.{table} WHERE exercise_id = ?1 ORDER BY id"), [exercise_id])?;
        let mut out = json!({ "info": info, "rows": rows });
        if exercise_type == "conversation" {
            let summary: Option<String> = c
                .query_row("SELECT summary FROM content.conversation_summaries WHERE exercise_id = ?1", [exercise_id], |r| r.get(0))
                .optional()?;
            // Distractors come from the same language so they read alike.
            let distractors = db::query_json(
                c,
                "SELECT cs.summary FROM content.conversation_summaries cs
                 JOIN content.exercises_info ei ON ei.id = cs.exercise_id
                 WHERE cs.exercise_id != ?1
                   AND ei.language_id = (SELECT language_id FROM content.exercises_info WHERE id = ?1)
                 ORDER BY RANDOM() LIMIT 2",
                [exercise_id],
            )?;
            out["summary"] = json!(summary);
            out["distractors"] = Value::Array(distractors.into_iter().filter_map(|mut r| r.remove("summary")).collect());
        }
        Ok(out)
    })
}

pub fn record_attempt(db: &Db, user_id: i64, exercise_id: i64, correct: bool) -> DbResult<()> {
    with(db, |c| {
        c.execute(
            "INSERT INTO user_exercise_attempts (user_id, exercise_id, exercise_name, is_correct, attempt_date)
             SELECT ?1, ?2, exercise_name, ?3, datetime('now') FROM content.exercises_info WHERE id = ?2",
            params![user_id, exercise_id, correct],
        )?;
        Ok(())
    })
}

/// Exercises the user has got wrong and never yet right.
pub fn failed_exercises(db: &Db, user_id: i64, language: String, difficulty: String) -> DbResult<Rows> {
    with(db, |c| {
        let sql = format!(
            "{EXERCISES_CTE}
            SELECT ex.*, t.topic AS topic_name,
              (SELECT MAX(a.attempt_date) FROM user_exercise_attempts a
               WHERE a.user_id = ?4 AND a.exercise_name = ex.exercise_name) AS last_attempt
            FROM ex JOIN status s ON s.id = ex.id
            JOIN content.topics t ON t.id = ex.topic_id
            WHERE s.attempted AND NOT s.correct
            ORDER BY last_attempt DESC"
        );
        db::query_json(c, &sql, params![language, difficulty, Option::<String>::None, user_id])
    })
}

pub fn reset_progress(db: &Db, user_id: i64) -> DbResult<()> {
    with(db, |c| {
        c.execute("DELETE FROM user_exercise_attempts WHERE user_id = ?1", [user_id])?;
        Ok(())
    })
}

// ---- chats ----

pub fn chat_list(db: &Db, user_id: i64) -> DbResult<Rows> {
    with(db, |c| db::query_json(c, "SELECT * FROM chat_details WHERE user_id = ?1 ORDER BY last_updated DESC", [user_id]))
}

pub fn chat_create(db: &Db, user_id: i64, language: String, difficulty: String, model: String, name: Option<String>) -> DbResult<i64> {
    with(db, |c| {
        c.execute(
            "INSERT INTO chat_details (user_id, language, difficulty, model, chat_name, created_at, last_updated)
             VALUES (?1, ?2, ?3, ?4, ?5, datetime('now'), datetime('now'))",
            params![user_id, language, difficulty, model, name],
        )?;
        Ok(c.last_insert_rowid())
    })
}

pub fn chat_messages(db: &Db, chat_id: i64) -> DbResult<Rows> {
    with(db, |c| db::query_json(c, "SELECT * FROM chat_histories WHERE chat_id = ?1 ORDER BY id", [chat_id]))
}

pub fn chat_add_message(db: &Db, chat_id: i64, role: String, content: String) -> DbResult<()> {
    with(db, |c| {
        c.execute(
            "INSERT INTO chat_histories (chat_id, role, content, timestamp) VALUES (?1, ?2, ?3, datetime('now'))",
            params![chat_id, role, content],
        )?;
        c.execute("UPDATE chat_details SET last_updated = datetime('now') WHERE id = ?1", [chat_id])?;
        Ok(())
    })
}

pub fn chat_rename(db: &Db, chat_id: i64, name: String) -> DbResult<()> {
    with(db, |c| {
        c.execute("UPDATE chat_details SET chat_name = ?1 WHERE id = ?2", params![name, chat_id])?;
        Ok(())
    })
}

pub fn chat_delete(db: &Db, user_id: i64, chat_id: i64) -> DbResult<()> {
    with(db, |c| {
        c.execute("DELETE FROM chat_details WHERE id = ?1 AND user_id = ?2", params![chat_id, user_id])?;
        Ok(())
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fresh() -> (Db, std::path::PathBuf) {
        let dir = std::env::temp_dir().join(format!("ahlingo-q-{}-{:?}", std::process::id(), std::thread::current().id()));
        let _ = std::fs::remove_dir_all(&dir);
        (Db(Mutex::new(db::open(&dir).unwrap())), dir)
    }

    fn int(m: &Map<String, Value>, k: &str) -> i64 {
        m[k].as_i64().unwrap_or_else(|| panic!("{k} not an int in {m:?}"))
    }

    #[test]
    fn learner_flow() {
        let (db, dir) = fresh();
        let user = login(&db, "  Test ".into()).unwrap();
        assert_eq!(user["name"], "Test");
        let uid = int(&user, "id");
        assert_eq!(int(&login(&db, "Test".into()).unwrap(), "id"), uid, "login is idempotent");

        settings_set(&db, uid, "language".into(), "Ukrainian".into()).unwrap();
        settings_set(&db, uid, "language".into(), "French".into()).unwrap();
        assert_eq!(settings_get(&db, uid).unwrap()["language"], "French");

        let topics = topics_with_progress(&db, uid, "French".into(), "Beginner".into(), Some("translation".into())).unwrap();
        assert!(!topics.is_empty());
        let topic = &topics[0];
        assert_eq!(int(topic, "correct"), 0);

        let ex = next_exercise(&db, uid, int(topic, "id"), "French".into(), "Beginner".into(), "translation".into(), vec![])
            .unwrap()
            .expect("an exercise");
        assert_eq!(ex["exercise_type"], "translation");
        let ex_id = int(&ex, "id");
        let detail = exercise_detail(&db, ex_id).unwrap();
        assert!(!detail["rows"].as_array().unwrap().is_empty());

        // Wrong, so it shows up in mistakes; then right, so it leaves them.
        record_attempt(&db, uid, ex_id, false).unwrap();
        let failed = failed_exercises(&db, uid, "French".into(), "Beginner".into()).unwrap();
        assert_eq!(failed.len(), 1);
        assert_eq!(int(&failed[0], "id"), ex_id);
        record_attempt(&db, uid, ex_id, true).unwrap();
        assert!(failed_exercises(&db, uid, "French".into(), "Beginner".into()).unwrap().is_empty());

        let summary = progress_summary(&db, uid, "French".into(), "Beginner".into()).unwrap();
        assert_eq!(summary["correct"], 1);
        assert_eq!(summary["attempted"], 1);
        assert!(summary["total"].as_i64().unwrap() > 1);

        // A mastered exercise is offered last; excluded ids are avoided when possible.
        let again = next_exercise(&db, uid, int(topic, "id"), "French".into(), "Beginner".into(), "translation".into(), vec![ex_id]).unwrap().unwrap();
        assert_ne!(int(&again, "id"), ex_id);

        let set = study_set(&db, uid, Some(int(topic, "id")), "French".into(), "Beginner".into(), 8).unwrap();
        assert!(!set.is_empty() && set.len() <= 8);

        reset_progress(&db, uid).unwrap();
        assert_eq!(progress_summary(&db, uid, "French".into(), "Beginner".into()).unwrap()["attempted"], 0);
        let _ = std::fs::remove_dir_all(dir);
    }

    #[test]
    fn conversation_has_summary_and_distractors() {
        let (db, dir) = fresh();
        let uid = int(&login(&db, "C".into()).unwrap(), "id");
        let topics = topics_with_progress(&db, uid, "Ukrainian".into(), "Beginner".into(), Some("conversation".into())).unwrap();
        let ex = next_exercise(&db, uid, int(&topics[0], "id"), "Ukrainian".into(), "Beginner".into(), "conversation".into(), vec![]).unwrap().unwrap();
        let d = exercise_detail(&db, int(&ex, "id")).unwrap();
        assert!(d["summary"].is_string());
        assert_eq!(d["distractors"].as_array().unwrap().len(), 2);
        let _ = std::fs::remove_dir_all(dir);
    }

    #[test]
    fn chats_round_trip_and_cascade() {
        let (db, dir) = fresh();
        let uid = int(&login(&db, "Chat".into()).unwrap(), "id");
        let chat = chat_create(&db, uid, "French".into(), "Beginner".into(), "m".into(), Some("Salut".into())).unwrap();
        chat_add_message(&db, chat, "user".into(), "Bonjour".into()).unwrap();
        chat_add_message(&db, chat, "assistant".into(), "Salut !".into()).unwrap();
        assert_eq!(chat_messages(&db, chat).unwrap().len(), 2);
        chat_delete(&db, uid, chat).unwrap();
        assert!(chat_list(&db, uid).unwrap().is_empty());
        assert!(chat_messages(&db, chat).unwrap().is_empty(), "messages cascade with the chat");
        let _ = std::fs::remove_dir_all(dir);
    }

    #[test]
    fn home_summary_counts_types_mistakes_and_days() {
        let (db, dir) = fresh();
        let user = int(&login(&db, "Home".into()).unwrap(), "id");
        let lang = "French".to_string();
        let level = "Beginner".to_string();
        let ex = study_set(&db, user, None, lang.clone(), level.clone(), 2).unwrap();
        let a = int(&ex[0], "id");
        record_attempt(&db, user, a, false).unwrap();
        let s = home_summary(&db, user, lang, level).unwrap();
        let types = s["perType"].as_array().unwrap();
        assert!(types.len() >= 3);
        let mistakes: i64 = types.iter().map(|t| t["mistakes"].as_i64().unwrap()).sum();
        assert_eq!(mistakes, 1);
        let days = s["activity"].as_array().unwrap();
        assert_eq!(days.len(), 1);
        assert_eq!(days[0]["day"], s["today"]);
        assert_eq!(days[0]["answered"], 1);
        let _ = std::fs::remove_dir_all(dir);
    }

    #[test]
    fn rejects_unknown_exercise_type() {
        let (db, dir) = fresh();
        assert!(next_exercise(&db, 1, 1, "French".into(), "Beginner".into(), "x; DROP TABLE users".into(), vec![]).is_err());
        let _ = std::fs::remove_dir_all(dir);
    }
}
