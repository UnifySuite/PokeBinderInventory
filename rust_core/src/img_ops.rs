//! Utilidades comunes de imagen (downsampling RGBA8888, filtros gaussianos, morfología y espacio de color).

use rayon::prelude::*;

pub const CANONICAL_W: usize = 360;
pub const CANONICAL_H: usize = 504;
pub const ETCH_W: usize = 180;
pub const ETCH_H: usize = 252;

/// Re-escala un buffer RGBA8888 (respetando `stride`) a RGB8 contiguo (`dst_w x dst_h x 3`) usando
/// promediado por área (INTER_AREA) cuando reduce o bilineal cuando amplía.
pub fn rgba_to_rgb_resized(
    rgba: &[u8],
    src_w: usize,
    src_h: usize,
    stride: usize,
    dst_w: usize,
    dst_h: usize,
) -> Option<Vec<u8>> {
    if src_w == 0 || src_h == 0 || dst_w == 0 || dst_h == 0 || stride < src_w * 4 {
        return None;
    }
    if rgba.len() < src_h * stride {
        return None;
    }

    let mut out = vec![0u8; dst_w * dst_h * 3];

    if src_w == dst_w && src_h == dst_h {
        out.par_chunks_exact_mut(dst_w * 3)
            .enumerate()
            .for_each(|(y, dst_row)| {
                let row_off = y * stride;
                for x in 0..dst_w {
                    let s = row_off + x * 4;
                    let d = x * 3;
                    dst_row[d] = rgba[s];
                    dst_row[d + 1] = rgba[s + 1];
                    dst_row[d + 2] = rgba[s + 2];
                }
            });
        return Some(out);
    }

    let scale_x = src_w as f32 / dst_w as f32;
    let scale_y = src_h as f32 / dst_h as f32;

    if scale_x >= 1.0 && scale_y >= 1.0 {
        // Area box averaging (equivalente rápido a cv2.INTER_AREA)
        out.par_chunks_exact_mut(dst_w * 3)
            .enumerate()
            .for_each(|(dy, dst_row)| {
                let sy0 = (dy as f32 * scale_y).floor() as usize;
                let sy1 = (((dy + 1) as f32 * scale_y).ceil() as usize).min(src_h).max(sy0 + 1);
                for dx in 0..dst_w {
                    let sx0 = (dx as f32 * scale_x).floor() as usize;
                    let sx1 = (((dx + 1) as f32 * scale_x).ceil() as usize).min(src_w).max(sx0 + 1);
                    let mut r_acc = 0u32;
                    let mut g_acc = 0u32;
                    let mut b_acc = 0u32;
                    let mut cnt = 0u32;
                    for sy in sy0..sy1 {
                        let row_off = sy * stride;
                        for sx in sx0..sx1 {
                            let s = row_off + sx * 4;
                            r_acc += rgba[s] as u32;
                            g_acc += rgba[s + 1] as u32;
                            b_acc += rgba[s + 2] as u32;
                            cnt += 1;
                        }
                    }
                    let d = dx * 3;
                    let half = cnt / 2;
                    dst_row[d] = ((r_acc + half) / cnt) as u8;
                    dst_row[d + 1] = ((g_acc + half) / cnt) as u8;
                    dst_row[d + 2] = ((b_acc + half) / cnt) as u8;
                }
            });
    } else {
        // Interpolación bilineal
        out.par_chunks_exact_mut(dst_w * 3)
            .enumerate()
            .for_each(|(dy, dst_row)| {
                let fy = ((dy as f32 + 0.5) * scale_y - 0.5).clamp(0.0, (src_h - 1) as f32);
                let y0 = fy.floor() as usize;
                let y1 = (y0 + 1).min(src_h - 1);
                let wy = fy - y0 as f32;
                let wy0 = 1.0 - wy;
                let off0 = y0 * stride;
                let off1 = y1 * stride;
                for dx in 0..dst_w {
                    let fx = ((dx as f32 + 0.5) * scale_x - 0.5).clamp(0.0, (src_w - 1) as f32);
                    let x0 = fx.floor() as usize;
                    let x1 = (x0 + 1).min(src_w - 1);
                    let wx = fx - x0 as f32;
                    let wx0 = 1.0 - wx;
                    let s00 = off0 + x0 * 4;
                    let s10 = off0 + x1 * 4;
                    let s01 = off1 + x0 * 4;
                    let s11 = off1 + x1 * 4;
                    let d = dx * 3;
                    for c in 0..3 {
                        let top = rgba[s00 + c] as f32 * wx0 + rgba[s10 + c] as f32 * wx;
                        let bot = rgba[s01 + c] as f32 * wx0 + rgba[s11 + c] as f32 * wx;
                        dst_row[d + c] = (top * wy0 + bot * wy).round().clamp(0.0, 255.0) as u8;
                    }
                }
            });
    }

    Some(out)
}

