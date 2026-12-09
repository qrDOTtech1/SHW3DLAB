use crate::ary::{self, Mode, PromptInput, Window};
use crate::settings::{self, Settings};
use crate::state::{Block, DayPlan};
use crate::tasks::{self, Task};
use crate::{journal, sources, store, team};
use chrono::{Duration, Local, NaiveDate, NaiveDateTime, Timelike};
use serde::Serialize;
use serde_json::json;
use std::fs;
use std::io::Write;
use std::path::Path;
use std::time::Instant;

/// Marqueur lu par l'interface : la plage du jour est finie, il faut planifier le lendemain.
pub const DAY_OVER: &str = "JOURNEE_FINIE";
const MAX_DAYS: u32 = 14;

pub fn log(data: &Path, msg: &str) {
    let dir = data.join("logs");
    let _ = fs::create_dir_all(&dir);
    if let Ok(mut f) = fs::OpenOptions::new().create(true).append(true).open(dir.join("ary.log")) {
        let _ = f.write_all(format!("{} {msg}\n", Local::now().format("%Y-%m-%d %H:%M:%S")).as_bytes());
    }
}

/// Aujourd'hui tant qu'il reste au moins une heure de plage, sinon demain.
pub fn suggest_date(s: &Settings, now: NaiveDateTime) -> NaiveDate {
    let end = settings::hm(&s.day_end).unwrap_or(19 * 60);
    let now_min = now.hour() * 60 + now.minute();
    if now_min + 60 <= end {
        now.date()
    } else {
        now.date() + Duration::days(1)
    }
}

fn span(start: &str, duration: u32) -> Option<(u32, u32)> {
    settings::hm(start).map(|s| (s, (s + duration).min(24 * 60)))
}

fn merge(mut spans: Vec<(u32, u32)>) -> Vec<(u32, u32)> {
    spans.sort();
    let mut out: Vec<(u32, u32)> = Vec::new();
    for (a, b) in spans {
        match out.last_mut() {
            Some(last) if a <= last.1 => last.1 = last.1.max(b),
            _ => out.push((a, b)),
        }
    }
    out
}

/// Plage a remplir : ce qui reste du temps de travail une fois retires les blocs faits et
/// les taches personnelles du jour.
pub fn window(
    s: &Settings,
    d: NaiveDate,
    now: NaiveDateTime,
    done: &[Block],
    day_tasks: &[Task],
) -> Result<Window, String> {
    let ds = settings::hm(&s.day_start).ok_or("Réglages : heure de début invalide")?;
    let de = settings::hm(&s.day_end).ok_or("Réglages : heure de fin invalide")?;
    if d < now.date() {
        return Err("Cette date est passée : rien à planifier.".into());
    }
    let mut start = ds;
    if d == now.date() {
        let rounded = (now.hour() * 60 + now.minute()).div_ceil(5) * 5;
        start = start.max(rounded);
    }
    if de < start + 60 {
        return Err(DAY_OVER.into());
    }

    let mut busy: Vec<(u32, u32)> = done.iter().filter_map(|b| span(&b.start, b.duration_min)).collect();
    busy.extend(day_tasks.iter().filter_map(|t| t.time.as_deref().and_then(|h| span(h, t.duration_min))));
    let busy = merge(busy);

    let in_window: u32 = busy.iter().map(|(a, b)| b.min(&de).saturating_sub(*a.max(&start))).sum();
    let free = (de - start).saturating_sub(in_window);
    let untimed: u32 = day_tasks.iter().filter(|t| t.time.is_none() && !t.done).map(|t| t.duration_min).sum();
    let used: u32 = done.iter().map(|b| b.duration_min).sum::<u32>()
        + day_tasks.iter().map(|t| t.duration_min).sum::<u32>();
    let breaks = if free > 360 { 90 } else { 15 };
    let target = s
        .work_minutes
        .saturating_sub(used)
        .min(free.saturating_sub(breaks + untimed));
    let target = (target / 5) * 5;
    Ok(Window { start, end: de, target: if target < 30 { 0 } else { target }, busy })
}

