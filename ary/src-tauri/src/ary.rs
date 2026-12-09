//! Ary : construit la journee en interrogeant une chaine d'IA (les moins cheres d'abord).
use crate::journal::ProjTotals;
use crate::settings::{self, Settings, Step};
use crate::sources::Sources;
use crate::state::Block;
use crate::tasks::{self, Task};
use chrono::{Datelike, NaiveDate, Weekday};
use serde::Serialize;
use serde_json::{json, Value};
use std::collections::BTreeMap;
use std::time::{Duration, Instant};

pub struct Window {
    pub start: u32,
    pub end: u32,
    /// Minutes de blocs a produire ; 0 quand la journee est deja remplie.
    pub target: u32,
    /// Creneaux deja pris (taches a heure fixe, blocs faits), tries et sans chevauchement.
    pub busy: Vec<(u32, u32)>,
}

#[derive(Clone, Copy, PartialEq)]
pub enum Mode {
    Plan,
    Ping,
}

fn clip(s: &str, n: usize) -> String {
    let t: String = s.chars().take(n).collect();
    if s.chars().count() > n {
        format!("{t}…")
    } else {
        t
    }
}

fn post_json(url: &str, headers: &[(&str, String)], body: &Value) -> Result<Value, String> {
    let agent = ureq::AgentBuilder::new()
        .timeout_connect(Duration::from_secs(15))
        .timeout(Duration::from_secs(240))
        .user_agent("ary/1.0")
        .build();
    let mut req = agent.post(url).set("content-type", "application/json");
    for (k, v) in headers {
        req = req.set(k, v);
    }
    match req.send_json(body) {
        Ok(r) => r.into_json::<Value>().map_err(|e| format!("réponse illisible : {e}")),
        Err(ureq::Error::Status(code, r)) => Err(explain(code, &r.into_string().unwrap_or_default())),
        Err(e) => Err(format!("réseau : {}", clip(&e.to_string(), 220))),
    }
}

/// Message d'erreur lisible : le code, ce qu'il veut dire, et la phrase du fournisseur.
fn explain(code: u16, body: &str) -> String {
    let said = serde_json::from_str::<Value>(body)
        .ok()
        .and_then(|v| {
            v.pointer("/error/message")
                .or_else(|| v.get("error"))
                .or_else(|| v.get("message"))
                .and_then(|m| m.as_str())
                .map(str::to_string)
        })
        .unwrap_or_else(|| body.trim().to_string());
    let hint = match code {
        401 | 403 => "clé refusée",
        402 => "crédit ou abonnement requis chez ce fournisseur",
        404 => "modèle introuvable",
        429 => "quota dépassé",
        500..=599 => "panne côté fournisseur",
        _ => "demande refusée",
    };
    format!("HTTP {code} ({hint}) : {}", clip(&said, 220))
}

fn is_key_problem(err: &str) -> bool {
    ["HTTP 401", "HTTP 402", "HTTP 403"].iter().any(|p| err.starts_with(p))
}

/// Essaie chaque cle connue du fournisseur ; renvoie le texte et l'origine de la cle qui a marche.
pub fn call_with_keys(
    step: &Step,
    keys: &[(String, &'static str)],
    system: &str,
    user: &str,
    mode: Mode,
) -> Result<(String, &'static str), String> {
    if keys.is_empty() {
        return Err("aucune clé pour ce fournisseur".into());
    }
    let mut errors: Vec<String> = Vec::new();
    for (key, source) in keys {
        let mut result = call(step, key, system, user, mode);
        // Fournisseur sature : un seul nouvel essai apres une courte attente.
        if mode == Mode::Plan && matches!(&result, Err(e) if e.starts_with("HTTP 429") || e.starts_with("HTTP 503")) {
            std::thread::sleep(Duration::from_secs(8));
            result = call(step, key, system, user, mode);
        }
        match result {
            Ok(text) => return Ok((text, source)),
            Err(e) => {
                let retry = is_key_problem(&e);
                errors.push(format!("clé du {source} : {e}"));
                if !retry {
                    break;
                }
            }
        }
    }
    Err(errors.join(" | "))
}

/// Ollama Cloud et OpenRouter parlent le format "chat completions".
fn openai_compat(url: &str, key: &str, model: &str, system: &str, user: &str, mode: Mode) -> Result<String, String> {
    let base = json!({
        "model": model,
        "stream": false,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user}
        ]
    });
    let auth = [("authorization", format!("Bearer {key}"))];
    let v = if mode == Mode::Plan {
        let mut with_json = base.clone();
        with_json["response_format"] = json!({"type": "json_object"});
        match post_json(url, &auth, &with_json) {
            // Certains modeles refusent le mode JSON : on redemande sans.
            Err(e) if e.starts_with("HTTP 400") => post_json(url, &auth, &base)?,
            other => other?,
        }
    } else {
        post_json(url, &auth, &base)?
    };
    let content = v.pointer("/choices/0/message/content").and_then(|c| c.as_str()).unwrap_or("").trim();
    if content.is_empty() {
        return Err(format!("réponse vide ({})", clip(&v.to_string(), 200)));
    }
    Ok(content.to_string())
}