/// Convierte RGB8 a escala de grises f32 (pesos BT.601 estándar de OpenCV).
pub fn rgb_to_gray_f32(rgb: &[u8], w: usize, h: usize) -> Vec<f32> {
    let mut gray = vec![0.0f32; w * h];
    gray.par_chunks_exact_mut(w)
        .enumerate()
        .for_each(|(y, row)| {
            let off = y * w * 3;
            for x in 0..w {
                let p = off + x * 3;
                row[x] = 0.299 * rgb[p] as f32 + 0.587 * rgb[p + 1] as f32 + 0.114 * rgb[p + 2] as f32;
            }
        });
    gray
}

/// Convierte RGB8 a escala de grises u8.
pub fn rgb_to_gray_u8(rgb: &[u8], w: usize, h: usize) -> Vec<u8> {
    let mut gray = vec![0u8; w * h];
    for i in 0..(w * h) {
        let p = i * 3;
        let v = (77u32 * rgb[p] as u32 + 150u32 * rgb[p + 1] as u32 + 29u32 * rgb[p + 2] as u32 + 128) >> 8;
        gray[i] = v as u8;
    }
    gray
}

/// Desenfoque gaussiano separable 1D sobre buffer f32 (reflejo en bordes).
pub fn gaussian_blur_f32(src: &[f32], w: usize, h: usize, radius: usize, sigma: f32) -> Vec<f32> {
    if radius == 0 || w == 0 || h == 0 {
        return src.to_vec();
    }
    let ksize = radius * 2 + 1;
    let mut kernel = vec![0.0f32; ksize];
    let inv_2s2 = 1.0 / (2.0 * sigma * sigma);
    let mut sum = 0.0f32;
    for i in 0..ksize {
        let d = i as f32 - radius as f32;
        let v = (-d * d * inv_2s2).exp();
        kernel[i] = v;
        sum += v;
    }
    for k in &mut kernel {
        *k /= sum;
    }

    let mut tmp = vec![0.0f32; w * h];
    let wi = w as isize;
    let hi = h as isize;
    let ri = radius as isize;

    // Pasada horizontal
    tmp.par_chunks_exact_mut(w)
        .enumerate()
        .for_each(|(y, dst_row)| {
            let src_row = &src[y * w..(y + 1) * w];
            for x in 0..w {
                let mut acc = 0.0f32;
                for k in -ri..=ri {
                    let xx = (x as isize + k).clamp(0, wi - 1) as usize;
                    acc += src_row[xx] * kernel[(k + ri) as usize];
                }
                dst_row[x] = acc;
            }
        });

    // Pasada vertical
    let mut out = vec![0.0f32; w * h];
    out.par_chunks_exact_mut(w)
        .enumerate()
        .for_each(|(y, dst_row)| {
            for x in 0..w {
                let mut acc = 0.0f32;
                for k in -ri..=ri {
                    let yy = (y as isize + k).clamp(0, hi - 1) as usize;
                    acc += tmp[yy * w + x] * kernel[(k + ri) as usize];
                }
                dst_row[x] = acc;
            }
        });

    out
}