fn overlaps(a: &Block, b: &Block) -> bool {
    match (span(&a.start, a.duration_min), span(&b.start, b.duration_min)) {
        (Some((s1, e1)), Some((s2, e2))) => s1 < e2 && s2 < e1,
        _ => false,
    }
}

/// Ecrit le nouveau plan sous verrou, en gardant tout ce qui a ete fait entre-temps.
fn commit(
    data: &Path,
    date: &str,
    new_blocks: Vec<Block>,
    summary: String,
    by: &str,
    errors: &[String],
) -> Result<DayPlan, String> {
    let _guard = store::lock(data)?;
    let current = journal::load_day(data, date)?;
    let done: Vec<Block> = current.blocks.into_iter().filter(|b| b.done).collect();
    let mut all = done.clone();
    all.extend(new_blocks.into_iter().filter(|n| !done.iter().any(|d| d.id == n.id || overlaps(n, d))));
    all.sort_by_key(|b| settings::hm(&b.start).unwrap_or(0));
    let plan = DayPlan {
        date: date.to_string(),
        blocks: all,
        summary,
        generated_by: by.to_string(),
        generated_at: Local::now().format("%Y-%m-%d %H:%M").to_string(),
        generation: current.generation + 1,
    };
    journal::write_day(data, &plan)?;
    journal::log_event(
        data,
        date,
        "plan",
        json!({
            "par": plan.generated_by,
            "blocs": plan.blocks.len(),
            "minutes": plan.blocks.iter().map(|b| b.duration_min).sum::<u32>(),
            "estime_usd": plan.blocks.iter().map(|b| b.estimated_usd).sum::<f64>() + 0.0,
            "essais_rates": errors,
        }),
    )?;
    Ok(plan)
}

pub fn generate(data: &Path, date: &str, progress: &dyn Fn(String)) -> Result<DayPlan, String> {
    let d = journal::parse_date(date)?;
    let date = d.format("%Y-%m-%d").to_string();
    let s = settings::load(data);
    let src = sources::load(data)?;
    if src.active().next().is_none() {
        return Err("Aucun projet actif : crée-en un dans l'onglet Projets (ou passe une idée à « actif »), Ary planifie sur les projets actifs.".into());
    }
    let me = team::me(data);
    let now = Local::now().naive_local();
    let existing = journal::load_day(data, &date)?;
    let done: Vec<_> = existing.blocks.iter().filter(|b| b.done).cloned().collect();
    let mut all_tasks = tasks::load(data)?;
    tasks::sort(&mut all_tasks);
    // Les taches d'un coequipier ne retirent rien de MA journee.
    let day_tasks: Vec<Task> = all_tasks.iter().filter(|t| t.date == date && tasks::is_mine(t, &me)).cloned().collect();
    let overdue: Vec<Task> = all_tasks.iter().filter(|t| !t.done && t.date < date && tasks::is_mine(t, &me)).cloned().collect();
    let win = window(&s, d, now, &done, &day_tasks)?;
    if win.target == 0 {
        log(data, &format!("plan {date} : journée déjà remplie par les tâches et les blocs faits"));
        return commit(
            data,
            &date,
            vec![],
            "La journée est déjà remplie par tes tâches et ce qui est fait : Ary n'ajoute pas de bloc.".into(),
            "Ary",
            &[],
        );
    }

    // L'IA ne voit que les projets actifs : l'historique des autres ne doit pas les ramener.
    let active = |id: &Option<String>| id.as_deref().map(|id| src.find(id).is_some()).unwrap_or(false);
    let previous: Vec<(String, Vec<String>)> = (1..=3)
        .rev()
        .filter_map(|back| {
            let day = (d - Duration::days(back)).format("%Y-%m-%d").to_string();
            let plan = journal::load_day(data, &day).ok()?;
            let titles: Vec<String> = plan.blocks.iter().filter(|b| active(&b.project_id)).map(|b| b.title.clone()).collect();
            (!titles.is_empty()).then_some((day, titles))
        })
        .collect();
    let totals = journal::totals(data, None, None);
    let mut history = journal::totals(data, Some(d - Duration::days(14)), Some(d));
    history.retain(|id, _| src.find(id).is_some());
    let done_active: Vec<Block> = done.iter().filter(|b| active(&b.project_id)).cloned().collect();
    let (system, user) = ary::build_prompts(&PromptInput {
        settings: &s,
        date: d,
        window: &win,
        sources: &src,
        totals: &totals,
        history: &history,
        done: &done_active,
        day_tasks: &day_tasks,
        overdue: &overdue,
        previous: &previous,
        me: &me,
    });
    let _ = fs::create_dir_all(data.join("logs"));
    let _ = fs::write(data.join("logs").join("dernier_prompt.txt"), format!("{system}\n\n-----\n\n{user}\n"));

    let steps = settings::chain_steps(&s);
    let generation = existing.generation + 1;
    let mut errors: Vec<String> = Vec::new();
    for (i, step) in steps.iter().enumerate() {
        let keys = settings::resolve_keys(&s, &step.provider);
        if keys.is_empty() {
            errors.push(format!("{} : aucune clé", step.label()));
            continue;
        }
        progress(format!("Ary planifie… essai {}/{} ({})", i + 1, steps.len(), step.label()));
        let t0 = Instant::now();
        let result = ary::call_with_keys(step, &keys, &system, &user, Mode::Plan)
            .and_then(|(raw, _)| {
                ary::parse_plan(&raw)
                    .and_then(|draft| ary::materialize(draft, &src, &win, &date, generation, s.max_blocks))
                    .inspect_err(|e| {
                        let _ = fs::write(data.join("logs").join("derniere_reponse_ratee.txt"), format!("{e}\n\n{raw}\n"));
                    })
            });
        let ms = t0.elapsed().as_millis();
        match result {
            Ok((summary, blocks)) => {
                log(data, &format!("plan {date} par {} en {ms} ms : {} blocs", step.label(), blocks.len()));
                return commit(data, &date, blocks, summary, &step.label(), &errors);
            }
            Err(e) => {
                log(data, &format!("plan {date} : {} a échoué en {ms} ms : {e}", step.label()));
                errors.push(format!("{} : {e}", step.label()));
            }
        }
    }
    Err(format!("Aucune IA de la chaîne n'a donné de journée utilisable.\n{}", errors.join("\n")))
}

