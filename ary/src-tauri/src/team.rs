//! Equipe : identite de ce poste et fusion des taches / projets entre postes.
//!
//! Le transport (relais chiffre + lien direct entre PC) est dans l'interface (ui/equipe.js) ; ici vit tout ce
//! qui touche aux fichiers, pour que la fusion soit sous verrou, atomique et testable.
//!
//! Regle de fusion, par element : la plus grande revision gagne (`rev`, un compteur, jamais l'heure du PC),
//! a egalite le nom de l'auteur departage. Les commentaires d'une tache se reunissent. Une suppression est une
//! pierre tombale qui se partage comme le reste. Ce qui arrive d'un autre poste est toujours nettoye : textes
//! bornes, URL http(s) seulement, aucune commande ni chemin de dossier.
use crate::sources::{self, Project};
use crate::tasks::{self, Comment, Task};
use crate::{engine, settings, store};
use serde::{Deserialize, Serialize};
use serde_json::{json, Value};
use std::collections::BTreeMap;
use std::fs;
use std::path::{Path, PathBuf};

const MAX_REV: u64 = 1_000_000_000;

#[derive(Serialize, Deserialize, Clone, Debug, Default)]
#[serde(default)]
pub struct TeamConfig {
    pub nom: String,
    pub couleur: String,
    /// Cle partagee de l'equipe (secrete). Vide = pas d'equipe.
    pub cle: String,
    /// D'ou vient l'equipe : "3dlab" (reprise automatiquement de SHW 3DLAB : meme equipe, meme code), "manuel"
    /// (cle creee ou saisie dans Ary, ou equipe quittee a la main : plus jamais reprise toute seule), "" (rien fait).
    pub source: String,
}

pub fn config_path(dir: &Path) -> PathBuf {
    dir.join("equipe.json")
}

pub fn load_config(dir: &Path) -> TeamConfig {
    fs::read_to_string(config_path(dir))
        .ok()
        .and_then(|t| serde_json::from_str(t.trim_start_matches('\u{feff}')).ok())
        .unwrap_or_default()
}

fn is_color(c: &str) -> bool {
    c.len() == 7 && c.starts_with('#') && c[1..].chars().all(|x| x.is_ascii_hexdigit())
}

/// Les champs non fournis (None) ne changent pas.
pub fn set_config(dir: &Path, nom: Option<&str>, couleur: Option<&str>, cle: Option<&str>) -> Result<TeamConfig, String> {
    let _g = store::lock(dir)?;
    let mut c = load_config(dir);
    if let Some(n) = nom {
        let n = tasks::clip(n, 40);
        if n.is_empty() {
            return Err("Il faut un prénom ou un nom.".into());
        }
        c.nom = n;
    }
    if let Some(col) = couleur {
        let col = col.trim();
        if !col.is_empty() && !is_color(col) {
            return Err("Couleur invalide (format #rrggbb).".into());
        }
        c.couleur = col.to_string();
    }
    if let Some(k) = cle {
        let k: String = k.chars().filter(|ch| !ch.is_whitespace()).collect();
        if !k.is_empty() && k.chars().count() < 8 {
            return Err("Clé d'équipe trop courte (8 caractères au moins ; utilise « Créer l'équipe » pour en générer une solide).".into());
        }
        c.cle = k.chars().take(80).collect();
        c.source = "manuel".into();           // un choix fait ici (rejoindre, creer, quitter) n'est plus ecrase par 3DLAB
    }
    store::write_atomic(&config_path(dir), &serde_json::to_string_pretty(&c).unwrap_or_default())?;
    Ok(c)
}

/// Cle d'equipe d'Ary derivee du code d'equipe de SHW 3DLAB : meme code = meme equipe, sans rien echanger. Le canal
/// reste distinct de celui de 3DLAB (autre sel, autre sujet), seul le secret est partage.
pub fn key_from_3dlab_code(code: &str) -> String {
    format!("SHW3DLAB-{}", code.trim().to_uppercase())
}

