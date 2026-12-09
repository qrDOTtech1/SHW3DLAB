//! Projets et idees de l'equipe + reglages de planning (focus, consignes).
//!
//! Version 2 d'Ary : plus aucune liste de depart. La graine embarquee est VIDE : chaque equipe cree ses
//! projets dans l'app. Les projets sont PARTAGES entre les postes de l'equipe (voir team.rs) ; `focus` et
//! `consignes` restent propres a ce poste. `location` et `launch` aussi : ils designent des chemins et des
//! commandes de CE PC, ils ne sortent jamais et ne sont jamais acceptes d'un autre poste.
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::fs;
use std::path::{Path, PathBuf};

/// Graine : un fichier vide. Ne jamais y remettre de projets.
const SEED: &str = include_str!("../../sources.json");

/// Version du FORMAT du fichier (pas de son contenu). Les fichiers de la v1 (liste de projets figee,
/// version <= 4) sont mis de cote une fois ; un fichier de version >= 5 n'est jamais remplace.
pub const DATA_VERSION: u64 = 5;
const LEGACY_MAX: u64 = 4;

pub const STAGES: [&str; 3] = ["actif", "idee", "pause"];

#[derive(Serialize, Deserialize, Clone, Debug, Default)]
#[serde(default)]
pub struct Link {
    pub label: String,
    pub url: String,
}

#[derive(Serialize, Deserialize, Clone, Debug, Default)]
#[serde(default)]
pub struct Launch {
    pub label: String,
    pub command: String,
    pub cwd: Option<String>,
}

#[derive(Serialize, Deserialize, Clone, Debug, Default)]
#[serde(default)]
pub struct Measured {
    #[serde(alias = "pnl_usd")]
    pub value: Option<f64>,
    pub unit: String,
    pub as_of: String,
    pub source: String,
}

#[derive(Serialize, Deserialize, Clone, Debug)]
#[serde(default)]
pub struct Project {
    pub id: String,
    pub name: String,
    pub kind: String,
    /// "actif" (Ary planifie dessus) | "idee" (gardee, jamais planifiee) | "pause"
    pub stage: String,
    /// Ancien champ booleen, lu seulement pour les fichiers de la v1.
    #[serde(rename = "active", skip_serializing_if = "Option::is_none")]
    pub legacy_active: Option<bool>,
    pub status: String,
    /// Local a ce PC.
    pub location: Option<String>,
    pub links: Vec<Link>,
    /// Local a ce PC.
    pub launch: Option<Launch>,
    pub measured: Option<Measured>,
    // --- partage entre postes
    pub rev: u64,
    pub by: String,
    pub deleted: bool,
    pub updated_at: String,
}

impl Default for Project {
    fn default() -> Self {
        Self {
            id: String::new(),
            name: String::new(),
            kind: String::new(),
            stage: String::new(),
            legacy_active: None,
            status: String::new(),
            location: None,
            links: vec![],
            launch: None,
            measured: None,
            rev: 0,
            by: String::new(),
            deleted: false,
            updated_at: String::new(),
        }
    }
}

#[derive(Serialize, Deserialize, Clone, Debug)]
#[serde(default)]
pub struct Focus {
    pub project_id: String,
    pub share: f64,
}

impl Default for Focus {
    fn default() -> Self {
        Self { project_id: String::new(), share: 0.6 }
    }
}

#[derive(Serialize, Deserialize, Clone, Debug, Default)]
#[serde(default)]
pub struct Sources {
    pub version: u32,
    pub focus: Focus,
    /// Regles propres a ce poste, ajoutees a la consigne envoyee a l'IA.
    pub consignes: Vec<String>,
    /// Y compris les projets supprimes (pierres tombales) : ils servent a la synchronisation.
    pub projects: Vec<Project>,
}

impl Sources {
    /// Projets non supprimes (actifs, idees, en pause).
    pub fn visible(&self) -> impl Iterator<Item = &Project> {
        self.projects.iter().filter(|p| !p.deleted && !p.id.is_empty())
    }

    /// Ceux sur lesquels Ary planifie.
    pub fn active(&self) -> impl Iterator<Item = &Project> {
        self.visible().filter(|p| p.stage == "actif")
    }

    pub fn find(&self, id: &str) -> Option<&Project> {
        self.active().find(|p| p.id == id)
    }

    pub fn find_any(&self, id: &str) -> Option<&Project> {
        self.visible().find(|p| p.id == id)
    }
}

pub fn path(dir: &Path) -> PathBuf {
    dir.join("sources.json")
}