#[derive(Serialize, Clone, Debug)]
pub struct DayResult {
    pub date: String,
    /// "planifié" | "gardé" | "ignoré" | "échec"
    pub status: String,
    pub detail: String,
}

/// Planifie `days` jours a partir de `start`. Les blocs faits sont toujours gardes ;
/// avec `only_empty`, les jours qui ont deja un plan ne sont pas touches.
pub fn generate_range(
    data: &Path,
    start: &str,
    days: u32,
    only_empty: bool,
    progress: &dyn Fn(String),
) -> Result<Vec<DayResult>, String> {
    let first = journal::parse_date(start)?.max(Local::now().date_naive());
    let days = days.clamp(1, MAX_DAYS);
    let mut out = Vec::new();
    let mut failures = 0;
    for i in 0..days {
        let date = (first + Duration::days(i as i64)).format("%Y-%m-%d").to_string();
        let push = |out: &mut Vec<DayResult>, status: &str, detail: String| {
            out.push(DayResult { date: date.clone(), status: status.into(), detail })
        };
        if only_empty && !journal::load_day(data, &date)?.blocks.is_empty() {
            push(&mut out, "gardé", "déjà planifié".into());
            continue;
        }
        let prefix = format!("Jour {}/{days} ({date})", i + 1);
        progress(format!("{prefix}…"));
        match generate(data, &date, &|m| progress(format!("{prefix} · {m}"))) {
            Ok(p) => {
                failures = 0;
                push(&mut out, "planifié", format!("{} bloc(s)", p.blocks.len()));
            }
            Err(e) if e == DAY_OVER => push(&mut out, "ignoré", "la plage de ce jour est terminée".into()),
            Err(e) => {
                failures += 1;
                push(&mut out, "échec", e);
                if failures >= 2 {
                    break; // les IA ne repondent plus : inutile d'insister
                }
            }
        }
    }
    Ok(out)
}