fn gemini(key: &str, model: &str, system: &str, user: &str, mode: Mode) -> Result<String, String> {
    let url = format!("https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent");
    let mut body = json!({
        "system_instruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}]
    });
    if mode == Mode::Plan {
        body["generationConfig"] = json!({"responseMimeType": "application/json"});
    }
    let v = post_json(&url, &[("x-goog-api-key", key.to_string())], &body)?;
    let text: String = v
        .pointer("/candidates/0/content/parts")
        .and_then(|p| p.as_array())
        .map(|a| {
            a.iter()
                .filter(|p| p["thought"].as_bool() != Some(true))
                .filter_map(|p| p["text"].as_str())
                .collect::<Vec<_>>()
                .join("")
        })
        .unwrap_or_default();
    if text.trim().is_empty() {
        return Err(format!("réponse vide ({})", clip(&v.to_string(), 200)));
    }
    Ok(text)
}

fn plan_schema() -> Value {
    json!({
        "type": "object",
        "properties": {
            "summary": {"type": "string"},
            "blocks": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string"},
                        "project_id": {"type": "string"},
                        "start": {"type": "string"},
                        "duration_min": {"type": "integer"},
                        "estimated_usd": {"type": "number"},
                        "basis": {"type": "string", "enum": ["mesure", "hypothese", "aucun"]},
                        "stake": {"type": "string"},
                        "rationale": {"type": "string"},
                        "steps": {"type": "array", "items": {"type": "string"}},
                        "tags": {"type": "array", "items": {"type": "string"}}
                    },
                    "required": ["title", "project_id", "start", "duration_min", "estimated_usd", "basis", "stake", "rationale", "steps", "tags"],
                    "additionalProperties": false
                }
            }
        },
        "required": ["summary", "blocks"],
        "additionalProperties": false
    })
}

/// API Messages d'Anthropic en HTTP direct (pas de SDK officiel en Rust).
fn anthropic(key: &str, model: &str, system: &str, user: &str, mode: Mode) -> Result<String, String> {
    let mut body = json!({
        "model": model,
        "max_tokens": if mode == Mode::Plan { 16000 } else { 2000 },
        "system": system,
        "messages": [{"role": "user", "content": user}]
    });
    let mut oc = serde_json::Map::new();
    if !model.contains("-4-5") {
        oc.insert("effort".into(), json!(if mode == Mode::Plan { "medium" } else { "low" }));
    }
    if mode == Mode::Plan {
        oc.insert("format".into(), json!({"type": "json_schema", "schema": plan_schema()}));
    }
    if !oc.is_empty() {
        body["output_config"] = Value::Object(oc);
    }
    let mut headers = vec![("x-api-key", key.to_string()), ("anthropic-version", "2026-10-21".to_string())];
    // Sur ces modeles, un refus du classifieur de securite est rattrape cote serveur.
    const WITH_FALLBACK: [&str; 5] =
        ["claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-2", "claude-fable-5-1"];
    if WITH_FALLBACK.contains(&model) {
        headers.push(("anthropic-beta", "server-side-fallback-2026-07-01".to_string()));
        body["fallbacks"] = json!("default");
    }
    let v = post_json("https://api.anthropic.com/v1/messages", &headers, &body)?;
    match v["stop_reason"].as_str() {
        Some("refusal") => return Err("demande refusée par le modèle".into()),
        Some("max_tokens") => return Err("réponse coupée avant la fin".into()),
        _ => {}
    }
    let text: String = v["content"]
        .as_array()
        .map(|a| {
            a.iter()
                .filter(|b| b["type"].as_str() == Some("text"))
                .filter_map(|b| b["text"].as_str())
                .collect::<Vec<_>>()
                .join("")
        })
        .unwrap_or_default();
    if text.trim().is_empty() {
        return Err(format!("réponse vide ({})", clip(&v.to_string(), 200)));
    }
    Ok(text)
}