fn version_of(v: &Value) -> u64 {
    v["version"].as_u64().unwrap_or(0)
}

/// Fichier de la v1 (liste de projets figee) : copie a cote, puis graine vide. Renvoie true quand cela vient
/// d'arriver ; l'appelant met alors le reste des anciennes donnees de cote (paths.rs).
pub fn upgrade(dir: &Path) -> bool {
    let p = path(dir);
    let Ok(txt) = fs::read_to_string(&p) else { return false };
    let Ok(old) = serde_json::from_str::<Value>(txt.trim_start_matches('\u{feff}')) else { return false };
    if version_of(&old) > LEGACY_MAX {
        return false;
    }
    let backup = dir.join(format!("sources.v{}.json", version_of(&old)));
    if fs::write(backup, &txt).is_err() {
        return false;
    }
    fs::write(&p, SEED).is_ok()
}

fn read_value(dir: &Path) -> Result<Value, String> {
    let p = path(dir);
    if !p.exists() {
        fs::create_dir_all(dir).map_err(|e| e.to_string())?;
        fs::write(&p, SEED).map_err(|e| format!("écriture de {} : {e}", p.display()))?;
    }
    let txt = fs::read_to_string(&p).map_err(|e| format!("lecture de {} : {e}", p.display()))?;
    serde_json::from_str(txt.trim_start_matches('\u{feff}'))
        .map_err(|e| format!("sources.json illisible ({e}). Corrige le fichier : {}", p.display()))
}

pub fn normalize(s: &mut Sources) {
    if !(0.1..=1.0).contains(&s.focus.share) {
        s.focus.share = 0.6;
    }
    for p in &mut s.projects {
        if !STAGES.contains(&p.stage.as_str()) {
            p.stage = if p.legacy_active == Some(false) { "idee".into() } else { "actif".into() };
        }
        p.legacy_active = None;
    }
}

pub fn load(dir: &Path) -> Result<Sources, String> {
    let v = read_value(dir)?;
    let mut s: Sources = serde_json::from_value(v).map_err(|e| format!("sources.json : structure inattendue ({e})"))?;
    normalize(&mut s);
    Ok(s)
}

/// L'appelant tient le verrou de donnees.
pub fn save(dir: &Path, s: &Sources) -> Result<(), String> {
    let mut s = s.clone();
    s.version = DATA_VERSION as u32;
    crate::store::write_atomic(&path(dir), &serde_json::to_string_pretty(&s).unwrap_or_default())
}

/// Change le projet focal sans toucher au reste du fichier de l'utilisateur.
pub fn set_focus(dir: &Path, project_id: &str) -> Result<(), String> {
    let _guard = crate::store::lock(dir)?;
    let mut v = read_value(dir)?;
    let known = v["projects"]
        .as_array()
        .map(|a| a.iter().any(|p| p["id"].as_str() == Some(project_id) && p["deleted"].as_bool() != Some(true)))
        .unwrap_or(false);
    if !known && !project_id.is_empty() {
        return Err(format!("projet inconnu : {project_id}"));
    }
    if !v["focus"].is_object() {
        v["focus"] = serde_json::json!({ "share": 0.6 });
    }
    v["focus"]["project_id"] = Value::String(project_id.to_string());
    crate::store::write_atomic(&path(dir), &serde_json::to_string_pretty(&v).unwrap_or_default())
}

// ------------------------------------------------------------------ creation / modification

#[derive(Deserialize, Clone, Debug, Default)]
#[serde(default)]
pub struct ProjectInput {
    pub name: String,
    pub kind: String,
    pub stage: String,
    pub status: String,
    pub links: Vec<Link>,
    pub location: Option<String>,
    pub launch_command: Option<String>,
    pub measured: Option<Measured>,
}

fn clip(s: &str, n: usize) -> String {
    s.trim().chars().take(n).collect()
}

pub fn http_url(u: &str) -> bool {
    let u = u.trim();
    (u.starts_with("https://") || u.starts_with("http://")) && u.len() > 8 && !u.contains(char::is_whitespace)
}

pub fn clean_links(links: &[Link]) -> Vec<Link> {
    links
        .iter()
        .filter(|l| http_url(&l.url))
        .take(12)
        .map(|l| Link { label: clip(&l.label, 60), url: clip(&l.url, 400) })
        .map(|mut l| {
            if l.label.is_empty() {
                l.label = l.url.trim_start_matches("https://").trim_start_matches("http://").chars().take(40).collect();
            }
            l
        })
        .collect()
}

