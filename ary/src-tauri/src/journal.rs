use crate::state::{Block, DayPlan};
use crate::store;
use chrono::{Datelike, Duration, Local, NaiveDate};
use serde::Serialize;
use serde_json::{json, Value};
use std::collections::BTreeMap;
use std::fs;
use std::io::Write;
use std::path::{Path, PathBuf};

const DAY: &str = "%Y-%m-%d";

pub fn parse_date(s: &str) -> Result<NaiveDate, String> {
    NaiveDate::parse_from_str(s.trim(), DAY).map_err(|_| format!("date invalide : {s}"))
}

pub fn dir(data: &Path) -> PathBuf {
    data.join("journal")
}

fn day_file(data: &Path, d: NaiveDate) -> PathBuf {
    dir(data).join(format!("{}.json", d.format(DAY)))
}

fn log_file(data: &Path, d: NaiveDate) -> PathBuf {
    dir(data).join(format!("{}.jsonl", d.format(DAY)))
}

pub fn load_day(data: &Path, date: &str) -> Result<DayPlan, String> {
    let d = parse_date(date)?;
    let key = d.format(DAY).to_string();
    let p = day_file(data, d);
    if !p.exists() {
        return Ok(DayPlan { date: key, ..Default::default() });
    }
    let txt = fs::read_to_string(&p).map_err(|e| format!("lecture de {} : {e}", p.display()))?;
    let mut plan: DayPlan =
        serde_json::from_str(&txt).map_err(|e| format!("journal illisible ({e}) : {}", p.display()))?;
    plan.date = key;
    Ok(plan)
}

/// Ecrit un plan. L'appelant tient le verrou de donnees.
pub fn write_day(data: &Path, plan: &DayPlan) -> Result<(), String> {
    let d = parse_date(&plan.date)?;
    store::write_atomic(&day_file(data, d), &serde_json::to_string_pretty(plan).unwrap_or_default())
}

/// Apres un changement de liste de projets : dans les plans a partir de `from`, retire les
/// blocs des projets qui ne sont plus actifs, et enleve les plans ou plus rien n'est fait pour
/// qu'ils soient replanifies. Rien n'est perdu : chaque plan est d'abord copie (.avant-maj).
pub fn set_aside_from(data: &Path, from: NaiveDate, active: &[String]) {
    let Ok(rd) = fs::read_dir(dir(data)) else { return };
    for e in rd.flatten() {
        let name = e.file_name().to_string_lossy().to_string();
        let Some(stem) = name.strip_suffix(".json") else { continue };
        let Ok(d) = NaiveDate::parse_from_str(stem, DAY) else { continue };
        if d < from {
            continue;
        }
        let Ok(mut plan) = load_day(data, stem) else { continue };
        let backup = (1..100)
            .map(|n| dir(data).join(if n == 1 { format!("{stem}.avant-maj.json") } else { format!("{stem}.avant-maj-{n}.json") }))
            .find(|p| !p.exists());
        let Some(backup) = backup else { continue };
        if fs::copy(e.path(), backup).is_err() {
            continue;
        }
        plan.blocks.retain(|b| b.project_id.as_ref().map(|id| active.contains(id)).unwrap_or(false));
        if plan.blocks.iter().any(|b| b.done) {
            plan.summary = String::new();
            let _ = write_day(data, &plan);
        } else {
            let _ = fs::remove_file(e.path());
        }
    }
}

/// Retire un bloc du plan (l'utilisateur n'en veut pas) ; le bloc complet reste au journal.
pub fn remove_block(data: &Path, date: &str, block_id: &str, by: &str) -> Result<DayPlan, String> {
    let _guard = store::lock(data)?;
    let mut plan = load_day(data, date)?;
    let pos = plan.blocks.iter().position(|b| b.id == block_id).ok_or_else(|| format!("bloc introuvable : {block_id}"))?;
    let b = plan.blocks.remove(pos);
    write_day(data, &plan)?;
    log_event(data, date, "bloc_retire", block_payload(&b, by))?;
    Ok(plan)
}

/// Une ligne par evenement dans journal/AAAA-MM-JJ.jsonl (ajout seulement, jamais reecrit).
pub fn log_event(data: &Path, date: &str, kind: &str, mut payload: Value) -> Result<(), String> {
    let d = parse_date(date)?;
    fs::create_dir_all(dir(data)).map_err(|e| e.to_string())?;
    if let Some(o) = payload.as_object_mut() {
        o.insert("ts".into(), json!(Local::now().format("%Y-%m-%dT%H:%M:%S").to_string()));
        o.insert("kind".into(), json!(kind));
    }
    let line = format!("{payload}\n");
    let mut f = fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(log_file(data, d))
        .map_err(|e| e.to_string())?;
    // Une seule ecriture par ligne : deux processus ne melangent pas leurs lignes.
    f.write_all(line.as_bytes()).map_err(|e| e.to_string())
}