/// Convierte un píxel RGB8 a CIE L*a*b* en la misma escala de OpenCV (`L: 0..255, a: 0..255, b: 0..255`).
#[inline]
pub fn rgb_to_cv_lab(r: u8, g: u8, b: u8) -> [f32; 3] {
    #[inline]
    fn inv_gamma(c: u8) -> f32 {
        let v = c as f32 / 255.0;
        if v > 0.04045 {
            ((v + 0.055) / 1.055).powf(2.4)
        } else {
            v / 12.92
        }
    }
    #[inline]
    fn f_lab(t: f32) -> f32 {
        if t > 0.008856 {
            t.cbrt()
        } else {
            7.787 * t + 16.0 / 116.0
        }
    }

    let rl = inv_gamma(r);
    let gl = inv_gamma(g);
    let bl = inv_gamma(b);

    // sRGB D65 -> XYZ normalizado por blanco D65 (0.950456, 1.0, 1.088754)
    let x = (0.412453 * rl + 0.357580 * gl + 0.180423 * bl) / 0.950456;
    let y = 0.212671 * rl + 0.715160 * gl + 0.072169 * bl;
    let z = (0.019334 * rl + 0.119193 * gl + 0.950227 * bl) / 1.088754;

    let fx = f_lab(x);
    let fy = f_lab(y);
    let fz = f_lab(z);

    let l = (116.0 * fy - 16.0).clamp(0.0, 100.0) * 2.55;
    let a = (500.0 * (fx - fy) + 128.0).clamp(0.0, 255.0);
    let b_ch = (200.0 * (fy - fz) + 128.0).clamp(0.0, 255.0);
    [l, a, b_ch]
}

/// Calcula mediana de un slice de f32 (clonando localmente).
pub fn median_f32(values: &[f32]) -> f32 {
    if values.is_empty() {
        return 0.0;
    }
    let mut v = values.to_vec();
    v.sort_by(|a, b| a.total_cmp(b));
    let mid = v.len() / 2;
    if v.len() % 2 == 1 {
        v[mid]
    } else {
        0.5 * (v[mid - 1] + v[mid])
    }
}

/// Percentil lineal (0..100) de un slice de f32.
pub fn percentile_f32(values: &[f32], p: f32) -> f32 {
    if values.is_empty() {
        return 0.0;
    }
    let mut v = values.to_vec();
    v.sort_by(|a, b| a.total_cmp(b));
    let pos = (p.clamp(0.0, 100.0) / 100.0) * (v.len() - 1) as f32;
    let lo = pos.floor() as usize;
    let hi = pos.ceil() as usize;
    if lo == hi {
        v[lo]
    } else {
        let frac = pos - lo as f32;
        v[lo] * (1.0 - frac) + v[hi] * frac
    }
}

/// Normaliza texto ASCII/latino básico a minúsculas y sin espacios sobrantes.
pub fn normalize_simple(value: Option<&str>) -> String {
    let Some(raw) = value else {
        return String::new();
    };
    let mut out = String::with_capacity(raw.len());
    let mut prev_space = true;
    for ch in raw.trim().chars() {
        let mapped = match ch {
            'á' | 'à' | 'ä' | 'â' | 'Á' | 'À' | 'Ä' | 'Â' => 'a',
            'é' | 'è' | 'ë' | 'ê' | 'É' | 'È' | 'Ë' | 'Ê' => 'e',
            'í' | 'ì' | 'ï' | 'î' | 'Í' | 'Ì' | 'Ï' | 'Î' => 'i',
            'ó' | 'ò' | 'ö' | 'ô' | 'Ó' | 'Ò' | 'Ö' | 'Ô' => 'o',
            'ú' | 'ù' | 'ü' | 'û' | 'Ú' | 'Ù' | 'Ü' | 'Û' => 'u',
            'ñ' | 'Ñ' => 'n',
            c => c.to_ascii_lowercase(),
        };
        if mapped.is_whitespace() {
            if !prev_space {
                out.push(' ');
                prev_space = true;
            }
        } else {
            out.push(mapped);
            prev_space = false;
        }
    }
    if out.ends_with(' ') {
        out.pop();
    }
    out
}

