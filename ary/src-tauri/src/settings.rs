use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};

pub const PROVIDERS: [&str; 4] = ["ollama-cloud", "google", "openrouter", "anthropic"];

pub fn default_chain() -> Vec<String> {
    // Ordre voulu par l'utilisateur : les moins cheres d'abord, Claude en dernier recours.
    // Une etape sans credit echoue en moins d'une seconde et laisse la place a la suivante.
    [
        "ollama-cloud:deepseek-v4.1-flash",
        // 2.5 d'abord : 3.5 reste parfois muet une minute, penible sur plusieurs jours.
        "google:gemini-2.5-flash",
        "google:gemini-3.5-flash",
        "ollama-cloud:gpt-oss:20b",
        "anthropic:claude-opus-5-5",
    ]
    .iter()
    .map(|s| s.to_string())
    .collect()
}

#[derive(Serialize, Deserialize, Clone, Debug)]
#[serde(default)]
pub struct Settings {
    /// Une etape par ligne "fournisseur:modele", essayees dans l'ordre.
    pub chain: Vec<String>,
    /// Cles saisies dans l'app (facultatif) : fournisseur -> cle.
    pub keys: BTreeMap<String, String>,
    pub day_start: String,
    pub day_end: String,
    pub work_minutes: u32,
    pub max_blocks: u32,
    pub daily_target_usd: f64,
    pub note: String,
    pub auto_generate: bool,
    /// Symbole de la monnaie affichee (les champs *_usd gardent leur nom pour ne pas casser les journaux).
    pub currency: String,
    /// Adresse de SHW 3DLAB sur ce PC (boucle locale seulement).
    pub link3d_url: String,
}

pub const DEFAULT_3DLAB: &str = "http://127.0.0.1:8890";

impl Default for Settings {
    fn default() -> Self {
        Self {
            chain: default_chain(),
            keys: BTreeMap::new(),
            day_start: "09:00".into(),
            day_end: "19:00".into(),
            work_minutes: 480,
            max_blocks: 10,
            daily_target_usd: 0.0,
            note: String::new(),
            auto_generate: true,
            currency: "€".into(),
            link3d_url: DEFAULT_3DLAB.into(),
        }
    }
}

#[derive(Clone, Debug)]
pub struct Step {
    pub provider: String,
    pub model: String,
}

impl Step {
    pub fn label(&self) -> String {
        format!("{}:{}", self.provider, self.model)
    }
}

pub fn parse_step(line: &str) -> Option<Step> {
    let l = line.trim();
    if l.is_empty() || l.starts_with('#') {
        return None;
    }
    let (p, m) = l.split_once(':')?;
    let (p, m) = (p.trim(), m.trim());
    if m.is_empty() || !PROVIDERS.contains(&p) {
        return None;
    }
    if !m.chars().all(|c| c.is_ascii_alphanumeric() || "._-:/".contains(c)) {
        return None;
    }
    Some(Step { provider: p.to_string(), model: m.to_string() })
}

pub fn chain_steps(s: &Settings) -> Vec<Step> {
    s.chain.iter().filter_map(|l| parse_step(l)).collect()
}

/// "HH:MM" -> minutes depuis minuit.
pub fn hm(s: &str) -> Option<u32> {
    let (h, m) = s.trim().split_once(':')?;
    let h: u32 = h.trim().parse().ok()?;
    let m: u32 = m.trim().parse().ok()?;
    if h < 24 && m < 60 {
        Some(h * 60 + m)
    } else {
        None
    }
}

pub fn fmt_hm(min: u32) -> String {
    format!("{:02}:{:02}", (min / 60) % 24, min % 60)
}

fn path(dir: &Path) -> PathBuf {
    dir.join("settings.json")
}

pub fn load(dir: &Path) -> Settings {
    let mut s: Settings = fs::read_to_string(path(dir))
        .ok()
        .and_then(|t| serde_json::from_str(&t).ok())
        .unwrap_or_default();
    if chain_steps(&s).is_empty() {
        s.chain = default_chain();
    }
    if hm(&s.day_start).is_none() {
        s.day_start = "09:00".into();
    }
    if hm(&s.day_end).is_none() {
        s.day_end = "19:00".into();
    }
    if s.currency.trim().is_empty() {
        s.currency = "€".into();
    }
    if s.link3d_url.trim().is_empty() {
        s.link3d_url = DEFAULT_3DLAB.into();
    }
    s
}

pub fn save(dir: &Path, s: &Settings) -> Result<(), String> {
    let _guard = crate::store::lock(dir)?;
    crate::store::write_atomic(&path(dir), &serde_json::to_string_pretty(s).unwrap_or_default())
}

fn opencode_key(provider: &str) -> Option<String> {
    let p = dirs::home_dir()?.join(".local").join("share").join("opencode").join("auth.json");
    let v: serde_json::Value = serde_json::from_str(&fs::read_to_string(p).ok()?).ok()?;
    let e = v.get(provider)?;
    if e.get("type")?.as_str()? != "api" {
        return None;
    }
    let k = e.get("key")?.as_str()?.trim().to_string();
    if k.is_empty() {
        None
    } else {
        Some(k)
    }
}