fn block_payload(b: &Block, by: &str) -> Value {
    json!({
        "block_id": b.id,
        "title": b.title,
        "project_id": b.project_id,
        "project": b.project,
        "start": b.start,
        "duration_min": b.duration_min,
        "estimated_usd": b.estimated_usd,
        "basis": b.basis,
        "actual_usd": b.actual_usd,
        "notes": b.notes,
        "par": by,
    })
}

fn change_block(
    data: &Path,
    date: &str,
    block_id: &str,
    kind: &str,
    by: &str,
    change: impl FnOnce(&mut Block),
) -> Result<DayPlan, String> {
    let _guard = store::lock(data)?;
    let mut plan = load_day(data, date)?;
    let b = plan.blocks.iter_mut().find(|b| b.id == block_id).ok_or_else(|| format!("bloc introuvable : {block_id}"))?;
    change(b);
    let payload = block_payload(b, by);
    write_day(data, &plan)?;
    log_event(data, date, kind, payload)?;
    Ok(plan)
}

pub fn toggle_block(data: &Path, date: &str, block_id: &str, done: bool, by: &str) -> Result<DayPlan, String> {
    change_block(data, date, block_id, if done { "fait" } else { "decoche" }, by, |b| {
        b.done = done;
        b.completed_at = done.then(|| Local::now().format("%Y-%m-%dT%H:%M:%S").to_string());
    })
}

pub fn update_block_notes(
    data: &Path,
    date: &str,
    block_id: &str,
    notes: &str,
    actual_usd: Option<f64>,
) -> Result<DayPlan, String> {
    change_block(data, date, block_id, "note", "app", |b| {
        b.notes = notes.chars().take(4000).collect();
        b.actual_usd = actual_usd.filter(|v| v.is_finite());
    })
}

/// Ajoute une ligne datee et signee aux notes d'un bloc (commentaire venu du MCP).
pub fn comment_block(data: &Path, date: &str, block_id: &str, text: &str, by: &str) -> Result<DayPlan, String> {
    let text: String = text.trim().chars().take(2000).collect();
    if text.is_empty() {
        return Err("Le commentaire est vide.".into());
    }
    let line = format!("[{} · {by}] {text}", Local::now().format("%d/%m %H:%M"));
    change_block(data, date, block_id, "commentaire", by, |b| {
        if !b.notes.is_empty() {
            b.notes.push('\n');
        }
        b.notes.push_str(&line);
        b.notes = b.notes.chars().take(8000).collect();
    })
}

pub fn load_week(data: &Path, date: &str) -> Result<Vec<DayPlan>, String> {
    let d = parse_date(date)?;
    let monday = d - Duration::days(d.weekday().num_days_from_monday() as i64);
    (0..7).map(|i| load_day(data, &(monday + Duration::days(i)).format(DAY).to_string())).collect()
}

#[derive(Serialize, Clone, Debug, Default)]
pub struct ProjTotals {
    pub done_blocks: u32,
    pub done_minutes: u32,
    pub est_done_usd: f64,
    pub earned_usd: f64,
    pub earned_blocks: u32,
}

/// Cumul des blocs faits par projet, sur [from, to[ (bornes facultatives).
pub fn totals(data: &Path, from: Option<NaiveDate>, to_excl: Option<NaiveDate>) -> BTreeMap<String, ProjTotals> {
    let mut out: BTreeMap<String, ProjTotals> = BTreeMap::new();
    let Ok(rd) = fs::read_dir(dir(data)) else { return out };
    for e in rd.flatten() {
        let name = e.file_name().to_string_lossy().to_string();
        let Some(stem) = name.strip_suffix(".json") else { continue };
        let Ok(d) = NaiveDate::parse_from_str(stem, DAY) else { continue };
        if from.map(|f| d < f).unwrap_or(false) || to_excl.map(|t| d >= t).unwrap_or(false) {
            continue;
        }
        let Ok(plan) = load_day(data, stem) else { continue };
        for b in plan.blocks.iter().filter(|b| b.done) {
            let t = out.entry(b.project_id.clone().unwrap_or_default()).or_default();
            t.done_blocks += 1;
            t.done_minutes += b.duration_min;
            t.est_done_usd += b.estimated_usd;
            if let Some(a) = b.actual_usd {
                t.earned_usd += a;
                t.earned_blocks += 1;
            }
        }
    }
    out
}

fn esc(s: &str) -> String {
    s.replace('&', "&amp;").replace('<', "&lt;").replace('>', "&gt;").replace('"', "&quot;")
}

