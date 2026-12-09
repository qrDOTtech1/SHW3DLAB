//! Lien avec SHW 3DLAB (l'atelier 3D de l'equipe), sur ce PC et en LECTURE SEULE.
//!
//! Ary demande a 3DLAB les impressions deja tranchees (temps, grammes) pour prevoir le temps de machine dans
//! l'agenda. Rien d'autre ne passe par la : Ary ne commande jamais une imprimante, ne lance aucun tranchage et
//! n'ecrit rien dans 3DLAB. Seules les adresses de la boucle locale sont acceptees.
use crate::settings;
use serde::{Deserialize, Serialize};
use std::path::{Path, PathBuf};
use std::time::Duration;

/// `http://127.0.0.1:8890`, `http://localhost:8890` ou `http://[::1]:8890`, sans chemin. Sinon None.
pub fn loopback_base(url: &str) -> Option<String> {
    let u = url.trim().trim_end_matches('/');
    let rest = u.strip_prefix("http://")?;
    if rest.is_empty() || rest.contains('/') || rest.contains('@') || rest.contains(char::is_whitespace) {
        return None;
    }
    let (host, port) = if let Some(r) = rest.strip_prefix('[') {
        let (h, after) = r.split_once(']')?;
        (h, after.strip_prefix(':'))
    } else {
        match rest.rsplit_once(':') {
            Some((h, p)) => (h, Some(p)),
            None => (rest, None),
        }
    };
    if !matches!(host, "127.0.0.1" | "localhost" | "::1") {
        return None;
    }
    if let Some(p) = port {
        if p.is_empty() || p.len() > 5 || !p.chars().all(|c| c.is_ascii_digit()) {
            return None;
        }
    }
    Some(u.to_string())
}

fn base(dir: &Path) -> Result<String, String> {
    let s = settings::load(dir);
    loopback_base(&s.link3d_url).ok_or_else(|| "adresse de SHW 3DLAB invalide (127.0.0.1 ou localhost seulement)".to_string())
}

fn agent() -> ureq::Agent {
    ureq::AgentBuilder::new()
        .timeout(Duration::from_millis(2500))
        .redirects(0)
        .build()
}

#[derive(Serialize, Default, Debug)]
pub struct Status {
    pub running: bool,
    pub url: String,
    pub detail: String,
    /// 3DLAB est installe sur ce PC (donc Ary sait le lancer).
    pub installed: bool,
}

pub fn status(dir: &Path) -> Status {
    let installed = root(dir).is_some();
    let url = match base(dir) {
        Ok(u) => u,
        Err(e) => return Status { detail: e, installed, ..Default::default() },
    };
    match agent().get(&format!("{url}/api/ary/lien")).call() {
        Ok(r) => match r.into_json::<serde_json::Value>() {
            Ok(v) if v["ok"].as_bool() == Some(true) => Status { running: true, url, detail: format!("SHW 3DLAB {}", v["version"].as_str().unwrap_or("")).trim().to_string(), installed },
            _ => Status { url, detail: "SHW 3DLAB répond mais sans la connexion pour Ary : mets-le à jour (il se met à jour tout seul au lancement).".into(), installed, ..Default::default() },
        },
        Err(ureq::Error::Status(404, _)) => Status {
            url,
            detail: "Cette version de SHW 3DLAB n'a pas encore la connexion pour Ary : relance-le pour qu'il se mette à jour.".into(),
            installed,
            ..Default::default()
        },
        Err(_) => Status { url, detail: "SHW 3DLAB ne tourne pas sur ce PC.".into(), installed, ..Default::default() },
    }
}

#[derive(Serialize, Deserialize, Clone, Debug, Default)]
#[serde(default)]
pub struct Impression {
    /// Dossier de travail 3DLAB.
    pub job: String,
    pub plateau: String,
    pub qualite: String,
    /// Nom lisible (elements du plateau).
    pub nom: String,
    pub minutes: Option<u32>,
    pub grammes: Option<f64>,
    /// Date du fichier (secondes depuis 1970).
    pub date: f64,
}

pub fn impressions(dir: &Path) -> Result<Vec<Impression>, String> {
    let url = base(dir)?;
    let r = agent()
        .get(&format!("{url}/api/ary/impressions"))
        .call()
        .map_err(|e| match e {
            ureq::Error::Status(404, _) => "Cette version de SHW 3DLAB n'a pas encore la connexion pour Ary.".to_string(),
            _ => "SHW 3DLAB ne répond pas : lance-le d'abord.".to_string(),
        })?;
    let mut list: Vec<Impression> = r.into_json().map_err(|e| format!("réponse de SHW 3DLAB illisible : {e}"))?;
    list.truncate(200);
    for i in &mut list {
        i.job = i.job.chars().filter(|c| c.is_ascii_alphanumeric() || *c == '-' || *c == '_').take(40).collect();
        i.plateau = i.plateau.chars().take(40).collect();
        i.qualite = i.qualite.chars().take(20).collect();
        i.nom = i.nom.chars().take(160).collect();
    }
    Ok(list)
}