fn add_key(out: &mut Vec<(String, &'static str)>, key: &str, source: &'static str) {
    let k = key.trim();
    if !k.is_empty() && !out.iter().any(|(e, _)| e == k) {
        out.push((k.to_string(), source));
    }
}

/// Toutes les cles connues pour un fournisseur, dans l'ordre d'essai : saisie dans l'app,
/// fichier opencode, variable d'environnement. Une cle refusee laisse la place a la suivante.
pub fn resolve_keys(s: &Settings, provider: &str) -> Vec<(String, &'static str)> {
    let mut out = Vec::new();
    if let Some(k) = s.keys.get(provider) {
        add_key(&mut out, k, "réglage de l'app");
    }
    if let Some(k) = opencode_key(provider) {
        add_key(&mut out, &k, "fichier opencode");
    }
    let envs: &[&str] = match provider {
        "ollama-cloud" => &["OLLAMA_API_KEY"],
        "google" => &["GEMINI_API_KEY", "GOOGLE_API_KEY"],
        "openrouter" => &["OPENROUTER_API_KEY"],
        "anthropic" => &["ANTHROPIC_API_KEY"],
        _ => &[],
    };
    for e in envs {
        if let Ok(v) = std::env::var(e) {
            add_key(&mut out, &v, "système (variable d'environnement)");
        }
    }
    out
}

#[derive(Serialize)]
pub struct KeyStatus {
    pub provider: String,
    pub source: String,
    pub present: bool,
}

/// Ce que l'interface voit : jamais les cles elles-memes.
#[derive(Serialize)]
pub struct SettingsView {
    pub chain: Vec<String>,
    pub day_start: String,
    pub day_end: String,
    pub work_minutes: u32,
    pub max_blocks: u32,
    pub daily_target_usd: f64,
    pub note: String,
    pub auto_generate: bool,
    pub currency: String,
    pub link3d_url: String,
    pub keys: Vec<KeyStatus>,
}

pub fn view(s: &Settings) -> SettingsView {
    SettingsView {
        chain: s.chain.clone(),
        day_start: s.day_start.clone(),
        day_end: s.day_end.clone(),
        work_minutes: s.work_minutes,
        max_blocks: s.max_blocks,
        daily_target_usd: s.daily_target_usd,
        note: s.note.clone(),
        auto_generate: s.auto_generate,
        currency: s.currency.clone(),
        link3d_url: s.link3d_url.clone(),
        keys: PROVIDERS
            .iter()
            .map(|p| {
                let keys = resolve_keys(s, p);
                KeyStatus {
                    provider: p.to_string(),
                    present: !keys.is_empty(),
                    source: if keys.is_empty() {
                        "aucune clé".into()
                    } else {
                        keys.iter().map(|(_, src)| *src).collect::<Vec<_>>().join(" + ")
                    },
                }
            })
            .collect(),
    }
}

#[derive(Deserialize)]
pub struct SettingsInput {
    pub chain: Vec<String>,
    pub day_start: String,
    pub day_end: String,
    pub work_minutes: u32,
    pub max_blocks: u32,
    pub daily_target_usd: f64,
    pub note: String,
    pub auto_generate: bool,
    #[serde(default)]
    pub currency: String,
    #[serde(default)]
    pub link3d_url: String,
    /// Cle vide = on garde l'existante ; "-" = on efface la cle saisie.
    #[serde(default)]
    pub new_keys: BTreeMap<String, String>,
}

pub fn apply_input(dir: &Path, input: SettingsInput) -> Result<Settings, String> {
    let mut s = load(dir);
    let chain: Vec<String> = input.chain.iter().map(|l| l.trim().to_string()).filter(|l| !l.is_empty()).collect();
    for l in &chain {
        if parse_step(l).is_none() {
            return Err(format!(
                "Étape illisible : « {l} ». Format attendu : fournisseur:modèle, avec fournisseur parmi {}.",
                PROVIDERS.join(", ")
            ));
        }
    }
    if chain.is_empty() {
        return Err("La chaîne d'IA est vide.".into());
    }
    let (ds, de) = match (hm(&input.day_start), hm(&input.day_end)) {
        (Some(a), Some(b)) => (a, b),
        _ => return Err("Heures invalides (format HH:MM).".into()),
    };
    if de < ds + 60 {
        return Err("La fin de journée doit être au moins une heure après le début.".into());
    }
    s.chain = chain;
    s.day_start = fmt_hm(ds);
    s.day_end = fmt_hm(de);
    s.work_minutes = input.work_minutes.clamp(60, 900);
    s.max_blocks = input.max_blocks.clamp(3, 16);
    s.daily_target_usd = if input.daily_target_usd.is_finite() { input.daily_target_usd.max(0.0) } else { 0.0 };
    s.note = input.note.chars().take(2000).collect();
    s.auto_generate = input.auto_generate;
    let cur: String = input.currency.trim().chars().take(6).collect();
    s.currency = if cur.is_empty() { "€".into() } else { cur };
    let url = input.link3d_url.trim();
    if url.is_empty() {
        s.link3d_url = DEFAULT_3DLAB.into();
    } else if crate::link3d::loopback_base(url).is_some() {
        s.link3d_url = url.trim_end_matches('/').to_string();
    } else {
        return Err("L'adresse de SHW 3DLAB doit être sur ce PC (127.0.0.1 ou localhost), par exemple http://127.0.0.1:8890.".into());
    }
    for (p, k) in input.new_keys {
        if !PROVIDERS.contains(&p.as_str()) {
            continue;
        }
        let k = k.trim();
        if k == "-" {
            s.keys.remove(&p);
        } else if !k.is_empty() {
            s.keys.insert(p, k.to_string());
        }
    }
    save(dir, &s)?;
    Ok(s)
}