pub fn export_html(data: &Path, date: &str) -> Result<PathBuf, String> {
    let cur = crate::settings::load(data).currency;
    let plan = load_day(data, date)?;
    let tasks: Vec<_> = crate::tasks::load(data)?.into_iter().filter(|t| t.date == plan.date).collect();
    let out = dir(data).join(format!("rapport-{}.html", plan.date));
    let done: Vec<&Block> = plan.blocks.iter().filter(|b| b.done).collect();
    let minutes: u32 = done.iter().map(|b| b.duration_min).sum();
    // "+ 0.0" : la somme d'une liste vide vaut -0.0, qui s'afficherait "-0.00".
    let earned: f64 = done.iter().filter_map(|b| b.actual_usd).sum::<f64>() + 0.0;
    let with_actual = done.iter().filter(|b| b.actual_usd.is_some()).count();
    let est: f64 = plan.blocks.iter().map(|b| b.estimated_usd).sum::<f64>() + 0.0;
    let mut h = String::new();
    h.push_str("<!doctype html><html lang=\"fr\"><head><meta charset=\"utf-8\"><title>SHW Agent Ary - ");
    h.push_str(&esc(&plan.date));
    h.push_str("</title><style>body{background:#0b0d12;color:#e8eaef;font:15px/1.55 'Segoe UI',system-ui,sans-serif;max-width:880px;margin:36px auto;padding:0 20px}h1{font-size:22px}h1 span{color:#ff8a2a}h2{font-size:16px;margin-top:24px}.sum{background:#11141b;border:1px solid #242a35;border-radius:12px;padding:14px 16px;margin:16px 0}.b{border:1px solid #242a35;border-radius:12px;padding:12px 16px;margin:10px 0;background:#11141b}.b.done{border-left:3px solid #4ade80}.b h3{margin:0 0 4px;font-size:15px}.m{color:#99a0ad;font-size:13px;white-space:pre-wrap}.usd{color:#4ade80;font-weight:700}.hyp{color:#99a0ad}</style></head><body>");
    h.push_str(&format!("<h1><span>SHW</span> Agent Ary &middot; {}</h1>", esc(&plan.date)));
    h.push_str(&format!(
        "<div class=\"sum\"><div>{} bloc(s) fait(s) sur {} &middot; {} h {:02} travaillées &middot; {} tâche(s) faite(s) sur {}</div><div>Encaissé saisi : <span class=\"usd\">{:.2} {}</span> sur {} bloc(s) renseigné(s) &middot; <span class=\"hyp\">estimation du plan : {:.0} {} (hypothèses)</span></div>",
        done.len(), plan.blocks.len(), minutes / 60, minutes % 60,
        tasks.iter().filter(|t| t.done).count(), tasks.len(),
        earned, cur, with_actual, est, cur
    ));
    if !plan.summary.is_empty() {
        h.push_str(&format!("<div class=\"m\" style=\"margin-top:8px\">{}</div>", esc(&plan.summary)));
    }
    if !plan.generated_by.is_empty() {
        h.push_str(&format!("<div class=\"m\">Planifié par {} le {}</div>", esc(&plan.generated_by), esc(&plan.generated_at)));
    }
    h.push_str("</div>");
    for b in &plan.blocks {
        h.push_str(&format!(
            "<div class=\"b{}\"><h3>{} {} &middot; {}</h3><div class=\"m\">{} &middot; {} min &middot; {}</div>",
            if b.done { " done" } else { "" },
            if b.done { "&#10003;" } else { "&#9675;" },
            esc(&b.start),
            esc(&b.title),
            esc(&b.project),
            b.duration_min,
            match b.actual_usd {
                Some(a) => format!("<span class=\"usd\">encaissé {a:.2} {}</span>", esc(&cur)),
                None if b.estimated_usd > 0.0 => format!("<span class=\"hyp\">estimé {:.0} {} ({})</span>", b.estimated_usd, esc(&cur), esc(&b.basis)),
                None => format!("<span class=\"hyp\">0 {} direct</span>", esc(&cur)),
            }
        ));
        if !b.stake.is_empty() {
            h.push_str(&format!("<div class=\"m\">Enjeu : {}</div>", esc(&b.stake)));
        }
        if !b.notes.is_empty() {
            h.push_str(&format!("<div class=\"m\" style=\"margin-top:6px\">{}</div>", esc(&b.notes)));
        }
        h.push_str("</div>");
    }
    if !tasks.is_empty() {
        h.push_str("<h2>Tâches</h2>");
        for t in &tasks {
            h.push_str(&format!(
                "<div class=\"b{}\"><h3>{} {} &middot; {}</h3><div class=\"m\">{}</div>",
                if t.done { " done" } else { "" },
                if t.done { "&#10003;" } else { "&#9675;" },
                esc(t.time.as_deref().unwrap_or("sans heure")),
                esc(&t.title),
                esc(&t.note)
            ));
            for c in &t.comments {
                h.push_str(&format!("<div class=\"m\">{} : {}</div>", esc(&c.by), esc(&c.text)));
            }
            h.push_str("</div>");
        }
    }
    h.push_str("</body></html>");
    fs::create_dir_all(dir(data)).map_err(|e| e.to_string())?;
    fs::write(&out, h).map_err(|e| e.to_string())?;
    Ok(out)
}
