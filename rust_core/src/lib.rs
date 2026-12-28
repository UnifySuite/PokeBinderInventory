//! Módulo nativo PyO3 `pokebinder_core` para PokeBinderInventory.

mod catalog_ops;
mod catalog_search;
mod etch;
mod foil_mask;
mod img_ops;
mod scanner;

use std::collections::{HashMap, HashSet};

use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyDict};

use catalog_search::CardSearchIndex;

/// Compone la máscara física foil Nivel-1 (360x504 uint8) sin GIL.
#[pyfunction]
#[pyo3(signature = (
    rgba_bytes,
    width,
    height,
    stride,
    profile_key,
    rarity=None,
    especial_type=None,
    stage=None,
    set_id=None,
    use_ai=false
))]
#[allow(clippy::too_many_arguments)]
fn compose_foil_mask_rgba<'py>(
    py: Python<'py>,
    rgba_bytes: &[u8],
    width: usize,
    height: usize,
    stride: usize,
    profile_key: &str,
    rarity: Option<&str>,
    especial_type: Option<&str>,
    stage: Option<&str>,
    set_id: Option<&str>,
    use_ai: bool,
) -> Option<Bound<'py, PyBytes>> {
    let result = py.allow_threads(|| {
        foil_mask::compose_foil_mask_from_rgba(
            rgba_bytes,
            width,
            height,
            stride,
            profile_key,
            rarity,
            especial_type,
            stage,
            set_id,
            use_ai,
        )
    })?;
    Some(PyBytes::new(py, &result))
}

/// Genera el mapa de relieve físico `(nx, ny, ridge)` en `f32` (180x252) sin GIL.
#[pyfunction]
fn compose_etch_normal_map_rgba<'py>(
    py: Python<'py>,
    rgba_bytes: &[u8],
    width: usize,
    height: usize,
    stride: usize,
    profile_key: &str,
) -> Option<(Bound<'py, PyBytes>, Bound<'py, PyBytes>, Bound<'py, PyBytes>)> {
    let (nx, ny, ridge) = py.allow_threads(|| {
        etch::compose_etch_normal_map_from_rgba(rgba_bytes, width, height, stride, profile_key)
    })?;
    Some((
        PyBytes::new(py, &nx),
        PyBytes::new(py, &ny),
        PyBytes::new(py, &ridge),
    ))
}

/// Escanea directorios locales de imágenes clasificándolas por carpeta de idioma vs raíz sin GIL.
#[pyfunction]
fn scan_local_images_fast(
    py: Python<'_>,
    dirs: Vec<String>,
) -> (HashMap<String, HashSet<String>>, HashSet<String>) {
    py.allow_threads(|| scanner::scan_local_images_dirs(&dirs))
}

/// Construye en paralelo el mapa `_image_cache` (`filename_lower`/`rel_lower` -> `full_path`) sin GIL.
#[pyfunction]
fn index_image_cache_fast(py: Python<'_>, dirs: Vec<String>) -> HashMap<String, String> {
    py.allow_threads(|| scanner::index_image_cache_dirs(&dirs))
}

/// Identifica IDs duplicados por alias TCGdex/PokemonTCG en paralelo sin GIL.
#[pyfunction]
#[allow(clippy::type_complexity)]
fn compute_shadowed_alias_ids_fast(
    py: Python<'_>,
    rows: Vec<(i64, Option<String>, Option<String>, Option<String>, Option<String>)>,
    set_map: HashMap<String, String>,
) -> HashSet<i64> {
    py.allow_threads(|| catalog_ops::compute_shadowed_alias_ids(&rows, &set_map))
}

/// Expande variantes de cartas filtrando `shadowed_ids` sin GIL preservando el orden.
#[pyfunction]
#[allow(clippy::type_complexity)]
fn expand_variants_fast(
    py: Python<'_>,
    rows: Vec<(
        i64,
        Option<String>,
        Option<String>,
        Option<String>,
        Option<String>,
        Option<String>,
    )>,
    shadowed_ids: HashSet<i64>,
) -> Vec<(i64, String)> {
    py.allow_threads(|| catalog_ops::expand_variants_batch(&rows, &shadowed_ids))
}

/// Retorna metadatos del motor nativo activo.
#[pyfunction]
fn backend_info(py: Python<'_>) -> PyResult<Bound<'_, PyDict>> {
    let d = PyDict::new(py);
    d.set_item("name", "pokebinder_core")?;
    d.set_item("version", env!("CARGO_PKG_VERSION"))?;
    d.set_item("engine", "rust_pyo3_rayon")?;
    d.set_item("threads", rayon::current_num_threads())?;
    Ok(d)
}

#[pymodule]
fn pokebinder_core(m: &Bound<'_, PyModule>) -> PyResult<()> {
    m.add_function(wrap_pyfunction!(compose_foil_mask_rgba, m)?)?;
    m.add_function(wrap_pyfunction!(compose_etch_normal_map_rgba, m)?)?;
    m.add_function(wrap_pyfunction!(scan_local_images_fast, m)?)?;
    m.add_function(wrap_pyfunction!(index_image_cache_fast, m)?)?;
    m.add_function(wrap_pyfunction!(compute_shadowed_alias_ids_fast, m)?)?;
    m.add_function(wrap_pyfunction!(expand_variants_fast, m)?)?;
    m.add_function(wrap_pyfunction!(backend_info, m)?)?;
    m.add_class::<CardSearchIndex>()?;
    Ok(())
}
