#![cfg_attr(all(not(debug_assertions), target_os = "windows"), windows_subsystem = "windows")]

mod launch;

use ary_core::state::DayPlan;
use ary_core::tasks::{self, Task, TaskInput};
use ary_core::{ary, engine, journal, link3d, paths, scoreboard, settings, sources, team};
use chrono::{Duration, Local};
use serde_json::json;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::time::UNIX_EPOCH;
use tauri::{Emitter, Manager};

pub struct AppState {
    pub data_dir: PathBuf,
}

const DAY: &str = "%Y-%m-%d";

/// Nom signe sur ce que fait cette app (le prenom choisi dans Equipe, sinon "app").
fn me(state: &tauri::State<AppState>) -> String {
    team::me(&state.data_dir)
}

// ------------------------------------------------------------------ commandes de l'interface

#[tauri::command]
fn app_info(state: tauri::State<AppState>) -> serde_json::Value {
    let d = &state.data_dir;
    let s = settings::load(d);
    let now = Local::now().naive_local();
    let mcp = std::env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(|p| p.join("ary-mcp.exe")))
        .map(|p| p.to_string_lossy().to_string())
        .unwrap_or_default();
    // Version installee a cote de l'exe (ecrite par l'installeur) : plus recente que celle qui tourne = relancer.
    let installed = std::env::current_exe()
        .ok()
        .and_then(|p| p.parent().map(|p| p.join("ary.json")))
        .and_then(|p| std::fs::read_to_string(p).ok())
        .and_then(|t| serde_json::from_str::<serde_json::Value>(&t).ok())
        .and_then(|v| v["version"].as_str().map(str::to_string))
        .unwrap_or_default();
    json!({
        "version": env!("CARGO_PKG_VERSION"),
        "installed_version": installed,
        "data_dir": d.to_string_lossy(),
        "sources_path": sources::path(d).to_string_lossy(),
        "journal_dir": journal::dir(d).to_string_lossy(),
        "tasks_path": tasks::path(d).to_string_lossy(),
        "mcp_path": mcp,
        "today": now.date().format(DAY).to_string(),
        "plan_date": engine::suggest_date(&s, now).format(DAY).to_string(),
    })
}

/// Change des qu'un fichier de donnees est modifie, par l'app ou par une session Claude.
#[tauri::command]
fn revision(state: tauri::State<AppState>) -> String {
    let d = &state.data_dir;
    let stamp = |p: &Path| {
        std::fs::metadata(p)
            .and_then(|m| m.modified())
            .ok()
            .and_then(|t| t.duration_since(UNIX_EPOCH).ok())
            .map(|t| t.as_nanos())
            .unwrap_or(0)
    };
    let mut latest = stamp(&tasks::path(d)).max(stamp(&sources::path(d))).max(stamp(&team::config_path(d)));
    let mut count = 0u32;
    if let Ok(rd) = std::fs::read_dir(journal::dir(d)) {
        for e in rd.flatten() {
            if e.path().extension().map(|x| x == "json").unwrap_or(false) {
                count += 1;
                latest = latest.max(stamp(&e.path()));
            }
        }
    }
    format!("{latest}-{count}")
}

#[tauri::command]
fn get_settings(state: tauri::State<AppState>) -> settings::SettingsView {
    settings::view(&settings::load(&state.data_dir))
}

#[tauri::command]
fn save_settings(state: tauri::State<AppState>, input: settings::SettingsInput) -> Result<settings::SettingsView, String> {
    settings::apply_input(&state.data_dir, input).map(|s| settings::view(&s))
}

#[tauri::command]
fn get_day(state: tauri::State<AppState>, date: String) -> Result<DayPlan, String> {
    journal::load_day(&state.data_dir, &date)
}

#[tauri::command]
fn get_week(state: tauri::State<AppState>, date: String) -> Result<Vec<DayPlan>, String> {
    journal::load_week(&state.data_dir, &date)
}