pub fn call(step: &Step, key: &str, system: &str, user: &str, mode: Mode) -> Result<String, String> {
    match step.provider.as_str() {
        "ollama-cloud" => openai_compat("https://ollama.com/v1/chat/completions", key, &step.model, system, user, mode),
        "openrouter" => openai_compat("https://openrouter.ai/api/v1/chat/completions", key, &step.model, system, user, mode),
        "google" => gemini(key, &step.model, system, user, mode),
        "anthropic" => anthropic(key, &step.model, system, user, mode),
        other => Err(format!("fournisseur inconnu : {other}")),
    }
}

#[derive(Serialize, Clone, Debug)]
pub struct StepTest {
    pub step: String,
    pub ok: bool,
    pub ms: u128,
    pub detail: String,
}

/// Envoie un message minuscule a chaque etape de la chaine pour savoir lesquelles repondent.
pub fn test_chain(s: &Settings) -> Vec<StepTest> {
    settings::chain_steps(s)
        .iter()
        .map(|step| {
            let keys = settings::resolve_keys(s, &step.provider);
            let t0 = Instant::now();
            let r = call_with_keys(step, &keys, "Tu es un test de connexion.", "Réponds uniquement par le mot : ok", Mode::Ping);
            let ms = t0.elapsed().as_millis();
            match r {
                Ok((t, src)) => StepTest { step: step.label(), ok: true, ms, detail: format!("répond « {} » (clé : {src})", clip(t.trim(), 40)) },
                Err(e) => StepTest { step: step.label(), ok: false, ms, detail: e },
            }
        })
        .collect()
}

// ---------------------------------------------------------------- lecture de la reponse

pub struct BlockDraft {
    pub title: String,
    pub project_ref: String,
    pub start: String,
    pub duration_min: u32,
    pub estimated_usd: f64,
    pub basis: String,
    pub stake: String,
    pub rationale: String,
    pub steps: Vec<String>,
    pub tags: Vec<String>,
}

pub struct Draft {
    pub summary: String,
    pub blocks: Vec<BlockDraft>,
}

fn strip_think(text: &str) -> String {
    let mut out = String::new();
    let mut rest = text;
    while let Some(i) = rest.find("<think>") {
        out.push_str(&rest[..i]);
        match rest[i..].find("</think>") {
            Some(j) => rest = &rest[i + j + 8..],
            None => {
                rest = "";
                break;
            }
        }
    }
    out.push_str(rest);
    out
}

fn extract_json(text: &str) -> Option<Value> {
    let t = strip_think(text);
    let t = t.trim();
    if let Ok(v) = serde_json::from_str::<Value>(t) {
        return Some(v);
    }
    // La premiere valeur JSON complete, meme suivie d'une accolade en trop ou de texte.
    let a = t.find('{')?;
    serde_json::Deserializer::from_str(&t[a..]).into_iter::<Value>().next()?.ok()
}

fn num(v: &Value) -> Option<f64> {
    v.as_f64().or_else(|| v.as_str().and_then(|s| s.trim().replace(',', ".").parse().ok()))
}

fn text(v: &Value) -> String {
    v.as_str().unwrap_or("").trim().to_string()
}

fn list(v: &Value) -> Vec<String> {
    v.as_array()
        .map(|a| a.iter().filter_map(|x| x.as_str()).map(|s| s.trim().to_string()).filter(|s| !s.is_empty()).collect())
        .unwrap_or_default()
}

pub fn parse_plan(raw: &str) -> Result<Draft, String> {
    let v = extract_json(raw).ok_or_else(|| format!("pas de JSON dans la réponse ({})", clip(raw.trim(), 120)))?;
    let blocks = v["blocks"].as_array().ok_or("JSON sans liste « blocks »")?;
    let blocks = blocks
        .iter()
        .map(|b| BlockDraft {
            title: text(&b["title"]),
            project_ref: {
                let id = text(&b["project_id"]);
                if id.is_empty() { text(&b["project"]) } else { id }
            },
            start: text(&b["start"]),
            duration_min: num(&b["duration_min"]).filter(|d| d.is_finite() && *d > 0.0).map(|d| d.round() as u32).unwrap_or(45),
            estimated_usd: num(&b["estimated_usd"]).filter(|d| d.is_finite() && *d > 0.0).unwrap_or(0.0),
            basis: text(&b["basis"]).to_lowercase(),
            stake: text(&b["stake"]),
            rationale: text(&b["rationale"]),
            steps: list(&b["steps"]),
            tags: list(&b["tags"]),
        })
        .filter(|b| !b.title.is_empty())
        .collect();
    Ok(Draft { summary: text(&v["summary"]), blocks })
}

