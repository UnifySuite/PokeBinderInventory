//! Escáner nativo paralelo (`std::fs` + `rayon`, cero dependencias externas) para imágenes locales por idioma.

use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::{Path, PathBuf};
use rayon::prelude::*;

fn has_valid_image_ext(name_lower: &str) -> bool {
    name_lower.ends_with(".webp")
        || name_lower.ends_with(".png")
        || name_lower.ends_with(".jpg")
        || name_lower.ends_with(".jpeg")
}

fn collect_files_recursive(dir: &Path, out: &mut HashSet<String>) {
    let Ok(entries) = fs::read_dir(dir) else {
        return;
    };
    for entry in entries.flatten() {
        let Ok(ft) = entry.file_type() else {
            continue;
        };
        if ft.is_dir() {
            collect_files_recursive(&entry.path(), out);
        } else if ft.is_file() {
            if let Some(fname) = entry.file_name().to_str() {
                let fl = fname.to_ascii_lowercase();
                if has_valid_image_ext(&fl) {
                    out.insert(fl);
                }
            }
        }
    }
}

/// Escanea una lista de directorios base en paralelo por subcarpeta de idioma.
pub fn scan_local_images_dirs(dirs: &[String]) -> (HashMap<String, HashSet<String>>, HashSet<String>) {
    let mut files_by_lang: HashMap<String, HashSet<String>> = HashMap::new();
    let mut root_files: HashSet<String> = HashSet::new();
    let mut lang_subdirs: Vec<(String, PathBuf)> = Vec::new();

    for dir in dirs {
        if dir.is_empty() {
            continue;
        }
        let base_path = Path::new(dir);
        let Ok(entries) = fs::read_dir(base_path) else {
            continue;
        };
        for entry in entries.flatten() {
            let Ok(ft) = entry.file_type() else {
                continue;
            };
            if ft.is_dir() {
                let lang = entry.file_name().to_string_lossy().to_ascii_lowercase();
                if !lang.is_empty() && lang != "." {
                    lang_subdirs.push((lang, entry.path()));
                }
            } else if ft.is_file() {
                if let Some(fname) = entry.file_name().to_str() {
                    let fl = fname.to_ascii_lowercase();
                    if has_valid_image_ext(&fl) {
                        root_files.insert(fl);
                    }
                }
            }
        }
    }

    // Escanear todas las subcarpetas de idioma (en, es, ja, fr, pt, zh, zh-cn...) en paralelo
    let scanned: Vec<(String, HashSet<String>)> = lang_subdirs
        .into_par_iter()
        .map(|(lang, path)| {
            let mut set = HashSet::new();
            collect_files_recursive(&path, &mut set);
            (lang, set)
        })
        .collect();

    for (lang, set) in scanned {
        files_by_lang.entry(lang).or_default().extend(set);
    }

    (files_by_lang, root_files)
}

fn collect_cache_entries_recursive(
    base: &Path,
    dir: &Path,
    out: &mut Vec<(String, String, String)>,
) {
    let Ok(entries) = fs::read_dir(dir) else {
        return;
    };
    for entry in entries.flatten() {
        let Ok(ft) = entry.file_type() else {
            continue;
        };
        let path = entry.path();
        if ft.is_dir() {
            collect_cache_entries_recursive(base, &path, out);
        } else if ft.is_file() {
            let fname_os = entry.file_name();
            let Some(fname) = fname_os.to_str() else {
                continue;
            };
            let f_lower = fname.to_ascii_lowercase();
            let full_str = path.to_string_lossy().into_owned();
            let rel_str = path
                .strip_prefix(base)
                .ok()
                .map(|r| r.to_string_lossy().replace('\\', "/").to_ascii_lowercase())
                .unwrap_or_else(|| f_lower.clone());
            out.push((f_lower, rel_str, full_str));
        }
    }
}

/// Construye en paralelo el diccionario `_image_cache` (`filename_lower -> full_path` y `rel_lower -> full_path`)
/// respetando el orden de prioridad de `dirs` (igual a `getImgs._init_cache`).
pub fn index_image_cache_dirs(dirs: &[String]) -> HashMap<String, String> {
    let mut cache: HashMap<String, String> = HashMap::new();

    for dir in dirs {
        if dir.is_empty() {
            continue;
        }
        let base_path = Path::new(dir);
        let Ok(entries) = fs::read_dir(base_path) else {
            continue;
        };

        let mut subdirs: Vec<PathBuf> = Vec::new();
        let mut root_items: Vec<(String, String, String)> = Vec::new();

        for entry in entries.flatten() {
            let Ok(ft) = entry.file_type() else {
                continue;
            };
            let path = entry.path();
            if ft.is_dir() {
                subdirs.push(path);
            } else if ft.is_file() {
                if let Some(fname) = entry.file_name().to_str() {
                    let f_lower = fname.to_ascii_lowercase();
                    let full_str = path.to_string_lossy().into_owned();
                    root_items.push((f_lower.clone(), f_lower, full_str));
                }
            }
        }

        for (f_lower, rel_lower, full_path) in root_items {
            cache.insert(f_lower, full_path.clone());
            cache.insert(rel_lower, full_path);
        }

        let base_owned = base_path.to_path_buf();
        let subdir_batches: Vec<Vec<(String, String, String)>> = subdirs
            .into_par_iter()
            .map(|sd| {
                let mut local = Vec::new();
                collect_cache_entries_recursive(&base_owned, &sd, &mut local);
                local
            })
            .collect();

        for batch in subdir_batches {
            for (f_lower, rel_lower, full_path) in batch {
                cache.insert(f_lower, full_path.clone());
                cache.insert(rel_lower, full_path);
            }
        }
    }

    cache
}
