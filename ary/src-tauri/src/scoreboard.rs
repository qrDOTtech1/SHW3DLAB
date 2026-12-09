use crate::sources::Project;
use crate::{journal, sources, tasks};
use serde::Serialize;
use std::path::Path;

#[derive(Serialize, Clone, Debug, Default)]
pub struct Card {
    pub id: String,
    pub name: String,
    pub kind: String,
    /// "actif" | "idee" | "pause"
    pub stage: String,
    pub status: String,
    pub focus: bool,
    pub has_location: bool,
    pub launch_label: Option<String>,
    /// Libelles des liens http(s) ; l'ouverture se fait par rang, jamais par l'URL venue de l'interface.
    pub links: Vec<String>,
    /// Resultat reel releve a la main (date + source), sinon None = "a mesurer".
    pub measured_value: Option<f64>,
    pub measured_unit: String,
    pub measured_note: String,
    /// Ce que l'utilisateur a saisi comme encaisse dans le journal.
    pub earned_usd: f64,
    pub earned_blocks: u32,
    pub done_blocks: u32,
    pub done_minutes: u32,
    pub tasks_pending: u32,
    /// Le projet complet, pour le formulaire de modification (champs locaux compris : cette carte ne sort pas d'ici).
    pub raw: Project,
}

#[derive(Serialize, Clone, Debug, Default)]
pub struct Board {
    pub focus_id: String,
    pub focus_share: f64,
    pub cards: Vec<Card>,
    pub earned_total: f64,
    pub done_blocks_total: u32,
    pub sources_path: String,
}

fn stage_rank(s: &str) -> u8 {
    match s {
        "actif" => 0,
        "pause" => 1,
        _ => 2,
    }
}

pub fn build(data: &Path) -> Result<Board, String> {
    let src = sources::load(data)?;
    let totals = journal::totals(data, None, None);
    let pending = tasks::load(data)?;
    let mut cards = Vec::new();
    for p in src.visible() {
        let t = totals.get(&p.id).cloned().unwrap_or_default();
        let (value, unit, note) = match &p.measured {
            Some(m) if m.value.is_some() => (
                m.value,
                if m.unit.is_empty() { "€".to_string() } else { m.unit.clone() },
                format!("relevé du {} — {}", m.as_of, m.source),
            ),
            _ => (None, String::new(), "à mesurer".to_string()),
        };
        cards.push(Card {
            id: p.id.clone(),
            name: p.name.clone(),
            kind: p.kind.clone(),
            stage: p.stage.clone(),
            status: p.status.clone(),
            focus: p.id == src.focus.project_id,
            has_location: p.location.as_deref().map(|l| Path::new(l).is_dir()).unwrap_or(false),
            launch_label: p.launch.as_ref().filter(|l| !l.command.trim().is_empty()).map(|l| {
                if l.label.trim().is_empty() { "Lancer".to_string() } else { l.label.clone() }
            }),
            links: p.links.iter().filter(|l| sources::http_url(&l.url)).map(|l| l.label.clone()).collect(),
            measured_value: value,
            measured_unit: unit,
            measured_note: note,
            earned_usd: t.earned_usd,
            earned_blocks: t.earned_blocks,
            done_blocks: t.done_blocks,
            done_minutes: t.done_minutes,
            tasks_pending: pending.iter().filter(|k| !k.done && k.project_id.as_deref() == Some(p.id.as_str())).count() as u32,
            raw: p.clone(),
        });
    }
    cards.sort_by(|a, b| (!a.focus, stage_rank(&a.stage), a.name.to_lowercase()).cmp(&(!b.focus, stage_rank(&b.stage), b.name.to_lowercase())));
    Ok(Board {
        focus_id: src.focus.project_id.clone(),
        focus_share: src.focus.share,
        earned_total: totals.values().map(|t| t.earned_usd).sum(),
        done_blocks_total: totals.values().map(|t| t.done_blocks).sum(),
        cards,
        sources_path: sources::path(data).to_string_lossy().to_string(),
    })
}