#[tauri::command]
fn toggle_block(state: tauri::State<AppState>, date: String, block_id: String, done: bool) -> Result<DayPlan, String> {
    journal::toggle_block(&state.data_dir, &date, &block_id, done, &me(&state))
}

#[tauri::command]
fn update_block_notes(
    state: tauri::State<AppState>,
    date: String,
    block_id: String,
    notes: String,
    actual_usd: Option<f64>,
) -> Result<DayPlan, String> {
    journal::update_block_notes(&state.data_dir, &date, &block_id, &notes, actual_usd)
}

#[tauri::command]
fn remove_block(state: tauri::State<AppState>, date: String, block_id: String) -> Result<DayPlan, String> {
    journal::remove_block(&state.data_dir, &date, &block_id, &me(&state))
}

#[tauri::command]
fn get_tasks(state: tauri::State<AppState>) -> Result<Vec<Task>, String> {
    let mut all = tasks::load(&state.data_dir)?;
    tasks::sort(&mut all);
    Ok(all)
}

#[tauri::command]
fn add_task(state: tauri::State<AppState>, input: TaskInput) -> Result<Task, String> {
    tasks::add(&state.data_dir, &input, &me(&state))
}

#[tauri::command]
fn update_task(state: tauri::State<AppState>, id: String, input: TaskInput) -> Result<Task, String> {
    tasks::update(&state.data_dir, &id, &input, &me(&state))
}

#[tauri::command]
fn set_task_done(state: tauri::State<AppState>, id: String, done: bool) -> Result<Task, String> {
    tasks::set_done(&state.data_dir, &id, done, &me(&state))
}

#[tauri::command]
fn comment_task(state: tauri::State<AppState>, id: String, text: String) -> Result<Task, String> {
    tasks::comment(&state.data_dir, &id, &text, &me(&state))
}

#[tauri::command]
fn delete_task(state: tauri::State<AppState>, id: String) -> Result<(), String> {
    tasks::delete(&state.data_dir, &id, &me(&state))
}

