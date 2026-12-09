//! Taches de l'equipe : ajoutees dans l'app, par une session Claude (MCP) ou recues d'un coequipier.
//! Chaque tache porte une revision (`rev`) et son dernier auteur (`by`) : c'est ce qui permet a deux postes de
//! se mettre d'accord sans serveur (team.rs). Une suppression laisse une pierre tombale.
use crate::{journal, settings, sources, store};
use chrono::{Local, NaiveDate, Timelike};
use serde::{Deserialize, Serialize};
use serde_json::json;
use std::fs;
use std::path::{Path, PathBuf};

#[derive(Serialize, Deserialize, Clone, Debug, Default)]
#[serde(default)]
pub struct Comment {
    pub id: String,
    pub ts: String,
    pub by: String,
    pub text: String,
}

impl Comment {
    /// Cle de fusion : les commentaires des anciennes versions n'ont pas d'identifiant.
    pub fn key(&self) -> String {
        if self.id.is_empty() { format!("{}|{}|{}", self.ts, self.by, self.text) } else { self.id.clone() }
    }
}

/// Lien vers SHW 3DLAB : une impression deja tranchee (temps, grammes) ou un projet.
#[derive(Serialize, Deserialize, Clone, Debug, Default)]
#[serde(default)]
pub struct Link3d {
    /// "impression" | "projet"
    pub kind: String,
    pub reference: String,
    pub name: String,
    pub minutes: Option<u32>,
    pub grams: Option<f64>,
}

#[derive(Serialize, Deserialize, Clone, Debug, Default)]
#[serde(default)]
pub struct Task {
    pub id: String,
    pub title: String,
    /// AAAA-MM-JJ
    pub date: String,
    /// HH:MM, ou rien pour une tache sans heure
    pub time: Option<String>,
    /// Temps de la personne.
    pub duration_min: u32,
    pub project_id: Option<String>,
    pub project: String,
    pub note: String,
    /// Pour qui (vide = pour tout le monde).
    pub assignee: String,
    /// Temps de machine seule (impression) : n'occupe pas la personne.
    pub machine_min: Option<u32>,
    pub link3d: Option<Link3d>,
    pub done: bool,
    pub done_at: Option<String>,
    pub created_at: String,
    pub created_by: String,
    pub updated_at: String,
    pub comments: Vec<Comment>,
    // --- partage entre postes
    pub rev: u64,
    pub by: String,
    pub deleted: bool,
}

#[derive(Serialize, Deserialize, Default)]
#[serde(default)]
struct TaskFile {
    tasks: Vec<Task>,
}

/// Champs saisis (creation ou modification).
#[derive(Deserialize, Clone, Debug, Default)]
#[serde(default)]
pub struct TaskInput {
    pub title: String,
    pub date: String,
    pub time: Option<String>,
    pub duration_min: Option<u32>,
    pub project: Option<String>,
    pub note: String,
    pub assignee: Option<String>,
    pub machine_min: Option<u32>,
    pub link3d: Option<Link3d>,
}

pub fn path(dir: &Path) -> PathBuf {
    dir.join("taches.json")
}

fn now() -> String {
    Local::now().format("%Y-%m-%dT%H:%M:%S").to_string()
}

/// Toutes les taches, pierres tombales comprises (pour la synchronisation).
pub fn load_all(dir: &Path) -> Result<Vec<Task>, String> {
    let p = path(dir);
    if !p.exists() {
        return Ok(vec![]);
    }
    let txt = fs::read_to_string(&p).map_err(|e| format!("lecture de {} : {e}", p.display()))?;
    // Un fichier illisible n'est jamais ecrase : on s'arrete et on le dit.
    serde_json::from_str::<TaskFile>(txt.trim_start_matches('\u{feff}'))
        .map(|f| f.tasks)
        .map_err(|e| format!("taches.json illisible ({e}) : {}", p.display()))
}

/// Les taches qui existent (sans les supprimees).
pub fn load(dir: &Path) -> Result<Vec<Task>, String> {
    load_all(dir).map(|v| v.into_iter().filter(|t| !t.deleted).collect())
}

/// L'appelant tient le verrou de donnees.
pub fn save_all(dir: &Path, tasks: Vec<Task>) -> Result<(), String> {
    store::write_atomic(&path(dir), &serde_json::to_string_pretty(&TaskFile { tasks }).unwrap_or_default())
}

/// "aujourdhui", "demain" ou AAAA-MM-JJ.
pub fn parse_day(s: &str) -> Result<NaiveDate, String> {
    let today = Local::now().date_naive();
    match s.trim().to_lowercase().replace(['\'', '’'], "").as_str() {
        "" | "aujourdhui" => Ok(today),
        "demain" => Ok(today + chrono::Duration::days(1)),
        other => journal::parse_date(other),
    }
}

/// Cette tache est-elle pour `me` ? Sans nom d'equipe, tout est pour moi ; sans destinataire, c'est pour tous.
pub fn is_mine(t: &Task, me: &str) -> bool {
    let a = t.assignee.trim();
    a.is_empty() || me.trim().is_empty() || a.eq_ignore_ascii_case(me.trim())
}

