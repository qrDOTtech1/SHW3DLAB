//! Tout ce qui ouvre ou lance quelque chose sur la machine passe par ici. Les commandes et les dossiers
//! viennent de sources.json de CE poste (jamais d'un coequipier : team.rs les retire a la reception) ; les
//! liens sont limites a http(s). Rien de ce que renvoie une IA ou un flux externe n'est jamais execute.
use ary_core::{link3d, sources};
use std::path::Path;

fn run_detached(command: &str, cwd: Option<&str>) -> Result<(), String> {
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x0800_0000;
        let mut c = std::process::Command::new("cmd");
        // /S + guillemets externes : cmd execute la ligne telle quelle, guillemets internes compris.
        c.raw_arg("/S").raw_arg("/C").raw_arg(format!("\"{command}\""));
        if let Some(d) = cwd.filter(|d| Path::new(d).is_dir()) {
            c.current_dir(d);
        }
        c.creation_flags(CREATE_NO_WINDOW);
        c.spawn().map(|_| ()).map_err(|e| format!("lancement impossible : {e}"))
    }
    #[cfg(not(windows))]
    {
        let mut c = std::process::Command::new("sh");
        c.arg("-c").arg(command);
        if let Some(d) = cwd.filter(|d| Path::new(d).is_dir()) {
            c.current_dir(d);
        }
        c.spawn().map(|_| ()).map_err(|e| format!("lancement impossible : {e}"))
    }
}

pub fn launch_project(data: &Path, project_id: &str) -> Result<(), String> {
    let src = sources::load(data)?;
    let p = src.find(project_id).ok_or("projet inconnu")?;
    let l = p.launch.as_ref().filter(|l| !l.command.trim().is_empty()).ok_or("ce projet n'a pas de commande de lancement")?;
    let cwd = l.cwd.clone().or_else(|| p.location.clone());
    run_detached(l.command.trim(), cwd.as_deref())
}

pub fn open_project_dir(data: &Path, project_id: &str) -> Result<(), String> {
    let src = sources::load(data)?;
    let p = src.find(project_id).ok_or("projet inconnu")?;
    let loc = p.location.as_deref().ok_or("ce projet n'a pas de dossier")?;
    if !Path::new(loc).is_dir() {
        return Err(format!("dossier introuvable : {loc}"));
    }
    tauri_plugin_opener::open_path(loc, None::<&str>).map_err(|e| e.to_string())
}

pub fn open_project_link(data: &Path, project_id: &str, index: usize) -> Result<(), String> {
    let src = sources::load(data)?;
    let p = src.find(project_id).ok_or("projet inconnu")?;
    let l = p
        .links
        .iter()
        .filter(|l| l.url.starts_with("https://") || l.url.starts_with("http://"))
        .nth(index)
        .ok_or("lien introuvable")?;
    tauri_plugin_opener::open_url(&l.url, None::<&str>).map_err(|e| e.to_string())
}

/// Ouvre l'adresse de SHW 3DLAB dans le navigateur : seulement la boucle locale.
pub fn open_local_url(url: &str) -> Result<(), String> {
    let u = link3d::loopback_base(url).ok_or("adresse refusée : SHW 3DLAB doit être sur ce PC")?;
    tauri_plugin_opener::open_url(u, None::<&str>).map_err(|e| e.to_string())
}

pub fn open_known(path: &Path) -> Result<(), String> {
    if !path.exists() {
        return Err(format!("introuvable : {}", path.display()));
    }
    tauri_plugin_opener::open_path(path, None::<&str>).map_err(|e| e.to_string())
}