#[tauri::command]
async fn generate_day(app: tauri::AppHandle, state: tauri::State<'_, AppState>, date: String) -> Result<DayPlan, String> {
    let data = state.data_dir.clone();
    tauri::async_runtime::spawn_blocking(move || {
        engine::generate(&data, &date, &|m: String| {
            let _ = app.emit("ary-progress", m);
        })
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn generate_range(
    app: tauri::AppHandle,
    state: tauri::State<'_, AppState>,
    date: String,
    days: u32,
    only_empty: bool,
) -> Result<Vec<engine::DayResult>, String> {
    let data = state.data_dir.clone();
    tauri::async_runtime::spawn_blocking(move || {
        engine::generate_range(&data, &date, days, only_empty, &|m: String| {
            let _ = app.emit("ary-progress", m);
        })
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
async fn test_chain(state: tauri::State<'_, AppState>) -> Result<Vec<ary::StepTest>, String> {
    let data = state.data_dir.clone();
    tauri::async_runtime::spawn_blocking(move || ary::test_chain(&settings::load(&data)))
        .await
        .map_err(|e| e.to_string())
}

#[tauri::command]
fn get_projects(state: tauri::State<AppState>) -> Result<scoreboard::Board, String> {
    scoreboard::build(&state.data_dir)
}

#[tauri::command]
fn set_focus(state: tauri::State<AppState>, project_id: String) -> Result<scoreboard::Board, String> {
    sources::set_focus(&state.data_dir, &project_id)?;
    engine::log(&state.data_dir, &format!("focus -> {project_id}"));
    scoreboard::build(&state.data_dir)
}

#[tauri::command]
fn launch_project(state: tauri::State<AppState>, project_id: String) -> Result<(), String> {
    engine::log(&state.data_dir, &format!("lancement projet {project_id}"));
    launch::launch_project(&state.data_dir, &project_id)
}

#[tauri::command]
fn open_project_dir(state: tauri::State<AppState>, project_id: String) -> Result<(), String> {
    launch::open_project_dir(&state.data_dir, &project_id)
}

#[tauri::command]
fn open_project_link(state: tauri::State<AppState>, project_id: String, index: usize) -> Result<(), String> {
    launch::open_project_link(&state.data_dir, &project_id, index)
}

/// Relance Ary sur l'executable installe (apres une mise a jour). Le nouveau processus attend que celui-ci soit
/// ferme : il n'y a qu'une fenetre par PC.
#[tauri::command]
fn restart_app(app: tauri::AppHandle) -> Result<(), String> {
    let exe = std::env::current_exe().map_err(|e| e.to_string())?;
    let target = exe.parent().ok_or("dossier introuvable")?.join("shw-agent-ary.exe");
    if !target.is_file() {
        return Err("shw-agent-ary.exe introuvable à côté de l'application".into());
    }
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        let line = format!("\"ping -n 3 127.0.0.1 >nul & start \"\" \"{}\"\"", target.display());
        std::process::Command::new("cmd")
            .raw_arg("/S")
            .raw_arg("/C")
            .raw_arg(line)
            .creation_flags(0x0800_0000)
            .spawn()
            .map_err(|e| format!("relance impossible : {e}"))?;
    }
    app.exit(0);
    Ok(())
}

#[tauri::command]
fn add_project(state: tauri::State<AppState>, input: sources::ProjectInput) -> Result<scoreboard::Board, String> {
    sources::add_project(&state.data_dir, &input, &me(&state))?;
    scoreboard::build(&state.data_dir)
}

#[tauri::command]
fn update_project(state: tauri::State<AppState>, id: String, input: sources::ProjectInput) -> Result<scoreboard::Board, String> {
    sources::update_project(&state.data_dir, &id, &input, &me(&state))?;
    scoreboard::build(&state.data_dir)
}

#[tauri::command]
fn delete_project(state: tauri::State<AppState>, id: String) -> Result<scoreboard::Board, String> {
    sources::delete_project(&state.data_dir, &id, &me(&state))?;
    scoreboard::build(&state.data_dir)
}

// ---- equipe : l'identite et les fichiers sont ici, le transport est dans l'interface (ui/equipe.js)

#[tauri::command]
fn team_get(state: tauri::State<AppState>) -> team::TeamConfig {
    // Une equipe deja en cours dans SHW 3DLAB sur ce PC est reprise telle quelle (prenom, couleur, code).
    team::adopt_3dlab(&state.data_dir)
}

#[tauri::command]
fn team_set(state: tauri::State<AppState>, nom: Option<String>, couleur: Option<String>, cle: Option<String>) -> Result<team::TeamConfig, String> {
    team::set_config(&state.data_dir, nom.as_deref(), couleur.as_deref(), cle.as_deref())
}

#[tauri::command]
fn team_digest(state: tauri::State<AppState>) -> Result<team::Digest, String> {
    team::digest(&state.data_dir)
}

#[tauri::command]
fn team_export(state: tauri::State<AppState>, keys: Vec<String>) -> Result<Vec<serde_json::Value>, String> {
    team::export(&state.data_dir, &keys)
}

#[tauri::command]
fn team_merge(state: tauri::State<AppState>, items: Vec<serde_json::Value>, from: String) -> Result<team::MergeReport, String> {
    team::merge(&state.data_dir, &items, &from, &me(&state))
}

// ---- lien avec SHW 3DLAB (lecture seule)

#[tauri::command]
async fn link3d_status(state: tauri::State<'_, AppState>) -> Result<link3d::Status, String> {
    let data = state.data_dir.clone();
    tauri::async_runtime::spawn_blocking(move || link3d::status(&data)).await.map_err(|e| e.to_string())
}

#[tauri::command]
async fn link3d_impressions(state: tauri::State<'_, AppState>) -> Result<Vec<link3d::Impression>, String> {
    let data = state.data_dir.clone();
    tauri::async_runtime::spawn_blocking(move || link3d::impressions(&data)).await.map_err(|e| e.to_string())?
}

/// Ouvre SHW 3DLAB : l'ouvre dans le navigateur s'il tourne, sinon le demarre.
#[tauri::command]
async fn link3d_open(state: tauri::State<'_, AppState>) -> Result<String, String> {
    let data = state.data_dir.clone();
    tauri::async_runtime::spawn_blocking(move || {
        let st = link3d::status(&data);
        if st.running || (!st.url.is_empty() && st.detail.contains("pas encore")) {
            launch::open_local_url(&st.url)?;
            return Ok("ouvert".to_string());
        }
        link3d::start(&data)?;
        Ok("démarrage de SHW 3DLAB en cours".to_string())
    })
    .await
    .map_err(|e| e.to_string())?
}

#[tauri::command]
fn open_data(state: tauri::State<AppState>, what: String) -> Result<(), String> {
    let d = &state.data_dir;
    let p = match what.as_str() {
        "sources" => {
            sources::load(d).ok();
            sources::path(d)
        }
        "journal" => journal::dir(d),
        "dossier" => d.clone(),
        "prompt" => d.join("logs").join("dernier_prompt.txt"),
        _ => return Err("cible inconnue".into()),
    };
    launch::open_known(&p)
}

#[tauri::command]
fn export_report(state: tauri::State<AppState>, date: String) -> Result<String, String> {
    let p = journal::export_html(&state.data_dir, &date)?;
    launch::open_known(&p)?;
    Ok(p.to_string_lossy().to_string())
}

// ------------------------------------------------------------------ mode ligne de commande

fn say(data: &Path, line: &str) {
    let _ = writeln!(std::io::stdout(), "{line}");
    engine::log(data, &format!("[cli] {line}"));
}

/// `--generer [auto|aujourdhui|demain|AAAA-MM-JJ]`, `--planifier N`, `--tester-ia`, `--equipe NOM [CLE]` :
/// sans fenetre. La sortie se lit en la redirigeant (`> fichier.txt`) ou dans logs\ary.log.
fn cli(args: &[String]) -> Option<i32> {
    let has = |f: &str| args.iter().any(|a| a == f);
    if !(has("--generer") || has("--planifier") || has("--tester-ia") || has("--equipe")) {
        return None;
    }
    let data = paths::data_dir();
    if let Err(e) = paths::prepare(&data) {
        let _ = writeln!(std::io::stdout(), "ECHEC {e}");
        return Some(1);
    }
    let s = settings::load(&data);
    let now = Local::now().naive_local();
    let value_of = |flag: &str| args.iter().position(|a| a == flag).and_then(|i| args.get(i + 1)).filter(|v| !v.starts_with("--"));

    if has("--tester-ia") {
        let res = ary::test_chain(&s);
        for r in &res {
            say(&data, &format!("{} {} ({} ms) {}", if r.ok { "OK   " } else { "ECHEC" }, r.step, r.ms, r.detail));
        }
        return Some(if res.iter().any(|r| r.ok) { 0 } else { 1 });
    }
    if has("--equipe") {
        // Pour mettre un poste dans l'equipe sans ouvrir la fenetre (par exemple depuis une session Claude).
        // Sans argument : reprend l'equipe de SHW 3DLAB si elle existe.
        let i = args.iter().position(|a| a == "--equipe").unwrap_or(0);
        let nom = args.get(i + 1).filter(|v| !v.starts_with("--")).map(String::as_str);
        let cle = args.get(i + 2).filter(|v| !v.starts_with("--")).map(String::as_str);
        if nom.is_none() {
            let c = team::adopt_3dlab(&data);
            say(&data, &format!("{} équipe : {} ({})", if c.cle.is_empty() { "AUCUNE" } else { "OK" }, c.nom, c.source));
            return Some(i32::from(c.cle.is_empty()));
        }
        return Some(match team::set_config(&data, nom, None, cle) {
            Ok(c) => {
                say(&data, &format!("OK équipe : {} ({})", c.nom, if c.cle.is_empty() { "pas de clé" } else { "clé enregistrée" }));
                0
            }
            Err(e) => {
                say(&data, &format!("ECHEC {e}"));
                1
            }
        });
    }
    if has("--planifier") {
        let days = value_of("--planifier").and_then(|v| v.parse().ok()).unwrap_or(7);
        let start = engine::suggest_date(&s, now).format(DAY).to_string();
        return Some(match engine::generate_range(&data, &start, days, has("--vides"), &|m: String| say(&data, &m)) {
            Ok(res) => {
                for r in &res {
                    say(&data, &format!("{} {} : {}", r.date, r.status, r.detail));
                }
                i32::from(res.iter().any(|r| r.status == "échec"))
            }
            Err(e) => {
                say(&data, &format!("ECHEC {e}"));
                1
            }
        });
    }
    let date = match value_of("--generer").map(|s| s.as_str()) {
        None | Some("auto") => engine::suggest_date(&s, now),
        Some("aujourdhui") => now.date(),
        Some("demain") => now.date() + Duration::days(1),
        Some(d) => match journal::parse_date(d) {
            Ok(d) => d,
            Err(e) => {
                say(&data, &format!("ECHEC {e}"));
                return Some(2);
            }
        },
    };
    let date = date.format(DAY).to_string();
    match engine::generate(&data, &date, &|m: String| say(&data, &m)) {
        Ok(plan) => {
            let minutes: u32 = plan.blocks.iter().map(|b| b.duration_min).sum();
            say(&data, &format!("OK journée {} par {} : {} blocs, {} h {:02}", plan.date, plan.generated_by, plan.blocks.len(), minutes / 60, minutes % 60));
            say(&data, &format!("   {}", plan.summary));
            for b in &plan.blocks {
                say(&data, &format!("   {} {:>3} min | {:<28} | {}", b.start, b.duration_min, b.project, b.title));
            }
            Some(0)
        }
        Err(e) => {
            say(&data, &format!("ECHEC {e}"));
            Some(1)
        }
    }
}

fn main() {
    let args: Vec<String> = std::env::args().skip(1).collect();
    if let Some(code) = cli(&args) {
        std::process::exit(code);
    }

    let data = paths::data_dir();
    if let Err(e) = paths::prepare(&data) {
        engine::log(&data, &format!("préparation des données : {e}"));
    }

    let mut builder = tauri::Builder::default();
    // Une seule fenetre par PC, sauf instance d'essai avec son propre dossier de donnees (SHW_ARY_DATA_DIR).
    if std::env::var("SHW_ARY_DATA_DIR").map(|v| v.trim().is_empty()).unwrap_or(true) {
        builder = builder.plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
            if let Some(w) = app.get_webview_window("main") {
                let _ = w.unminimize();
                let _ = w.show();
                let _ = w.set_focus();
            }
        }));
    }
    builder
        .manage(AppState { data_dir: data })
        .invoke_handler(tauri::generate_handler![
            app_info,
            revision,
            get_settings,
            save_settings,
            get_day,
            get_week,
            toggle_block,
            update_block_notes,
            remove_block,
            get_tasks,
            add_task,
            update_task,
            set_task_done,
            comment_task,
            delete_task,
            generate_day,
            generate_range,
            test_chain,
            get_projects,
            restart_app,
            add_project,
            update_project,
            delete_project,
            set_focus,
            team_get,
            team_set,
            team_digest,
            team_export,
            team_merge,
            link3d_status,
            link3d_impressions,
            link3d_open,
            launch_project,
            open_project_dir,
            open_project_link,
            open_data,
            export_report,
        ])
        .run(tauri::generate_context!())
        .expect("erreur au lancement de SHW Agent Ary");
}