pub fn clip(s: &str, n: usize) -> String {
    s.trim().chars().take(n).collect()
}

pub fn clean_link3d(l: &Link3d) -> Option<Link3d> {
    let kind = match l.kind.as_str() {
        "impression" | "projet" => l.kind.clone(),
        _ => return None,
    };
    if l.reference.trim().is_empty() {
        return None;
    }
    Some(Link3d {
        kind,
        reference: clip(&l.reference, 120),
        name: clip(&l.name, 160),
        minutes: l.minutes.map(|m| m.min(60 * 24 * 7)),
        grams: l.grams.filter(|g| g.is_finite() && *g >= 0.0 && *g < 100_000.0),
    })
}

struct Clean {
    title: String,
    date: String,
    time: Option<String>,
    duration_min: u32,
    project_id: Option<String>,
    project: String,
    note: String,
    assignee: String,
    machine_min: Option<u32>,
    link3d: Option<Link3d>,
}

fn clean(dir: &Path, i: &TaskInput) -> Result<Clean, String> {
    let title = clip(&i.title, 200);
    if title.is_empty() {
        return Err("Il faut un titre.".into());
    }
    let date = parse_day(&i.date)?.format("%Y-%m-%d").to_string();
    let time = match i.time.as_deref().map(str::trim).filter(|t| !t.is_empty()) {
        None => None,
        Some(t) => Some(settings::fmt_hm(settings::hm(t).ok_or_else(|| format!("heure invalide : {t} (format HH:MM)"))?)),
    };
    let (project_id, project) = match i.project.as_deref().map(str::trim).filter(|p| !p.is_empty()) {
        None => (None, String::new()),
        Some(wanted) => {
            let src = sources::load(dir)?;
            let found = src
                .visible()
                .find(|p| p.id.eq_ignore_ascii_case(wanted) || p.name.eq_ignore_ascii_case(wanted));
            match found {
                Some(p) => (Some(p.id.clone()), p.name.clone()),
                None => {
                    let ids: Vec<&str> = src.visible().map(|p| p.id.as_str()).collect();
                    return Err(format!(
                        "projet inconnu : {wanted}. Projets disponibles : {}",
                        if ids.is_empty() { "aucun (crée-en un dans l'onglet Projets)".to_string() } else { ids.join(", ") }
                    ));
                }
            }
        }
    };
    Ok(Clean {
        title,
        date,
        time,
        duration_min: i.duration_min.unwrap_or(30).clamp(5, 720),
        project_id,
        project,
        note: clip(&i.note, 4000),
        assignee: i.assignee.as_deref().map(|a| clip(a, 60)).unwrap_or_default(),
        machine_min: i.machine_min.filter(|m| *m > 0).map(|m| m.min(60 * 24 * 7)),
        link3d: i.link3d.as_ref().and_then(clean_link3d),
    })
}

fn event(dir: &Path, kind: &str, t: &Task, by: &str) {
    let _ = journal::log_event(
        dir,
        &t.date,
        kind,
        json!({
            "task_id": t.id, "title": t.title, "time": t.time, "duration_min": t.duration_min,
            "project_id": t.project_id, "note": t.note, "done": t.done, "pour": t.assignee, "par": by,
        }),
    );
}

fn bump(t: &mut Task, by: &str) {
    t.rev += 1;
    t.by = clip(by, 60);
    t.updated_at = now();
}

pub fn add(dir: &Path, input: &TaskInput, by: &str) -> Result<Task, String> {
    let c = clean(dir, input)?;
    let _guard = store::lock(dir)?;
    let mut tasks = load_all(dir)?;
    let stamp = Local::now();
    let mut n = stamp.nanosecond() / 1000 % 1000;
    let id = loop {
        let id = format!("t{}-{n:03}", stamp.format("%y%m%d%H%M%S"));
        if !tasks.iter().any(|t| t.id == id) {
            break id;
        }
        n += 1;
    };
    let mut t = Task {
        id,
        title: c.title,
        date: c.date,
        time: c.time,
        duration_min: c.duration_min,
        project_id: c.project_id,
        project: c.project,
        note: c.note,
        assignee: c.assignee,
        machine_min: c.machine_min,
        link3d: c.link3d,
        created_at: now(),
        created_by: clip(by, 60),
        ..Default::default()
    };
    bump(&mut t, by);
    tasks.push(t.clone());
    save_all(dir, tasks)?;
    event(dir, "tache_ajoutee", &t, by);
    Ok(t)
}

fn modify(dir: &Path, id: &str, kind: &str, by: &str, change: impl FnOnce(&mut Task)) -> Result<Task, String> {
    let _guard = store::lock(dir)?;
    let mut tasks = load_all(dir)?;
    let t = tasks
        .iter_mut()
        .find(|t| t.id == id && !t.deleted)
        .ok_or_else(|| format!("tâche introuvable : {id}"))?;
    change(t);
    bump(t, by);
    let out = t.clone();
    save_all(dir, tasks)?;
    event(dir, kind, &out, by);
    Ok(out)
}

