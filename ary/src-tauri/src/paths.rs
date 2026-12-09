//! Emplacement des donnees et mise a niveau au demarrage.
//!
//! Les donnees vivent dans %USERPROFILE%\.shw-ary, pas dans %APPDATA% : l'application Claude
//! est un paquet Windows qui redirige les ecritures sous AppData vers une copie privee. Un
//! serveur MCP lance par une session Claude ecrirait alors des taches que l'app ne verrait pas.
use crate::{sources, store};
use chrono::Local;
use std::fs;
use std::path::{Path, PathBuf};

fn env_dir(name: &str) -> Option<PathBuf> {
    std::env::var(name).ok().map(|v| v.trim().to_string()).filter(|v| !v.is_empty()).map(PathBuf::from)
}

/// SHW_ARY_DATA_DIR permet de changer de dossier (tests).
pub fn data_dir() -> PathBuf {
    env_dir("SHW_ARY_DATA_DIR")
        .or_else(|| dirs::home_dir().map(|h| h.join(".shw-ary")))
        .unwrap_or_else(|| PathBuf::from(".shw-ary"))
}

/// Ancien emplacement (versions 1.0 et 1.1).
fn legacy_dir() -> Option<PathBuf> {
    if let Some(d) = env_dir("SHW_ARY_LEGACY_DIR") {
        return Some(d);
    }
    if env_dir("SHW_ARY_DATA_DIR").is_some() {
        return None;
    }
    dirs::data_dir().map(|d| d.join("SHW Agent Ary"))
}

fn copy_missing(from: &Path, to: &Path) -> u32 {
    let mut n = 0;
    let Ok(rd) = fs::read_dir(from) else { return 0 };
    let _ = fs::create_dir_all(to);
    for e in rd.flatten() {
        let src = e.path();
        let dst = to.join(e.file_name());
        if src.is_dir() {
            n += copy_missing(&src, &dst);
        } else if !dst.exists() && fs::copy(&src, &dst).is_ok() {
            n += 1;
        }
    }
    n
}

/// Reprend une seule fois les anciennes donnees ; les originaux restent en place.
fn migrate_legacy(dir: &Path) {
    let marker = dir.join("migration.txt");
    if marker.exists() {
        return;
    }
    let Some(old) = legacy_dir() else { return };
    if !old.join("sources.json").exists() {
        return;
    }
    let n = copy_missing(&old, dir);
    let _ = fs::write(&marker, format!("{n} fichier(s) repris de {}\n", old.display()));
}

fn replan_flag(dir: &Path) -> PathBuf {
    dir.join("a_replanifier.flag")
}

/// Ary 2 : l'app devient neutre et partagee par l'equipe. Les donnees de la version 1 (liste de projets figee,
/// journal, taches, releves) sont rangees une fois dans archive/avant-ary-2-<date>/, rien n'est supprime et rien
/// n'est repris dans l'equipe : on repart d'une page blanche.
fn archive_v1(dir: &Path) {
    let dest = dir.join("archive").join(format!("avant-ary-2-{}", Local::now().format("%Y-%m-%d")));
    if fs::create_dir_all(&dest).is_err() {
        return;
    }
    for name in ["journal", "taches.json", "radar.json", "radar_devpost.json", "a_replanifier.flag", "logs"] {
        let from = dir.join(name);
        if from.exists() {
            let _ = fs::rename(&from, dest.join(name));
        }
    }
    if let Ok(rd) = fs::read_dir(dir) {
        for e in rd.flatten() {
            let n = e.file_name().to_string_lossy().to_string();
            if n.starts_with("sources.v") && n.ends_with(".json") {
                let _ = fs::rename(e.path(), dest.join(&n));
            }
        }
    }
    let _ = fs::create_dir_all(dir.join("journal"));
    let _ = fs::create_dir_all(dir.join("logs"));
    let _ = fs::write(
        dest.join("LISEZ-MOI.txt"),
        "Données d'Ary 1 (avant la version neutre en équipe), mises de côté une fois.
Rien n'est supprimé : ouvre ces fichiers si tu veux retrouver un ancien plan.
",
    );
}

/// A appeler au demarrage de l'app, de la ligne de commande et du serveur MCP.
pub fn prepare(dir: &Path) -> Result<(), String> {
    let _guard = store::lock(dir)?;
    let _ = fs::create_dir_all(dir.join("journal"));
    let _ = fs::create_dir_all(dir.join("logs"));
    migrate_legacy(dir);
    if sources::upgrade(dir) {
        archive_v1(dir);
    }
    Ok(())
}

