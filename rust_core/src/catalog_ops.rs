//! Operaciones nativas de alto rendimiento para el catálogo de Galería:
//! - Deduplicación de alias TCGdex/PokemonTCG (`compute_shadowed_alias_ids_fast`)
//! - Expansión masiva de variantes por carta (`expand_variants_fast`)

use std::collections::{HashMap, HashSet};

use rayon::prelude::*;

/// Convierte IDs estilo TCGdex (ej. `sv03.5-001`, `swsh9.5tg-TG14`) a formato pokemontcg.io/Scrydex.
fn tcgdex_to_pokemontcg_id(id_api: &str, set_map: &HashMap<String, String>) -> String {
    let Some((set_part, num_part)) = id_api.split_once('-') else {
        return id_api.to_string();
    };
    let s_raw = set_part.to_ascii_lowercase();
    let s = if let Some(mapped) = set_map.get(&s_raw) {
        mapped.clone()
    } else {
        // Equivalente exacto a re.sub(r"^([a-z]+)0+(\d)", r"\1\2", s_raw).replace(".", "pt")
        let bytes = s_raw.as_bytes();
        let mut i = 0;
        while i < bytes.len() && bytes[i].is_ascii_lowercase() {
            i += 1;
        }
        let mut stripped = String::with_capacity(s_raw.len() + 2);
        if i > 0 {
            let mut z = i;
            while z < bytes.len() && bytes[z] == b'0' {
                z += 1;
            }
            if z > i && z < bytes.len() && bytes[z].is_ascii_digit() {
                stripped.push_str(&s_raw[..i]);
                stripped.push_str(&s_raw[z..]);
            } else {
                stripped.push_str(&s_raw);
            }
        } else {
            stripped.push_str(&s_raw);
        }
        if stripped.contains('.') {
            stripped.replace('.', "pt")
        } else {
            stripped
        }
    };

    let n = if !num_part.is_empty() && num_part.bytes().all(|b| b.is_ascii_digit()) {
        let trimmed = num_part.trim_start_matches('0');
        if trimmed.is_empty() {
            "0"
        } else {
            trimmed
        }
    } else if num_part.is_empty() {
        "0"
    } else {
        num_part
    };

    let mut out = String::with_capacity(s.len() + 1 + n.len());
    out.push_str(&s);
    out.push('-');
    out.push_str(n);
    out
}

/// Identifica IDs duplicados por alias (ej. `sv08.5-040` vs `sv8pt5-40`) en paralelo sin GIL.
#[allow(clippy::type_complexity)]
pub fn compute_shadowed_alias_ids(
    rows: &[(i64, Option<String>, Option<String>, Option<String>, Option<String>)],
    set_map: &HashMap<String, String>,
) -> HashSet<i64> {
    // Calcular claves y puntajes en paralelo
    let scored: Vec<(String, String, i32, i64)> = rows
        .par_iter()
        .filter_map(|(rid, cid_opt, lang_opt, rar_opt, img_opt)| {
            let cid = cid_opt.as_deref()?;
            if cid.is_empty() {
                return None;
            }
            let canon = tcgdex_to_pokemontcg_id(cid, set_map).to_ascii_lowercase();
            let mut score = 0i32;
            if let Some(rar) = rar_opt.as_deref() {
                if !rar.is_empty() && rar != "Desconocida" && rar != "Desconocido" {
                    score += 4;
                }
            }
            if let Some(img) = img_opt.as_deref() {
                if !img.is_empty() {
                    score += 2;
                }
            }
            if cid.eq_ignore_ascii_case(&canon) {
                score += 1;
            }
            let lang = lang_opt
                .as_deref()
                .filter(|s| !s.is_empty())
                .unwrap_or("en")
                .to_ascii_lowercase();
            Some((lang, canon, score, *rid))
        })
        .collect();

    let mut groups: HashMap<(String, String), Vec<(i32, i64)>> = HashMap::with_capacity(scored.len());
    for (lang, canon, score, rid) in scored {
        groups.entry((lang, canon)).or_default().push((score, rid));
    }

    let mut shadowed = HashSet::new();
    for entries in groups.values_mut() {
        if entries.len() > 1 {
            entries.sort_unstable_by(|a, b| b.0.cmp(&a.0).then_with(|| a.1.cmp(&b.1)));
            for &(_, dup_rid) in &entries[1..] {
                shadowed.insert(dup_rid);
            }
        }
    }
    shadowed
}

fn normalize_lang_fast(lang: Option<&str>) -> String {
    let Some(raw) = lang else {
        return "es".to_string();
    };
    let clean = raw.trim().to_ascii_lowercase();
    if clean.is_empty() {
        return "es".to_string();
    }
    match clean.as_str() {
        "es" | "español" | "espanol" | "spanish" => "es".to_string(),
        "en" | "inglés" | "ingles" | "english" => "en".to_string(),
        "ja" | "japonés" | "japones" | "japanese" => "ja".to_string(),
        "fr" | "francés" | "frances" | "french" => "fr".to_string(),
        "pt" | "portugués" | "portugues" | "portuguese" => "pt".to_string(),
        "zh" | "chino" | "chinese" | "zh-tw" | "tw" => "zh".to_string(),
        "zh-cn" | "zh_cn" | "cn" | "scn" | "chs" | "zh-hans" => "zh-cn".to_string(),
        other => other.chars().take(2).collect(),
    }
}