/// Transforme la reponse de l'IA en blocs surs : horaires recales, durees bornees,
/// projets reconnus. Aucune commande ni aucun chemin ne vient de l'IA.
pub fn materialize(
    draft: Draft,
    src: &Sources,
    win: &Window,
    date: &str,
    generation: u32,
    max_blocks: u32,
) -> Result<(String, Vec<Block>), String> {
    let mut items: Vec<(Option<u32>, BlockDraft)> = draft.blocks.into_iter().map(|b| (settings::hm(&b.start), b)).collect();
    items.sort_by_key(|(s, _)| s.unwrap_or(u32::MAX));
    let mut cursor = win.start;
    let mut out: Vec<Block> = Vec::new();
    for (s, b) in items {
        if out.len() as u32 >= max_blocks {
            break;
        }
        let dur = b.duration_min.clamp(30, 90);
        let mut start = s.unwrap_or(cursor).max(cursor);
        // Un bloc ne chevauche jamais une tache a heure fixe ni un bloc deja fait.
        while let Some((_, z)) = win.busy.iter().find(|(a, z)| start < *z && start + dur > *a) {
            start = (z + 5).div_ceil(5) * 5;
        }
        if start + dur > 24 * 60 || start > win.end + 60 {
            break;
        }
        cursor = start + dur + 5;
        let found = src
            .active()
            .find(|p| p.id.eq_ignore_ascii_case(&b.project_ref) || p.name.eq_ignore_ascii_case(&b.project_ref));
        let basis = if b.estimated_usd <= 0.0 {
            "aucun"
        } else if b.basis.contains("mesur") {
            "mesure"
        } else {
            "hypothese"
        };
        out.push(Block {
            id: format!("{date}-g{generation}-{:02}", out.len() + 1),
            title: clip(&b.title, 140),
            project_id: found.map(|p| p.id.clone()),
            project: found.map(|p| p.name.clone()).unwrap_or_else(|| {
                if b.project_ref.is_empty() { "Hors liste".to_string() } else { clip(&b.project_ref, 60) }
            }),
            tags: b.tags.iter().take(5).map(|t| clip(t, 24)).collect(),
            start: settings::fmt_hm(start),
            duration_min: dur,
            estimated_usd: (b.estimated_usd * 100.0).round() / 100.0,
            basis: basis.to_string(),
            stake: clip(&b.stake, 140),
            actual_usd: None,
            rationale: clip(&b.rationale, 600),
            steps: b.steps.iter().take(6).map(|t| clip(t, 220)).collect(),
            done: false,
            notes: String::new(),
            completed_at: None,
        });
    }
    if out.is_empty() {
        return Err("aucun bloc exploitable dans la réponse".into());
    }
    let total: u32 = out.iter().map(|b| b.duration_min).sum();
    let floor = if win.busy.is_empty() { 0.6 } else { 0.5 };
    if win.target >= 60 && (total as f64) < floor * win.target as f64 {
        return Err(format!("journée trop courte : {total} min planifiées pour {} demandées", win.target));
    }
    Ok((clip(&draft.summary, 400), out))
}

// ---------------------------------------------------------------- consigne envoyee a l'IA

fn dur(min: u32) -> String {
    if min >= 60 {
        format!("{} h {:02}", min / 60, min % 60)
    } else {
        format!("{min} min")
    }
}

pub struct PromptInput<'a> {
    pub settings: &'a Settings,
    pub date: NaiveDate,
    pub window: &'a Window,
    pub sources: &'a Sources,
    pub totals: &'a BTreeMap<String, ProjTotals>,
    pub history: &'a BTreeMap<String, ProjTotals>,
    pub done: &'a [Block],
    /// Taches personnelles de ce jour (faites ou non).
    pub day_tasks: &'a [Task],
    /// Taches non faites des jours precedents.
    pub overdue: &'a [Task],
    /// Titres des blocs deja planifies les jours precedents.
    pub previous: &'a [(String, Vec<String>)],
    /// La personne pour qui on planifie (nom d'equipe), vide si l'app n'est pas en equipe.
    pub me: &'a str,
}