/// Si une equipe est deja en cours dans SHW 3DLAB sur ce PC, Ary prend la meme : prenom, couleur et code. Rien n'est
/// repris tant que l'utilisateur n'a pas fait un choix a la main dans Ary (rejoindre, creer, quitter). Quand 3DLAB
/// change de code, Ary suit. Renvoie la configuration a jour.
pub fn adopt_3dlab(dir: &Path) -> TeamConfig {
    let c = load_config(dir);
    if c.source == "manuel" {
        return c;
    }
    let Some(id) = crate::link3d::identity(dir) else { return c };
    let mut n = c.clone();
    if n.nom.trim().is_empty() {
        n.nom = id.nom.clone();
    }
    if n.couleur.is_empty() && is_color(&id.couleur) {
        n.couleur = id.couleur.clone();
    }
    if id.code.chars().count() >= 4 {
        let k = key_from_3dlab_code(&id.code);
        if n.cle != k {
            n.cle = k;
        }
        n.source = "3dlab".into();
    }
    if n.nom != c.nom || n.couleur != c.couleur || n.cle != c.cle || n.source != c.source {
        if let Ok(_g) = store::lock(dir) {
            let _ = store::write_atomic(&config_path(dir), &serde_json::to_string_pretty(&n).unwrap_or_default());
            engine::log(dir, &format!("[équipe] reprise de l'équipe de SHW 3DLAB ({})", tasks::clip(&n.nom, 40)));
        }
    }
    n
}

/// Nom signe sur les modifications faites depuis l'app.
pub fn me(dir: &Path) -> String {
    let n = load_config(dir).nom;
    if n.trim().is_empty() { "app".into() } else { n }
}

// ------------------------------------------------------------------ empreintes

pub type Digest = BTreeMap<String, (u64, String)>;

pub fn digest(dir: &Path) -> Result<Digest, String> {
    let mut d = Digest::new();
    for t in tasks::load_all(dir)? {
        d.insert(format!("t:{}", t.id), (t.rev, t.by));
    }
    for p in sources::load(dir)?.projects {
        if !p.id.is_empty() {
            d.insert(format!("p:{}", p.id), (p.rev, p.by));
        }
    }
    Ok(d)
}

/// Les elements demandes, prets a partir (rien de local a ce PC).
pub fn export(dir: &Path, keys: &[String]) -> Result<Vec<Value>, String> {
    let all_tasks = tasks::load_all(dir)?;
    let src = sources::load(dir)?;
    let mut out = Vec::new();
    for k in keys.iter().take(500) {
        if let Some(id) = k.strip_prefix("t:") {
            if let Some(t) = all_tasks.iter().find(|t| t.id == id) {
                out.push(json!({ "k": k, "v": t }));
            }
        } else if let Some(id) = k.strip_prefix("p:") {
            if let Some(p) = src.projects.iter().find(|p| p.id == id) {
                let mut p = p.clone();
                p.location = None;
                p.launch = None;
                out.push(json!({ "k": k, "v": p }));
            }
        }
    }
    Ok(out)
}

// ------------------------------------------------------------------ fusion

#[derive(Serialize, Default, Debug, PartialEq)]
pub struct MergeReport {
    pub applied: u32,
    pub skipped: u32,
    pub rejected: u32,
}

fn good_id(id: &str) -> bool {
    !id.is_empty() && id.len() <= 64 && id.chars().all(|c| c.is_ascii_alphanumeric() || c == '-' || c == '_')
}

fn remote_wins(r: (u64, &str), l: (u64, &str)) -> bool {
    r > l
}

fn good_date(d: &str) -> bool {
    chrono::NaiveDate::parse_from_str(d, "%Y-%m-%d").is_ok()
}

fn sanitize_task(t: &mut Task) -> bool {
    if !good_id(&t.id) || !good_date(&t.date) {
        return false;
    }
    t.rev = t.rev.min(MAX_REV);
    t.by = tasks::clip(&t.by, 60);
    t.created_by = tasks::clip(&t.created_by, 60);
    t.title = tasks::clip(&t.title, 200);
    t.note = tasks::clip(&t.note, 4000);
    t.project = tasks::clip(&t.project, 80);
    t.project_id = t.project_id.take().map(|p| tasks::clip(&p, 70)).filter(|p| !p.is_empty());
    t.assignee = tasks::clip(&t.assignee, 60);
    t.time = t.time.take().and_then(|h| settings::hm(&h).map(settings::fmt_hm));
    t.duration_min = t.duration_min.clamp(5, 720);
    t.machine_min = t.machine_min.filter(|m| *m > 0).map(|m| m.min(60 * 24 * 7));
    t.link3d = t.link3d.as_ref().and_then(tasks::clean_link3d);
    t.done_at = t.done_at.take().map(|d| tasks::clip(&d, 25));
    t.created_at = tasks::clip(&t.created_at, 25);
    t.updated_at = tasks::clip(&t.updated_at, 25);
    t.comments.truncate(300);
    for c in &mut t.comments {
        c.id = tasks::clip(&c.id, 40);
        c.ts = tasks::clip(&c.ts, 25);
        c.by = tasks::clip(&c.by, 60);
        c.text = tasks::clip(&c.text, 2000);
    }
    if t.deleted {
        t.title.clear();
        t.note.clear();
        t.comments.clear();
        t.link3d = None;
    }
    true
}

