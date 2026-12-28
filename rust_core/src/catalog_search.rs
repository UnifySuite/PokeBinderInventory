//! Índice en memoria de cartas en Rust con filtrado paralelo multi-hilo vía Rayon.

use pyo3::prelude::*;
use rayon::prelude::*;

use crate::img_ops::normalize_simple;

struct CardRecord {
    id_api: String,
    idioma: String,
    nombre_norm: String,
    type_norm: String,
    rarity_norm: String,
    set_id_norm: String,
    stage_norm: String,
    especial_norm: String,
    trainer_norm: String,
    tag_norm: String,
    generacion_norm: String,
    number_norm: String,
}

/// Índice compacto en RAM para filtrar decenas de miles de cartas en < 1 ms sin bloquear el GIL.
#[pyclass]
pub struct CardSearchIndex {
    records: Vec<CardRecord>,
}

#[pymethods]
impl CardSearchIndex {
    #[new]
    pub fn new() -> Self {
        Self {
            records: Vec::new(),
        }
    }

    /// Carga/reemplaza registros en lote: tuplas de 12 strings opcionales
    /// `(id_api, idioma, nombre, type, rarity, set_id, stage, especial_type, trainer, tag, generacion, number)`.
    #[allow(clippy::type_complexity)]
    pub fn load_records(
        &mut self,
        rows: Vec<(
            String,
            Option<String>,
            Option<String>,
            Option<String>,
            Option<String>,
            Option<String>,
            Option<String>,
            Option<String>,
            Option<String>,
            Option<String>,
            Option<String>,
            Option<String>,
        )>,
    ) -> usize {
        self.records = rows
            .into_par_iter()
            .map(
                |(id_api, idioma, nombre, ctype, rarity, set_id, stage, especial, trainer, tag, generacion, number)| {
                    CardRecord {
                        id_api,
                        idioma: normalize_simple(idioma.as_deref()),
                        nombre_norm: normalize_simple(nombre.as_deref()),
                        type_norm: normalize_simple(ctype.as_deref()),
                        rarity_norm: normalize_simple(rarity.as_deref()),
                        set_id_norm: normalize_simple(set_id.as_deref()),
                        stage_norm: normalize_simple(stage.as_deref()),
                        especial_norm: normalize_simple(especial.as_deref()),
                        trainer_norm: normalize_simple(trainer.as_deref()),
                        tag_norm: normalize_simple(tag.as_deref()),
                        generacion_norm: normalize_simple(generacion.as_deref()),
                        number_norm: normalize_simple(number.as_deref()),
                    }
                },
            )
            .collect();
        self.records.len()
    }

    pub fn len(&self) -> usize {
        self.records.len()
    }

    /// Filtra el catálogo en paralelo sin GIL y retorna los índices coincidentes `(id_api, idioma)`.
    #[pyo3(signature = (
        query=None,
        idioma=None,
        card_type=None,
        rarity=None,
        set_id=None,
        stage=None,
        especial_type=None,
        trainer=None,
        tag=None,
        generacion=None,
        limit=None
    ))]
    #[allow(clippy::too_many_arguments)]
    pub fn search(
        &self,
        py: Python<'_>,
        query: Option<&str>,
        idioma: Option<&str>,
        card_type: Option<&str>,
        rarity: Option<&str>,
        set_id: Option<&str>,
        stage: Option<&str>,
        especial_type: Option<&str>,
        trainer: Option<&str>,
        tag: Option<&str>,
        generacion: Option<&str>,
        limit: Option<usize>,
    ) -> Vec<(String, String)> {
        let q_norm = normalize_simple(query);
        let q_tokens: Vec<&str> = q_norm.split_whitespace().collect();
        let f_lang = normalize_simple(idioma);
        let f_type = normalize_simple(card_type);
        let f_rarity = normalize_simple(rarity);
        let f_set = normalize_simple(set_id);
        let f_stage = normalize_simple(stage);
        let f_esp = normalize_simple(especial_type);
        let f_trainer = normalize_simple(trainer);
        let f_tag = normalize_simple(tag);
        let f_gen = normalize_simple(generacion);

        py.allow_threads(|| {
            let mut matches: Vec<(String, String)> = self
                .records
                .par_iter()
                .filter(|r| {
                    if !f_lang.is_empty() && r.idioma != f_lang {
                        return false;
                    }
                    if !f_type.is_empty() && !r.type_norm.contains(&f_type) {
                        return false;
                    }
                    if !f_rarity.is_empty() && r.rarity_norm != f_rarity {
                        return false;
                    }
                    if !f_set.is_empty() && r.set_id_norm != f_set {
                        return false;
                    }
                    if !f_stage.is_empty() && r.stage_norm != f_stage {
                        return false;
                    }
                    if !f_esp.is_empty() && r.especial_norm != f_esp {
                        return false;
                    }
                    if !f_trainer.is_empty() && r.trainer_norm != f_trainer {
                        return false;
                    }
                    if !f_tag.is_empty() && !r.tag_norm.contains(&f_tag) {
                        return false;
                    }
                    if !f_gen.is_empty() && r.generacion_norm != f_gen {
                        return false;
                    }
                    if !q_tokens.is_empty() {
                        for tok in &q_tokens {
                            if !r.nombre_norm.contains(tok)
                                && !r.id_api.to_ascii_lowercase().contains(tok)
                                && !r.number_norm.contains(tok)
                                && !r.set_id_norm.contains(tok)
                            {
                                return false;
                            }
                        }
                    }
                    true
                })
                .map(|r| (r.id_api.clone(), r.idioma.clone()))
                .collect();

            if let Some(lim) = limit {
                matches.truncate(lim);
            }
            matches
        })
    }
}