fn infer_fallback_variants_rust(
    rarity: Option<&str>,
    especial_type: Option<&str>,
    idioma: Option<&str>,
    set_id: Option<&str>,
) -> &'static [&'static str] {
    let r = rarity.unwrap_or("").trim().to_ascii_lowercase();
    let esp = especial_type.unwrap_or("").trim();
    let lang = normalize_lang_fast(idioma);
    let sid = set_id.unwrap_or("").trim();

    let is_pocket = matches!(
        sid,
        "A1" | "A1a" | "A2" | "A2a" | "A2b" | "A3" | "A3a" | "A3b" | "A4" | "A4a" | "A4b"
            | "B1" | "B1a" | "B2" | "B2a" | "B2b" | "C1" | "C2" | "P-A" | "P-B" | "P-C"
    );

    if lang == "zh-cn" || is_pocket {
        if [
            "illustration", "ultra", "hyper", "rainbow", "secret", "shiny ultra", "sar", "ur", "hr",
        ]
        .iter()
        .any(|k| r.contains(k))
        {
            return &["Full Art"];
        }
        if [
            "double rare", "holo", "vmax", "vstar", "gx", "ex", "★", "promo", "shiny", "radiant", "amazing", "ace",
        ]
        .iter()
        .any(|k| r.contains(k))
        {
            return &["Holográfica"];
        }
        if !esp.is_empty() && !matches!(esp, "Normal" | "Ninguno" | "Desconocido") {
            return &["Holográfica"];
        }
        return &["Normal"];
    }

    if [
        "illustration rare", "special illustration", "ultra rare", "rare ultra",
        "hyper rare", "rare rainbow", "rare secret", "shiny ultra", "trainer gallery",
        "galarian gallery", "character rare",
    ]
    .iter()
    .any(|k| r.contains(k))
    {
        return &["Full Art"];
    }

    let has_special = !esp.is_empty() && !matches!(esp, "Normal" | "Ninguno" | "Desconocido");
    if has_special
        || [
            "double rare", "holo ex", "holo gx", "holo v", "vmax", "vstar",
            "radiant", "amazing", "ace spec", "prism", "shiny", "promo", "break", "legend", "lv.x",
        ]
        .iter()
        .any(|k| r.contains(k))
    {
        return &["Holográfica"];
    }

    if lang == "ja" || lang == "zh" {
        if r.contains("holo") || r == "rare" {
            return &["Holográfica"];
        }
        return &["Normal"];
    }

    if r.contains("holo") {
        return &["Holográfica", "Holográfica Reverse"];
    }
    if matches!(r.as_str(), "common" | "uncommon" | "rare") {
        let sid_l = sid.to_ascii_lowercase();
        if r == "rare"
            && (sid_l.starts_with("sv")
                || sid_l.starts_with("me")
                || sid_l.starts_with("zsv")
                || sid_l.starts_with("rsv"))
        {
            return &["Holográfica", "Holográfica Reverse"];
        }
        return &["Normal", "Holográfica Reverse"];
    }

    &["Normal"]
}

/// Expande masivamente `(id, variantes_disponibles, rarity, especial_type, idioma, set_id)`
/// filtrando `shadowed_ids` y preservando exactamente el orden de entrada.
#[allow(clippy::type_complexity)]
pub fn expand_variants_batch(
    rows: &[(
        i64,
        Option<String>,
        Option<String>,
        Option<String>,
        Option<String>,
        Option<String>,
    )],
    shadowed_ids: &HashSet<i64>,
) -> Vec<(i64, String)> {
    let mut out = Vec::with_capacity(rows.len() + rows.len() / 2);
    for (rid, v_raw_opt, rar_opt, esp_opt, lang_opt, sid_opt) in rows {
        if shadowed_ids.contains(rid) {
            continue;
        }
        if let Some(v_raw) = v_raw_opt.as_deref() {
            let trimmed = v_raw.trim();
            if !trimmed.is_empty() && !trimmed.eq_ignore_ascii_case("normal,reverse,holo") {
                for tok in trimmed.split(',') {
                    let tc = tok.trim();
                    if !tc.is_empty() {
                        out.push((*rid, tc.to_string()));
                    }
                }
                continue;
            }
        }
        for &v in infer_fallback_variants_rust(
            rar_opt.as_deref(),
            esp_opt.as_deref(),
            lang_opt.as_deref(),
            sid_opt.as_deref(),
        ) {
            out.push((*rid, v.to_string()));
        }
    }
    out
}