fn union_comments(into: &mut Vec<Comment>, other: &[Comment]) -> bool {
    let mut changed = false;
    for c in other {
        if !into.iter().any(|x| x.key() == c.key()) {
            into.push(c.clone());
            changed = true;
        }
    }
    if changed {
        into.sort_by(|a, b| a.ts.cmp(&b.ts).then(a.key().cmp(&b.key())));
    }
    changed
}

/// true = un changement a ete applique. Quand la fusion des commentaires ajoute quelque chose que l'autre poste
/// n'a pas, la revision monte (signee `me`) : sans cela l'autre poste ne le recevrait jamais.
fn merge_task(all: &mut Vec<Task>, mut r: Task, me: &str) -> bool {
    match all.iter_mut().find(|t| t.id == r.id) {
        None => {
            all.push(r);
            true
        }
        Some(l) => {
            if remote_wins((r.rev, &r.by), (l.rev, &l.by)) {
                if !r.deleted && union_comments(&mut r.comments, &l.comments) {
                    r.rev += 1;
                    r.by = tasks::clip(me, 60);
                }
                *l = r;
                true
            } else if !l.deleted && !r.deleted && (r.rev, &r.by) != (l.rev, &l.by) && union_comments(&mut l.comments, &r.comments) {
                l.rev += 1;
                l.by = tasks::clip(me, 60);
                true
            } else {
                false
            }
        }
    }
}

fn sanitize_project(p: &mut Project) -> bool {
    if !good_id(&p.id) {
        return false;
    }
    p.rev = p.rev.min(MAX_REV);
    p.by = tasks::clip(&p.by, 60);
    p.name = tasks::clip(&p.name, 80);
    p.kind = tasks::clip(&p.kind, 40);
    p.status = tasks::clip(&p.status, 600);
    if !sources::STAGES.contains(&p.stage.as_str()) {
        p.stage = "idee".into();
    }
    p.legacy_active = None;
    p.links = sources::clean_links(&p.links);
    p.measured = p.measured.as_ref().and_then(sources::clean_measured);
    p.updated_at = tasks::clip(&p.updated_at, 25);
    // Jamais acceptes d'un autre poste : ils designent des dossiers et des commandes de CE PC.
    p.location = None;
    p.launch = None;
    true
}

fn merge_project(src: &mut sources::Sources, mut r: Project) -> bool {
    match src.projects.iter_mut().find(|p| p.id == r.id) {
        None => {
            src.projects.push(r);
            true
        }
        Some(l) => {
            if remote_wins((r.rev, &r.by), (l.rev, &l.by)) {
                r.location = l.location.take();
                r.launch = l.launch.take();
                let id = r.id.clone();
                let gone = r.deleted;
                *l = r;
                if gone && src.focus.project_id == id {
                    src.focus.project_id.clear();
                }
                true
            } else {
                false
            }
        }
    }
}