/// Vrai une seule fois apres une mise a jour de la liste de projets : l'app replanifie alors.
pub fn take_replan_flag(dir: &Path) -> bool {
    fs::remove_file(replan_flag(dir)).is_ok()
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::sources::{self, ProjectInput};

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("ary-test-{}-{name}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        d
    }

    #[test]
    fn ary1_data_is_archived_once_then_user_data_is_never_touched() {
        std::env::set_var("SHW_ARY_LEGACY_DIR", std::env::temp_dir().join("ary-test-pas-de-legacy"));
        let d = tmp("migration");
        fs::create_dir_all(d.join("journal")).unwrap();
        fs::create_dir_all(d.join("logs")).unwrap();
        fs::write(d.join("sources.json"), r#"{"version":4,"projects":[{"id":"ancien","name":"Ancien projet","active":true},{"id":"vieux","name":"Vieux","active":false}]}"#).unwrap();
        fs::write(d.join("journal").join("2026-12-06.json"), "{}").unwrap();
        fs::write(d.join("taches.json"), r#"{"tasks":[]}"#).unwrap();
        fs::write(d.join("logs").join("ary.log"), "x").unwrap();

        prepare(&d).unwrap();
        let s = sources::load(&d).unwrap();
        assert!(s.projects.is_empty(), "page blanche : aucun projet de la v1");
        assert_eq!(s.version as u64, sources::DATA_VERSION);
        let arch: Vec<_> = fs::read_dir(d.join("archive")).unwrap().flatten().collect();
        assert_eq!(arch.len(), 1);
        let a = arch[0].path();
        assert!(a.join("journal").join("2026-12-06.json").exists(), "journal mis de côté, pas supprimé");
        assert!(a.join("taches.json").exists() && a.join("sources.v4.json").exists() && a.join("logs").exists());
        assert!(d.join("journal").is_dir(), "dossier journal recréé");

        // l'équipe crée ses projets : un redémarrage ne les touche jamais
        let p = sources::add_project(&d, &ProjectInput { name: "Boutique SHW".into(), stage: "actif".into(), ..Default::default() }, "Steven").unwrap();
        prepare(&d).unwrap();
        prepare(&d).unwrap();
        let s = sources::load(&d).unwrap();
        assert_eq!(s.projects.len(), 1);
        assert_eq!(s.projects[0].id, p.id);
        assert_eq!(fs::read_dir(d.join("archive")).unwrap().count(), 1, "une seule archive");
    }

    #[test]
    fn projects_have_stages_and_deletions_leave_a_tombstone() {
        std::env::set_var("SHW_ARY_LEGACY_DIR", std::env::temp_dir().join("ary-test-pas-de-legacy"));
        let d = tmp("projets");
        prepare(&d).unwrap();
        let idee = sources::add_project(&d, &ProjectInput { name: "Idée : porte-clés lumineux".into(), stage: "idee".into(), ..Default::default() }, "Hugo").unwrap();
        let actif = sources::add_project(&d, &ProjectInput { name: "Boutique".into(), stage: "actif".into(), ..Default::default() }, "Steven").unwrap();
        let s = sources::load(&d).unwrap();
        assert_eq!(s.active().count(), 1, "Ary ne planifie que sur les projets actifs");
        assert_eq!(s.visible().count(), 2);
        assert!(s.find(&idee.id).is_none() && s.find_any(&idee.id).is_some());
        assert!(sources::add_project(&d, &ProjectInput { name: "x".into(), stage: "n'importe quoi".into(), ..Default::default() }, "a").is_err());
        assert!(sources::add_project(&d, &ProjectInput { name: "  ".into(), ..Default::default() }, "a").is_err());
        // une idée devient un projet actif : la révision monte (elle voyagera chez l'équipe)
        let up = sources::update_project(&d, &idee.id, &ProjectInput { name: idee.name.clone(), stage: "actif".into(), ..Default::default() }, "Hugo").unwrap();
        assert!(up.rev > idee.rev);
        sources::set_focus(&d, &actif.id).unwrap();
        sources::delete_project(&d, &actif.id, "Steven").unwrap();
        let s = sources::load(&d).unwrap();
        assert_eq!(s.visible().count(), 1);
        assert!(s.focus.project_id.is_empty(), "le focus d'un projet supprimé est retiré");
        assert!(s.projects.iter().any(|p| p.id == actif.id && p.deleted), "pierre tombale gardée pour la synchronisation");
        // un fichier de la v1 (active:false) devient une idée
        fs::write(d.join("sources.json"), r#"{"version":5,"projects":[{"id":"a","name":"A","active":false},{"id":"b","name":"B"}]}"#).unwrap();
        let s = sources::load(&d).unwrap();
        assert_eq!(s.find_any("a").unwrap().stage, "idee");
        assert_eq!(s.find_any("b").unwrap().stage, "actif");
    }
}