pub fn update(dir: &Path, id: &str, input: &TaskInput, by: &str) -> Result<Task, String> {
    let c = clean(dir, input)?;
    modify(dir, id, "tache_modifiee", by, |t| {
        t.title = c.title;
        t.date = c.date;
        t.time = c.time;
        t.duration_min = c.duration_min;
        t.project_id = c.project_id;
        t.project = c.project;
        t.note = c.note;
        t.assignee = c.assignee;
        t.machine_min = c.machine_min;
        t.link3d = c.link3d;
    })
}

pub fn set_done(dir: &Path, id: &str, done: bool, by: &str) -> Result<Task, String> {
    let kind = if done { "tache_faite" } else { "tache_decochee" };
    modify(dir, id, kind, by, |t| {
        t.done = done;
        t.done_at = done.then(now);
    })
}

pub fn comment(dir: &Path, id: &str, text: &str, by: &str) -> Result<Task, String> {
    let text = clip(text, 2000);
    if text.is_empty() {
        return Err("Le commentaire est vide.".into());
    }
    let stamp = Local::now();
    let c = Comment {
        id: format!("c{}-{:06}", stamp.format("%y%m%d%H%M%S"), stamp.nanosecond() / 1000 % 1_000_000),
        ts: now(),
        by: clip(by, 60),
        text,
    };
    modify(dir, id, "tache_commentee", by, |t| t.comments.push(c))
}

pub fn delete(dir: &Path, id: &str, by: &str) -> Result<(), String> {
    let _guard = store::lock(dir)?;
    let mut tasks = load_all(dir)?;
    let t = tasks.iter_mut().find(|t| t.id == id && !t.deleted).ok_or_else(|| format!("tâche introuvable : {id}"))?;
    let full = t.clone();
    // Pierre tombale : on garde l'identifiant et la revision (pour que la suppression se partage), plus le contenu.
    t.deleted = true;
    t.title.clear();
    t.note.clear();
    t.comments.clear();
    t.link3d = None;
    bump(t, by);
    save_all(dir, tasks)?;
    // La tache complete reste dans le journal : une suppression se rattrape.
    let _ = journal::log_event(dir, &full.date, "tache_supprimee", json!({ "tache": full, "par": by }));
    Ok(())
}

/// Tri d'affichage : jour, puis heure (les taches sans heure a la fin du jour).
pub fn sort(tasks: &mut [Task]) {
    tasks.sort_by(|a, b| {
        (a.date.as_str(), a.time.as_deref().unwrap_or("99:99"), a.created_at.as_str()).cmp(&(
            b.date.as_str(),
            b.time.as_deref().unwrap_or("99:99"),
            b.created_at.as_str(),
        ))
    });
}

/// Fin estimee d'une impression : la personne lance (sa duree), puis la machine tourne seule.
pub fn machine_end(t: &Task) -> Option<String> {
    let start = settings::hm(t.time.as_deref()?)?;
    let m = t.machine_min?;
    Some(settings::fmt_hm((start + t.duration_min + m) % (24 * 60)))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("ary-test-{}-{name}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn assignment_machine_time_and_tombstones() {
        let d = tmp("taches");
        let t = add(
            &d,
            &TaskInput {
                title: "Lancer l'impression des porte-clés".into(),
                date: "2030-03-01".into(),
                time: Some("09:30".into()),
                duration_min: Some(15),
                assignee: Some("Hugo".into()),
                machine_min: Some(130),
                link3d: Some(Link3d { kind: "impression".into(), reference: "abc/b1_1_normal".into(), name: "prénoms ×2".into(), minutes: Some(130), grams: Some(34.2) }),
                ..Default::default()
            },
            "Steven",
        )
        .unwrap();
        assert_eq!(t.assignee, "Hugo");
        // 09:30 + 15 min de lancement + 130 min de machine = 11:55
        assert_eq!(machine_end(&t).as_deref(), Some("11:55"));
        assert!(is_mine(&t, "hugo") && !is_mine(&t, "Steven") && is_mine(&t, ""));
        // un lien 3DLAB de type inconnu est écarté
        let u = update(&d, &t.id, &TaskInput { title: "x".into(), date: "2030-03-01".into(), link3d: Some(Link3d { kind: "autre".into(), reference: "r".into(), ..Default::default() }), ..Default::default() }, "Steven").unwrap();
        assert!(u.link3d.is_none() && u.rev == t.rev + 1);
        // un projet inconnu est refusé avec la liste des projets
        let e = add(&d, &TaskInput { title: "y".into(), project: Some("fantôme".into()), ..Default::default() }, "a").unwrap_err();
        assert!(e.contains("projet inconnu"));
        // suppression : la tâche disparaît des listes, la pierre tombale reste (avec sa révision) pour la synchronisation
        delete(&d, &t.id, "Steven").unwrap();
        assert!(load(&d).unwrap().is_empty());
        let all = load_all(&d).unwrap();
        assert!(all.len() == 1 && all[0].deleted && all[0].title.is_empty() && all[0].rev > u.rev);
        assert!(set_done(&d, &t.id, true, "a").is_err(), "on ne coche pas une tâche supprimée");
    }
}