/// Applique des elements recus d'un coequipier (voir `export`). Tout est verifie avant d'ecrire.
pub fn merge(dir: &Path, items: &[Value], from: &str, me: &str) -> Result<MergeReport, String> {
    if items.len() > 2000 {
        return Err("trop d'éléments d'un coup".into());
    }
    let _g = store::lock(dir)?;
    let mut all = tasks::load_all(dir)?;
    let mut src = sources::load(dir)?;
    let mut rep = MergeReport::default();
    let (mut tasks_changed, mut src_changed) = (false, false);
    for it in items {
        let (Some(k), v) = (it["k"].as_str(), &it["v"]) else {
            rep.rejected += 1;
            continue;
        };
        let changed = if let Some(id) = k.strip_prefix("t:") {
            match serde_json::from_value::<Task>(v.clone()) {
                Ok(mut t) => {
                    if t.id == id && sanitize_task(&mut t) {
                        let c = merge_task(&mut all, t, me);
                        tasks_changed |= c;
                        Some(c)
                    } else {
                        None
                    }
                }
                Err(_) => None,
            }
        } else if let Some(id) = k.strip_prefix("p:") {
            match serde_json::from_value::<Project>(v.clone()) {
                Ok(mut p) => {
                    if p.id == id && sanitize_project(&mut p) {
                        let c = merge_project(&mut src, p);
                        src_changed |= c;
                        Some(c)
                    } else {
                        None
                    }
                }
                Err(_) => None,
            }
        } else {
            None
        };
        match changed {
            Some(true) => rep.applied += 1,
            Some(false) => rep.skipped += 1,
            None => rep.rejected += 1,
        }
    }
    if tasks_changed {
        tasks::save_all(dir, all)?;
    }
    if src_changed {
        sources::normalize(&mut src);
        sources::save(dir, &src)?;
    }
    if rep.applied > 0 || rep.rejected > 0 {
        engine::log(dir, &format!("[équipe] reçu de {}: {} appliqué(s), {} déjà à jour, {} refusé(s)", tasks::clip(from, 40), rep.applied, rep.skipped, rep.rejected));
    }
    Ok(rep)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::tasks::TaskInput;

    fn tmp(name: &str) -> PathBuf {
        let d = std::env::temp_dir().join(format!("ary-test-{}-{name}", std::process::id()));
        let _ = fs::remove_dir_all(&d);
        fs::create_dir_all(&d).unwrap();
        d
    }

    /// Un echange complet dans un sens : `to` demande ce que `from` a de plus recent.
    fn sync(from: &Path, to: &Path) -> MergeReport {
        let (a, b) = (digest(from).unwrap(), digest(to).unwrap());
        let keys: Vec<String> = a.iter().filter(|(k, v)| b.get(*k).map(|w| (v.0, v.1.as_str()) > (w.0, w.1.as_str())).unwrap_or(true)).map(|(k, _)| k.clone()).collect();
        let me = if to.to_string_lossy().ends_with("-b") || to.to_string_lossy().ends_with("-pb") { "Hugo" } else { "Steven" };
        merge(to, &export(from, &keys).unwrap(), "test", me).unwrap()
    }

    fn input(title: &str) -> TaskInput {
        TaskInput { title: title.into(), date: "2030-01-02".into(), ..Default::default() }
    }

    #[test]
    fn two_peers_converge_and_deletions_travel() {
        let (a, b) = (tmp("a"), tmp("b"));
        let t = tasks::add(&a, &input("Commander du PLA"), "Steven").unwrap();
        assert_eq!(sync(&a, &b).applied, 1);
        assert_eq!(tasks::load(&b).unwrap().len(), 1);
        // modification concurrente : meme revision, l'auteur departage, les deux postes finissent identiques
        tasks::update(&a, &t.id, &TaskInput { title: "Commander du PLA noir".into(), date: "2030-01-02".into(), ..Default::default() }, "Steven").unwrap();
        tasks::update(&b, &t.id, &TaskInput { title: "Commander du PETG".into(), date: "2030-01-02".into(), ..Default::default() }, "Hugo").unwrap();
        sync(&a, &b);
        sync(&b, &a);
        let (ta, tb) = (tasks::load(&a).unwrap(), tasks::load(&b).unwrap());
        assert_eq!(ta[0].title, tb[0].title);
        assert_eq!(ta[0].rev, tb[0].rev);
        // commentaires concurrents : aucun ne se perd
        tasks::comment(&a, &t.id, "vu côté Steven", "Steven").unwrap();
        tasks::comment(&b, &t.id, "vu côté Hugo", "Hugo").unwrap();
        for _ in 0..2 {
            sync(&a, &b);
            sync(&b, &a);
        }
        let (ta, tb) = (tasks::load(&a).unwrap(), tasks::load(&b).unwrap());
        assert_eq!(ta[0].comments.len(), 2);
        assert_eq!(tb[0].comments.len(), 2);
        // suppression
        tasks::delete(&a, &t.id, "Steven").unwrap();
        sync(&a, &b);
        assert!(tasks::load(&b).unwrap().is_empty());
        // rien de plus a echanger
        assert_eq!(sync(&a, &b).applied, 0);
        assert_eq!(sync(&b, &a).applied, 0);
    }

    #[test]
    fn remote_projects_never_bring_commands_or_folders() {
        let (a, b) = (tmp("pa"), tmp("pb"));
        let i = sources::ProjectInput {
            name: "Boutique".into(),
            stage: "actif".into(),
            location: Some("C:/chez-steven".into()),
            launch_command: Some("calc.exe".into()),
            links: vec![sources::Link { label: "ok".into(), url: "https://exemple.fr".into() }, sources::Link { label: "mauvais".into(), url: "file:///C:/x".into() }],
            ..Default::default()
        };
        let p = sources::add_project(&a, &i, "Steven").unwrap();
        assert!(p.launch.is_some() && p.location.is_some());
        sync(&a, &b);
        let got = sources::load(&b).unwrap();
        let q = got.find(&p.id).expect("projet reçu");
        assert!(q.launch.is_none() && q.location.is_none());
        assert_eq!(q.links.len(), 1);
        // un message forge avec une commande est nettoye
        let mut forged = serde_json::to_value(&p).unwrap();
        forged["rev"] = json!(50);
        forged["launch"] = json!({"command": "del /s /q C:\\", "label": "x"});
        forged["location"] = json!("C:/Windows");
        merge(&b, &[json!({"k": format!("p:{}", p.id), "v": forged})], "forge", "Hugo").unwrap();
        let q = sources::load(&b).unwrap().find(&p.id).cloned().unwrap();
        assert!(q.launch.is_none() && q.location.is_none());
        // et le poste d'origine garde sa commande locale apres un aller-retour
        sync(&b, &a);
        assert!(sources::load(&a).unwrap().find(&p.id).unwrap().launch.is_some());
    }

    #[test]
    fn team_of_3dlab_is_adopted_unless_the_user_chose_otherwise() {
        let d = tmp("adopt");
        let lab = tmp("adopt-3dlab");
        fs::create_dir_all(lab.join("data")).unwrap();
        fs::write(lab.join("shw3dlab.pyw"), "").unwrap();
        fs::write(lab.join("data").join("equipe.json"), r##"{"nom":"Hugo","code":"k4827","couleur":"#2ac67d"}"##).unwrap();
        std::env::set_var("SHW_3DLAB_DIR", &lab);
        // 1. rien de configure dans Ary : il prend l'equipe de 3DLAB (meme code = meme cle des deux cotes)
        let c = adopt_3dlab(&d);
        assert_eq!((c.nom.as_str(), c.source.as_str()), ("Hugo", "3dlab"));
        assert_eq!(c.cle, "SHW3DLAB-K4827");
        assert_eq!(c.cle, key_from_3dlab_code(" k4827 "), "meme code, meme cle, quelle que soit la casse");
        assert_eq!(c.couleur, "#2ac67d");
        assert_eq!(load_config(&d).cle, c.cle, "ecrit sur le disque");
        // 2. 3DLAB change de code : Ary suit
        fs::write(lab.join("data").join("equipe.json"), r##"{"nom":"Hugo","code":"B1234","couleur":"#2ac67d"}"##).unwrap();
        assert_eq!(adopt_3dlab(&d).cle, "SHW3DLAB-B1234");
        // 3. pas de code dans 3DLAB : on ne touche pas a ce qu'Ary a deja
        fs::write(lab.join("data").join("equipe.json"), r##"{"nom":"Hugo","code":""}"##).unwrap();
        assert_eq!(adopt_3dlab(&d).cle, "SHW3DLAB-B1234");
        fs::write(lab.join("data").join("equipe.json"), r##"{"nom":"Hugo","code":"B1234"}"##).unwrap();
        // 4. l'utilisateur quitte l'equipe dans Ary : plus jamais reprise toute seule
        let c = set_config(&d, None, None, Some("")).unwrap();
        assert_eq!((c.cle.as_str(), c.source.as_str()), ("", "manuel"));
        assert_eq!(adopt_3dlab(&d).cle, "");
        // 5. une cle d'equipe propre a Ary n'est jamais ecrasee par celle de 3DLAB
        set_config(&d, None, None, Some("ABCD-EFGH-IJKL-MNOP-QRST")).unwrap();
        assert_eq!(adopt_3dlab(&d).cle, "ABCD-EFGH-IJKL-MNOP-QRST");
        std::env::remove_var("SHW_3DLAB_DIR");
    }

    #[test]
    fn malformed_items_are_refused_not_fatal() {
        let a = tmp("bad");
        let rep = merge(
            &a,
            &[json!({"k": "t:../../x", "v": {"id": "../../x", "date": "2030-01-01"}}), json!({"k": "z:1", "v": {}}), json!({"nope": 1}), json!({"k": "t:ok", "v": {"id": "ok", "date": "pas une date"}})],
            "x",
            "Hugo",
        )
        .unwrap();
        assert_eq!(rep.applied, 0);
        assert_eq!(rep.rejected, 4);
        assert!(tasks::load(&a).unwrap().is_empty());
    }
}