pub fn clean_measured(m: &Measured) -> Option<Measured> {
    let value = m.value.filter(|v| v.is_finite());
    value?;
    Some(Measured { value, unit: clip(&m.unit, 12), as_of: clip(&m.as_of, 10), source: clip(&m.source, 160) })
}

fn slug(name: &str) -> String {
    let mut s = String::new();
    for c in name.to_lowercase().chars() {
        let c = match c {
            'à' | 'â' | 'ä' => 'a',
            'é' | 'è' | 'ê' | 'ë' => 'e',
            'î' | 'ï' => 'i',
            'ô' | 'ö' => 'o',
            'ù' | 'û' | 'ü' => 'u',
            'ç' => 'c',
            c => c,
        };
        if c.is_ascii_alphanumeric() {
            s.push(c);
        } else if !s.ends_with('-') && !s.is_empty() {
            s.push('-');
        }
    }
    let s: String = s.trim_matches('-').chars().take(24).collect();
    if s.is_empty() { "projet".into() } else { s }
}

fn new_id(name: &str, existing: &[Project]) -> String {
    use std::hash::{Hash, Hasher};
    let mut h = std::collections::hash_map::DefaultHasher::new();
    std::time::SystemTime::now().hash(&mut h);
    std::process::id().hash(&mut h);
    name.hash(&mut h);
    let mut n = h.finish();
    loop {
        let id = format!("{}-{:04x}", slug(name), n & 0xffff);
        if !existing.iter().any(|p| p.id == id) {
            return id;
        }
        n = n.wrapping_add(7919);
    }
}

fn now() -> String {
    chrono::Local::now().format("%Y-%m-%dT%H:%M:%S").to_string()
}

fn apply(p: &mut Project, i: &ProjectInput) -> Result<(), String> {
    let name = clip(&i.name, 80);
    if name.is_empty() {
        return Err("Il faut un nom.".into());
    }
    let stage = if i.stage.trim().is_empty() { "actif".to_string() } else { i.stage.trim().to_lowercase() };
    if !STAGES.contains(&stage.as_str()) {
        return Err(format!("état inconnu : {stage} (actif, idee ou pause)"));
    }
    p.name = name;
    p.kind = clip(&i.kind, 40);
    p.stage = stage;
    p.status = clip(&i.status, 600);
    p.links = clean_links(&i.links);
    p.measured = i.measured.as_ref().and_then(clean_measured);
    // Local a ce PC : ne part jamais vers un autre poste.
    p.location = i.location.as_deref().map(|l| clip(l, 260)).filter(|l| !l.is_empty());
    p.launch = i
        .launch_command
        .as_deref()
        .map(|c| clip(c, 400))
        .filter(|c| !c.is_empty())
        .map(|command| Launch { label: "Lancer".into(), command, cwd: None });
    Ok(())
}

fn touch(p: &mut Project, by: &str) {
    p.rev += 1;
    p.by = clip(by, 60);
    p.updated_at = now();
}

pub fn add_project(dir: &Path, i: &ProjectInput, by: &str) -> Result<Project, String> {
    let _guard = crate::store::lock(dir)?;
    let mut s = load(dir)?;
    let mut p = Project::default();
    apply(&mut p, i)?;
    p.id = new_id(&p.name, &s.projects);
    touch(&mut p, by);
    s.projects.push(p.clone());
    save(dir, &s)?;
    Ok(p)
}

pub fn update_project(dir: &Path, id: &str, i: &ProjectInput, by: &str) -> Result<Project, String> {
    let _guard = crate::store::lock(dir)?;
    let mut s = load(dir)?;
    let p = s.projects.iter_mut().find(|p| p.id == id && !p.deleted).ok_or_else(|| format!("projet introuvable : {id}"))?;
    apply(p, i)?;
    touch(p, by);
    let out = p.clone();
    save(dir, &s)?;
    Ok(out)
}

/// Suppression = pierre tombale (le projet disparait des listes mais l'info de suppression se partage).
pub fn delete_project(dir: &Path, id: &str, by: &str) -> Result<(), String> {
    let _guard = crate::store::lock(dir)?;
    let mut s = load(dir)?;
    let p = s.projects.iter_mut().find(|p| p.id == id && !p.deleted).ok_or_else(|| format!("projet introuvable : {id}"))?;
    p.deleted = true;
    touch(p, by);
    if s.focus.project_id == id {
        s.focus.project_id.clear();
    }
    save(dir, &s)
}