/// `machine` : mentionner l'impression (faux pour une tache en retard : son impression est depuis longtemps finie).
fn task_line(t: &Task, machine: bool) -> String {
    let mut s = format!("« {} » ({} min", clip(&t.title, 160), t.duration_min);
    if !t.project.is_empty() {
        s.push_str(&format!(", {}", t.project));
    }
    s.push(')');
    if let Some(m) = t.machine_min.filter(|_| machine) {
        // La machine tourne seule : ce temps n'est pas du temps de la personne.
        s.push_str(&format!(" — impression : la machine tourne seule {}", dur(m)));
        if let Some(end) = tasks::machine_end(t) {
            s.push_str(&format!(", fin estimée vers {end}"));
        }
        if let Some(g) = t.link3d.as_ref().and_then(|l| l.grams) {
            s.push_str(&format!(", {g:.0} g de filament"));
        }
    }
    if !t.note.is_empty() {
        s.push_str(&format!(" — {}", clip(&t.note.replace('\n', " "), 240)));
    }
    if let Some(c) = t.comments.last() {
        s.push_str(&format!(" — dernier commentaire : {}", clip(&c.text.replace('\n', " "), 160)));
    }
    s
}
pub fn build_prompts(i: &PromptInput) -> (String, String) {
    let share = (i.sources.focus.share * 100.0).round() as u32;
    let cur = i.settings.currency.trim();
    let cur = if cur.is_empty() { "€" } else { cur };
    let focal_exists = i.sources.find(&i.sources.focus.project_id).is_some();
    let focal_rule = if focal_exists {
        format!("- Le projet FOCAL reçoit environ {share} % du temps de la journée. Les autres projets se partagent le reste en blocs courts.")
    } else {
        "- Il n'y a pas de projet focal : répartis le temps entre les projets actifs selon leur état et les tâches en attente.".to_string()
    };
    let who = if i.me.trim().is_empty() || i.me == "app" { "d'une personne".to_string() } else { format!("de {}", i.me.trim()) };
    let system = format!(
        "Tu es Ary, l'agent qui planifie la journée de travail {who}, dans une petite équipe. Tu reçois l'état réel des projets actifs de l'équipe et les consignes, et tu construis une journée de blocs concrets, sur ces projets uniquement : ne propose et ne mentionne aucune autre activité.\n\
\n\
Règles :\n\
- Chaque bloc dure entre 30 et 90 minutes et décrit une action précise, faisable aujourd'hui, avec 2 à 4 étapes concrètes. Aucun bloc vague (« réfléchir à », « avancer sur »).\n\
- N'utilise que les projets listés, désignés par leur identifiant exact dans project_id.\n\
{focal_rule}\n\
- Les blocs se suivent sans chevauchement, avec 5 minutes de battement entre deux blocs, et une pause repas d'au moins 45 minutes si la journée dépasse 6 heures. Le dernier bloc fait le bilan de la journée et prépare le lendemain.\n\
- Une impression 3D en cours tourne seule : son temps de machine n'occupe pas la personne. Quand une impression se termine pendant la journée, prévois un bloc court (30 minutes) pour retirer la pièce et lancer la suivante, à l'heure de fin indiquée ou juste après.\n\
- Montant (estimated_usd) : ce que le bloc peut encaisser directement, en {cur}. Mets 0 quand le bloc ne peut rien encaisser lui-même (conception, fabrication, rangement). basis vaut « mesure » seulement si l'historique fourni montre de l'argent réellement encaissé pour ce type de bloc, « hypothese » pour une estimation sans preuve, « aucun » quand le montant est 0.\n\
- Enjeu (stake) : laisse toujours vide.\n\
- N'invente aucun chiffre sur les projets (ventes, utilisateurs, gains). Si une donnée manque, écris « à mesurer ».\n\
- Écris en français, de façon directe.\n\
\n\
Réponds uniquement par un objet JSON, sans texte autour, de cette forme :\n\
{{\"summary\": \"la logique de la journée en une ou deux phrases\", \"blocks\": [{{\"title\": \"...\", \"project_id\": \"identifiant-exact\", \"start\": \"HH:MM\", \"duration_min\": 60, \"estimated_usd\": 0, \"basis\": \"aucun\", \"stake\": \"\", \"rationale\": \"pourquoi ce bloc, aujourd'hui\", \"steps\": [\"étape 1\", \"étape 2\"], \"tags\": [\"mot\"]}}]}}"
    );

    let weekday = match i.date.weekday() {
        Weekday::Mon => "lundi",
        Weekday::Tue => "mardi",
        Weekday::Wed => "mercredi",
        Weekday::Thu => "jeudi",
        Weekday::Fri => "vendredi",
        Weekday::Sat => "samedi",
        Weekday::Sun => "dimanche",
    };
    let mut u = String::new();
    u.push_str(&format!(
        "JOURNÉE À PLANIFIER : {weekday} {}\nPlage : de {} à {}. Total des durées de blocs attendu : {} minutes ({}), à 15 minutes près. Au plus {} blocs.\n",
        i.date.format("%d/%m/%Y"),
        settings::fmt_hm(i.window.start),
        settings::fmt_hm(i.window.end),
        i.window.target,
        dur(i.window.target),
        i.settings.max_blocks
    ));
    if i.settings.daily_target_usd > 0.0 {
        u.push_str(&format!("Objectif d'encaissement du jour fixé par l'utilisateur : {:.0} {cur}.\n", i.settings.daily_target_usd));
    }

    if !i.sources.consignes.is_empty() {
        u.push_str("\nCONSIGNES PROPRES À CE PLANNING (elles priment sur les règles générales) :\n");
        for c in i.sources.consignes.iter().take(20) {
            u.push_str(&format!("- {}\n", clip(c, 400)));
        }
    }

    u.push_str("\nPROJETS ACTIFS (n'utilise que ces identifiants) :\n");
    for p in i.sources.active() {
        let focal = if p.id == i.sources.focus.project_id { "  <= PROJET FOCAL" } else { "" };
        u.push_str(&format!("- {} | {} | type : {}{focal}\n", p.id, p.name, if p.kind.is_empty() { "?" } else { &p.kind }));
        if !p.status.is_empty() {
            u.push_str(&format!("  état : {}\n", clip(&p.status, 300)));
        }
        match &p.measured {
            Some(m) if m.value.is_some() => u.push_str(&format!(
                "  résultat réel relevé : {:+.2} {} au {} ({})\n",
                m.value.unwrap_or(0.0),
                if m.unit.is_empty() { cur } else { &m.unit },
                m.as_of,
                clip(&m.source, 160)
            )),
            _ => u.push_str("  résultat réel : à mesurer\n"),
        }
        if let Some(t) = i.totals.get(&p.id) {
            u.push_str(&format!(
                "  journal : {} bloc(s) fait(s), {}, encaissé saisi {:.2} {cur} sur {} bloc(s) renseigné(s)\n",
                t.done_blocks,
                dur(t.done_minutes),
                t.earned_usd,
                t.earned_blocks
            ));
        }
    }

    u.push_str("\nHISTORIQUE DES 14 DERNIERS JOURS (blocs faits) :\n");
    if i.history.is_empty() {
        u.push_str("aucun bloc fait : toute estimation de montant est une hypothèse.\n");
    } else {
        for (id, t) in i.history {
            let name = i.sources.find(id).map(|p| p.name.as_str()).unwrap_or(if id.is_empty() { "hors liste" } else { id });
            u.push_str(&format!(
                "- {name} : {} bloc(s), {}, estimé {:.0} {cur}, encaissé saisi {:.2} {cur} sur {} bloc(s) renseigné(s)\n",
                t.done_blocks,
                dur(t.done_minutes),
                t.est_done_usd,
                t.earned_usd,
                t.earned_blocks
            ));
        }
    }

    if !i.done.is_empty() {
        u.push_str("\nDÉJÀ FAIT CE JOUR-LÀ (ne pas replanifier) :\n");
        for b in i.done {
            u.push_str(&format!("- {} {} ({}, {} min)\n", b.start, clip(&b.title, 120), b.project, b.duration_min));
        }
    }

    let timed: Vec<&Task> = i.day_tasks.iter().filter(|t| t.time.is_some() && !t.done).collect();
    if !timed.is_empty() {
        u.push_str("\nCRÉNEAUX DÉJÀ PRIS par les tâches à heure fixe (ne place rien dessus, ne les recopie pas en blocs) :\n");
        for t in timed {
            u.push_str(&format!("- {} : {}\n", t.time.as_deref().unwrap_or(""), task_line(t, true)));
        }
    }
    let untimed: Vec<&Task> = i.day_tasks.iter().filter(|t| t.time.is_none() && !t.done).collect();
    if !untimed.is_empty() {
        u.push_str("\nTÂCHES SANS HEURE de ce jour (elles sont déjà affichées : ne les recopie pas en blocs, leur temps est déjà retiré de ton total) :\n");
        for t in untimed {
            u.push_str(&format!("- {}\n", task_line(t, true)));
        }
    }
    if !i.overdue.is_empty() {
        u.push_str("\nTÂCHES EN RETARD (pour contexte : si l'une presse, prévois un bloc qui la traite et dis-le dans rationale) :\n");
        for t in i.overdue.iter().take(15) {
            u.push_str(&format!("- prévue le {} : {}\n", t.date, task_line(t, false)));
        }
    }
    if !i.previous.is_empty() {
        u.push_str("\nDÉJÀ PRÉVU LES JOURS PRÉCÉDENTS (fais avancer la suite, ne recopie pas la même journée) :\n");
        for (date, titles) in i.previous {
            u.push_str(&format!("- {date} : {}\n", clip(&titles.join(" ; "), 600)));
        }
    }

    let note = i.settings.note.trim();
    u.push_str(&format!(
        "\nNOTE DE L'UTILISATEUR POUR AUJOURD'HUI : {}\n\nConstruis la journée. Réponds uniquement par l'objet JSON.",
        if note.is_empty() { "(aucune)" } else { note }
    ));
    (system, u)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::sources::{Focus, Project};
    use crate::tasks::Link3d;

    #[test]
    fn prompt_is_neutral_and_knows_machine_time() {
        let s = Settings::default();
        let src = Sources {
            version: 5,
            focus: Focus::default(),
            consignes: vec![],
            projects: vec![Project { id: "boutique-1a2b".into(), name: "Boutique".into(), stage: "actif".into(), ..Default::default() }],
        };
        let win = Window { start: 9 * 60, end: 19 * 60, target: 360, busy: vec![] };
        let impression = Task {
            title: "Lancer l'impression des prénoms".into(),
            time: Some("10:00".into()),
            duration_min: 15,
            machine_min: Some(125),
            link3d: Some(Link3d { kind: "impression".into(), reference: "j/b1_1_normal".into(), name: "prénoms".into(), minutes: Some(125), grams: Some(41.0) }),
            ..Default::default()
        };
        let empty = BTreeMap::new();
        let day = [impression];
        let (system, user) = build_prompts(&PromptInput {
            settings: &s,
            date: NaiveDate::from_ymd_opt(2030, 3, 1).unwrap(),
            window: &win,
            sources: &src,
            totals: &empty,
            history: &empty,
            done: &[],
            day_tasks: &day,
            overdue: &[],
            previous: &[],
            me: "Hugo",
        });
        let all = format!("{system}\n{user}").to_lowercase();
        for banned in ["trading", "bot ", "hackathon", "devpost", "polymarket", "cagnotte", " $"] {
            assert!(!all.contains(banned), "mot interdit dans la consigne : {banned}");
        }
        assert!(system.contains("de Hugo"), "la personne est nommée");
        assert!(user.contains("la machine tourne seule 2 h 05") && user.contains("fin estimée vers 12:20"), "{user}");
        assert!(user.contains("41 g"));
        // une tache en retard : son impression est finie depuis longtemps, on n'en parle pas
        let vieille = Task { date: "2030-02-27".into(), ..day[0].clone() };
        let (_, user2) = build_prompts(&PromptInput {
            settings: &s, date: NaiveDate::from_ymd_opt(2030, 3, 1).unwrap(), window: &win, sources: &src, totals: &empty, history: &empty,
            done: &[], day_tasks: &[], overdue: &[vieille], previous: &[], me: "Hugo",
        });
        assert!(user2.contains("TÂCHES EN RETARD") && !user2.contains("machine tourne seule"), "{user2}");
        assert!(system.contains("en €"), "monnaie des réglages");
        assert!(system.contains("Il n'y a pas de projet focal"), "sans focal, pas de règle de pourcentage");
    }
}
