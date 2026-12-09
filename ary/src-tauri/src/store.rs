//! Acces disque partage entre l'app et le serveur MCP : un verrou fichier autour de chaque
//! lecture-modification-ecriture, et des ecritures atomiques (jamais de fichier a moitie ecrit).
//! Le verrou n'est pas reentrant : seules les operations publiques le prennent.
use std::fs::{self, File, OpenOptions};
use std::path::Path;
use std::time::Duration;

pub struct DataLock(#[allow(dead_code)] File);

pub fn lock(dir: &Path) -> Result<DataLock, String> {
    fs::create_dir_all(dir).map_err(|e| format!("dossier de données : {e}"))?;
    let f = OpenOptions::new()
        .create(true)
        .read(true)
        .write(true)
        .truncate(false)
        .open(dir.join(".verrou"))
        .map_err(|e| format!("verrou : {e}"))?;
    f.lock().map_err(|e| format!("verrou : {e}"))?;
    Ok(DataLock(f))
}

pub fn write_atomic(path: &Path, content: &str) -> Result<(), String> {
    if let Some(parent) = path.parent() {
        fs::create_dir_all(parent).map_err(|e| e.to_string())?;
    }
    let tmp = path.with_extension(format!("tmp{}", std::process::id()));
    fs::write(&tmp, content).map_err(|e| format!("écriture de {} : {e}", tmp.display()))?;
    let mut last = String::new();
    // Un lecteur ou un antivirus peut tenir le fichier un instant : on insiste.
    for _ in 0..40 {
        match fs::rename(&tmp, path) {
            Ok(()) => return Ok(()),
            Err(e) => last = e.to_string(),
        }
        std::thread::sleep(Duration::from_millis(50));
    }
    let _ = fs::remove_file(&tmp);
    Err(format!("écriture de {} : {last}", path.display()))
}