/// Ou est SHW 3DLAB sur ce PC (le dossier qui contient shw3dlab.pyw) ?
pub fn root(dir: &Path) -> Option<PathBuf> {
    let mut candidates: Vec<PathBuf> = vec![];
    if let Ok(d) = std::env::var("SHW_3DLAB_DIR") {
        candidates.push(PathBuf::from(d.trim()));
    }
    if let Ok(t) = std::fs::read_to_string(dir.join("3dlab.txt")) {
        candidates.push(PathBuf::from(t.trim()));
    }
    if let Some(l) = dirs::data_local_dir() {
        candidates.push(l.join("SHW3DLAB").join("app"));
    }
    candidates.into_iter().find(|c| c.join("shw3dlab.pyw").is_file())
}

/// L'equipe deja configuree dans SHW 3DLAB sur ce PC (onglet Equipe) : prenom, couleur et code d'equipe.
#[derive(Debug, Clone, PartialEq)]
pub struct Identity {
    pub nom: String,
    pub couleur: String,
    /// Code d'equipe de 3DLAB (vide = pas d'equipe configuree la-bas).
    pub code: String,
}

fn identity_from(v: &serde_json::Value) -> Option<Identity> {
    let nom: String = v["nom"].as_str()?.trim().chars().take(40).collect();
    if nom.is_empty() {
        return None;
    }
    Some(Identity {
        nom,
        couleur: v["couleur"].as_str().unwrap_or("").trim().chars().take(7).collect(),
        code: v["code"].as_str().unwrap_or("").trim().to_uppercase().chars().take(60).collect(),
    })
}

static DERNIER_ESSAI_API: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

/// Lit l'equipe de SHW 3DLAB : son fichier data/equipe.json si on sait ou il est, sinon (au plus une fois par
/// 30 s, 3DLAB doit tourner) sa route /api/equipe sur la boucle locale.
pub fn identity(dir: &Path) -> Option<Identity> {
    if let Some(root) = root(dir) {
        let f = root.join("data").join("equipe.json");
        if let Some(v) = std::fs::read_to_string(f).ok().and_then(|t| serde_json::from_str::<serde_json::Value>(t.trim_start_matches('\u{feff}')).ok()) {
            return identity_from(&v);
        }
    }
    let now = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
    if now.saturating_sub(DERNIER_ESSAI_API.load(std::sync::atomic::Ordering::Relaxed)) < 30 {
        return None;
    }
    DERNIER_ESSAI_API.store(now, std::sync::atomic::Ordering::Relaxed);
    let url = base(dir).ok()?;
    let r = ureq::AgentBuilder::new().timeout(Duration::from_millis(500)).redirects(0).build().get(&format!("{url}/api/equipe")).call().ok()?;
    identity_from(&r.into_json::<serde_json::Value>().ok()?)
}

/// Demarre SHW 3DLAB (son lanceur) s'il est installe ici. Ne lance que le fichier trouve par `root`.
pub fn start(dir: &Path) -> Result<(), String> {
    let root = root(dir).ok_or("SHW 3DLAB n'est pas installé sur ce PC (setup/SHW3DLAB_Setup.exe dans le dépôt).")?;
    let candidates = [root.join(".venv").join("Scripts").join("pythonw.exe")];
    let py = candidates.iter().find(|p| p.is_file()).ok_or("l'environnement Python de SHW 3DLAB est introuvable : relance son installation")?;
    let mut c = std::process::Command::new(py);
    c.arg(root.join("shw3dlab.pyw")).current_dir(&root);
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        c.creation_flags(0x0800_0000 | 0x0000_0008); // sans fenetre, detache d'Ary
    }
    c.spawn().map(|_| ()).map_err(|e| format!("lancement impossible : {e}"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_loopback_is_accepted() {
        for ok in ["http://127.0.0.1:8890", "http://localhost:8890/", "http://[::1]:8890", "http://localhost"] {
            assert!(loopback_base(ok).is_some(), "{ok}");
        }
        for ko in ["https://127.0.0.1:8890", "http://192.168.1.5:8890", "http://127.0.0.1.evil.com:8890", "http://localhost@evil.com", "http://127.0.0.1:8890/api", "http://localhost:abc", "ftp://localhost", ""] {
            assert!(loopback_base(ko).is_none(), "{ko}");
        }
    }
}