/// Dilatación rápida separable (1D horizontal + 1D vertical) sobre buffer u8.
pub fn morph_dilate_u8(src: &[u8], w: usize, h: usize, radius: usize) -> Vec<u8> {
    if radius == 0 || w == 0 || h == 0 {
        return src.to_vec();
    }
    let ri = radius as isize;
    let wi = w as isize;
    let hi = h as isize;

    let mut tmp = vec![0u8; w * h];
    tmp.par_chunks_exact_mut(w)
        .enumerate()
        .for_each(|(y, dst_row)| {
            let src_row = &src[y * w..(y + 1) * w];
            for x in 0..w {
                let x0 = (x as isize - ri).max(0) as usize;
                let x1 = (x as isize + ri).min(wi - 1) as usize;
                let mut m = 0u8;
                for &v in &src_row[x0..=x1] {
                    if v > m {
                        m = v;
                        if m == 255 {
                            break;
                        }
                    }
                }
                dst_row[x] = m;
            }
        });

    let mut out = vec![0u8; w * h];
    out.par_chunks_exact_mut(w)
        .enumerate()
        .for_each(|(y, dst_row)| {
            let y0 = (y as isize - ri).max(0) as usize;
            let y1 = (y as isize + ri).min(hi - 1) as usize;
            // Inicializar con la primera fila y combinar fila a fila (auto-vectorizable SIMD!)
            dst_row.copy_from_slice(&tmp[y0 * w..(y0 + 1) * w]);
            for yy in (y0 + 1)..=y1 {
                let row = &tmp[yy * w..(yy + 1) * w];
                for x in 0..w {
                    if row[x] > dst_row[x] {
                        dst_row[x] = row[x];
                    }
                }
            }
        });
    out
}

/// Erosión rápida separable (1D horizontal + 1D vertical) sobre buffer u8.
pub fn morph_erode_u8(src: &[u8], w: usize, h: usize, radius: usize) -> Vec<u8> {
    if radius == 0 || w == 0 || h == 0 {
        return src.to_vec();
    }
    let ri = radius as isize;
    let wi = w as isize;
    let hi = h as isize;

    let mut tmp = vec![255u8; w * h];
    tmp.par_chunks_exact_mut(w)
        .enumerate()
        .for_each(|(y, dst_row)| {
            let src_row = &src[y * w..(y + 1) * w];
            for x in 0..w {
                let x0 = (x as isize - ri).max(0) as usize;
                let x1 = (x as isize + ri).min(wi - 1) as usize;
                let mut m = 255u8;
                for &v in &src_row[x0..=x1] {
                    if v < m {
                        m = v;
                        if m == 0 {
                            break;
                        }
                    }
                }
                dst_row[x] = m;
            }
        });

    let mut out = vec![255u8; w * h];
    out.par_chunks_exact_mut(w)
        .enumerate()
        .for_each(|(y, dst_row)| {
            let y0 = (y as isize - ri).max(0) as usize;
            let y1 = (y as isize + ri).min(hi - 1) as usize;
            dst_row.copy_from_slice(&tmp[y0 * w..(y0 + 1) * w]);
            for yy in (y0 + 1)..=y1 {
                let row = &tmp[yy * w..(yy + 1) * w];
                for x in 0..w {
                    if row[x] < dst_row[x] {
                        dst_row[x] = row[x];
                    }
                }
            }
        });
    out
}
