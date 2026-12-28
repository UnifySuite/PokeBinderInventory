//! Motor nativo de mapas de relieve físico (normales tangentes nx, ny y cresta ridge) en 180x252.

use rayon::prelude::*;

use crate::img_ops::{
    gaussian_blur_f32, morph_dilate_u8, morph_erode_u8, rgba_to_rgb_resized, ETCH_H, ETCH_W,
};

fn is_etch_enabled(profile_key: &str) -> bool {
    matches!(
        profile_key,
        "special_illustration_rare"
            | "full_art_etched"
            | "vmax_kinetic"
            | "vstar_aura"
            | "rainbow_hyper"
            | "gold_secret"
            | "shiny_radiant"
            | "ace_spec"
            | "prism_star"
            | "amazing_rare"
            | "classic_gold_break"
            | "pokeball_holo"
            | "masterball_holo"
            | "illustration_rare"
            | "double_rare_ex_v"
            | "reverse_holo"
    )
}

/// Filtro bilateral 5x5 con LUT precalculada (cero `exp()` en el bucle interno) retornando gris f32.
fn bilateral_gray_5x5(rgb: &[u8], w: usize, h: usize) -> Vec<f32> {
    let inv_2sc2 = 1.0f32 / (2.0 * 45.0 * 45.0);
    let inv_2ss2 = 1.0f32 / (2.0 * 45.0 * 45.0);
    let mut spatial = [[0.0f32; 5]; 5];
    for dy in -2isize..=2 {
        for dx in -2isize..=2 {
            let d2 = (dx * dx + dy * dy) as f32;
            spatial[(dy + 2) as usize][(dx + 2) as usize] = (-d2 * inv_2ss2).exp();
        }
    }
    let mut color_lut = [0.0f32; 766];
    for (dc, slot) in color_lut.iter_mut().enumerate() {
        let d = dc as f32;
        *slot = (-(d * d) * inv_2sc2).exp();
    }

    let wi = w as isize;
    let hi = h as isize;
    let mut gray = vec![0.0f32; w * h];

    gray.par_chunks_exact_mut(w)
        .enumerate()
        .for_each(|(y, dst_row)| {
            let yi = y as isize;
            for x in 0..w {
                let xi = x as isize;
                let c_idx = (y * w + x) * 3;
                let cr = rgb[c_idx] as i32;
                let cg = rgb[c_idx + 1] as i32;
                let cb = rgb[c_idx + 2] as i32;

                let mut wsum = 0.0f32;
                let mut r_acc = 0.0f32;
                let mut g_acc = 0.0f32;
                let mut b_acc = 0.0f32;

                for dy in -2isize..=2 {
                    let yy = (yi + dy).clamp(0, hi - 1) as usize;
                    let sp_row = &spatial[(dy + 2) as usize];
                    let row_base = yy * w;
                    for dx in -2isize..=2 {
                        let xx = (xi + dx).clamp(0, wi - 1) as usize;
                        let p = (row_base + xx) * 3;
                        let pr = rgb[p] as i32;
                        let pg = rgb[p + 1] as i32;
                        let pb = rgb[p + 2] as i32;
                        let dc = ((pr - cr).abs() + (pg - cg).abs() + (pb - cb).abs()) as usize;
                        let wt = sp_row[(dx + 2) as usize] * color_lut[dc];
                        wsum += wt;
                        r_acc += pr as f32 * wt;
                        g_acc += pg as f32 * wt;
                        b_acc += pb as f32 * wt;
                    }
                }
                let inv_w = if wsum > 1e-6 { 1.0 / wsum } else { 1.0 };
                dst_row[x] = (0.299 * r_acc + 0.587 * g_acc + 0.114 * b_acc) * inv_w;
            }
        });

    gray
}

/// Detector de bordes Canny rápido (Sobel + supresión de no-máximos + histéresis).
fn canny_edges(gray: &[f32], w: usize, h: usize, low_t: f32, high_t: f32) -> Vec<u8> {
    let n = w * h;
    let mut mag = vec![0.0f32; n];
    let mut dir = vec![0u8; n];

    for y in 1..(h - 1) {
        let ym = (y - 1) * w;
        let y0 = y * w;
        let yp = (y + 1) * w;
        for x in 1..(w - 1) {
            let gx = -gray[ym + x - 1] + gray[ym + x + 1]
                - 2.0 * gray[y0 + x - 1] + 2.0 * gray[y0 + x + 1]
                - gray[yp + x - 1] + gray[yp + x + 1];
            let gy = -gray[ym + x - 1] - 2.0 * gray[ym + x] - gray[ym + x + 1]
                + gray[yp + x - 1] + 2.0 * gray[yp + x] + gray[yp + x + 1];
            let idx = y0 + x;
            mag[idx] = gx.abs() + gy.abs();
            // Cuantizar dirección en 4 sectores (0, 45, 90, 135)
            let ax = gx.abs();
            let ay = gy.abs();
            dir[idx] = if ay <= ax * 0.4142 {
                0
            } else if ax <= ay * 0.4142 {
                2
            } else if (gx >= 0.0) == (gy >= 0.0) {
                1
            } else {
                3
            };
        }
    }

    // Supresión de no-máximos + clasificación fuerte/débil
    let mut state = vec![0u8; n]; // 0 = no, 1 = weak, 2 = strong
    let mut stack = Vec::with_capacity(n / 8);

    for y in 1..(h - 1) {
        for x in 1..(w - 1) {
            let idx = y * w + x;
            let m = mag[idx];
            if m < low_t {
                continue;
            }
            let (m1, m2) = match dir[idx] {
                0 => (mag[idx - 1], mag[idx + 1]),
                1 => (mag[idx - w - 1], mag[idx + w + 1]),
                2 => (mag[idx - w], mag[idx + w]),
                _ => (mag[idx - w + 1], mag[idx + w - 1]),
            };
            if m >= m1 && m >= m2 {
                if m >= high_t {
                    state[idx] = 2;
                    stack.push(idx);
                } else {
                    state[idx] = 1;
                }
            }
        }
    }

    // Histéresis DFS
    while let Some(idx) = stack.pop() {
        let x = idx % w;
        let y = idx / w;
        if x == 0 || y == 0 || x + 1 >= w || y + 1 >= h {
            continue;
        }
        for dy in -1isize..=1 {
            for dx in -1isize..=1 {
                if dx == 0 && dy == 0 {
                    continue;
                }
                let ni = ((y as isize + dy) as usize) * w + ((x as isize + dx) as usize);
                if state[ni] == 1 {
                    state[ni] = 2;
                    stack.push(ni);
                }
            }
        }
    }

    state.into_iter().map(|s| if s == 2 { 255u8 } else { 0u8 }).collect()
}

/// Transformada de distancia euclidiana 1D exacta O(N) (Felzenszwalb & Huttenlocher).
fn dt_1d(f: &[f32], out: &mut [f32], v: &mut [usize], z: &mut [f32]) {
    let n = f.len();
    let mut k = 0usize;
    v[0] = 0;
    z[0] = f32::NEG_INFINITY;
    z[1] = f32::INFINITY;

    for q in 1..n {
        let fq = f[q];
        let qf = q as f32;
        let mut s;
        loop {
            let vk = v[k];
            let vkf = vk as f32;
            s = ((fq + qf * qf) - (f[vk] + vkf * vkf)) / (2.0 * (qf - vkf));
            if s <= z[k] {
                if k == 0 {
                    break;
                }
                k -= 1;
            } else {
                break;
            }
        }
        k += 1;
        v[k] = q;
        z[k] = s;
        z[k + 1] = f32::INFINITY;
    }

    let mut k = 0usize;
    for q in 0..n {
        let qf = q as f32;
        while z[k + 1] < qf {
            k += 1;
        }
        let vk = v[k];
        let d = qf - vk as f32;
        out[q] = d * d + f[vk];
    }
}

/// Transformada de distancia euclidiana 2D exacta hasta el píxel de borde (`edges > 0`) más cercano.
fn euclidean_distance_transform(edges: &[u8], w: usize, h: usize) -> Vec<f32> {
    const INF: f32 = 1e12;
    let has_any = edges.iter().any(|&v| v > 0);
    if !has_any {
        return vec![0.0f32; w * h];
    }

    let mut tmp = vec![0.0f32; w * h];
    let mut col_in = vec![0.0f32; h];
    let mut col_out = vec![0.0f32; h];
    let mut v_col = vec![0usize; h];
    let mut z_col = vec![0.0f32; h + 1];

    // Pasada por columnas
    for x in 0..w {
        for y in 0..h {
            col_in[y] = if edges[y * w + x] > 0 { 0.0 } else { INF };
        }
        dt_1d(&col_in, &mut col_out, &mut v_col, &mut z_col);
        for y in 0..h {
            tmp[y * w + x] = col_out[y];
        }
    }

    // Pasada por filas (paralela)
    let mut dist = vec![0.0f32; w * h];
    dist.par_chunks_exact_mut(w)
        .enumerate()
        .for_each(|(y, dst_row)| {
            let src_row = &tmp[y * w..(y + 1) * w];
            let mut row_out = vec![0.0f32; w];
            let mut v_row = vec![0usize; w];
            let mut z_row = vec![0.0f32; w + 1];
            dt_1d(src_row, &mut row_out, &mut v_row, &mut z_row);
            for x in 0..w {
                dst_row[x] = row_out[x].max(0.0).sqrt();
            }
        });

    dist
}

/// Convierte un slice de `f32` a `Vec<u8>` en orden de bytes nativo (little-endian en x86_64).
fn f32_slice_to_bytes(data: &[f32]) -> Vec<u8> {
    let mut out = Vec::with_capacity(data.len() * 4);
    for &val in data {
        out.extend_from_slice(&val.to_ne_bytes());
    }
    out
}

/// Genera `(nx_bytes, ny_bytes, ridge_bytes)` en `f32` (`ETCH_W x ETCH_H = 180 x 252`) desde RGBA8888.
pub fn compose_etch_normal_map_from_rgba(
    rgba: &[u8],
    width: usize,
    height: usize,
    stride: usize,
    profile_key: &str,
) -> Option<(Vec<u8>, Vec<u8>, Vec<u8>)> {
    if !is_etch_enabled(profile_key) {
        return None;
    }

    let small_rgb = rgba_to_rgb_resized(rgba, width, height, stride, ETCH_W, ETCH_H)?;
    let gray = bilateral_gray_5x5(&small_rgb, ETCH_W, ETCH_H);
    let edges_raw = canny_edges(&gray, ETCH_W, ETCH_H, 55.0, 145.0);
    // Cierre morfológico 3x3 (dilate -> erode)
    let edges_dil = morph_dilate_u8(&edges_raw, ETCH_W, ETCH_H, 1);
    let edges = morph_erode_u8(&edges_dil, ETCH_W, ETCH_H, 1);

    let dist = euclidean_distance_transform(&edges, ETCH_W, ETCH_H);
    let dist_smooth = gaussian_blur_f32(&dist, ETCH_W, ETCH_H, 1, 0.75);

    let cx = ETCH_W as f32 * 0.5;
    let cy = ETCH_H as f32 * 0.42;

    let mut height_map = vec![0.0f32; ETCH_W * ETCH_H];
    height_map
        .par_chunks_exact_mut(ETCH_W)
        .enumerate()
        .for_each(|(y, row)| {
            let yy = y as f32;
            let dy = yy - cy;
            let d_row = &dist_smooth[y * ETCH_W..(y + 1) * ETCH_W];
            for x in 0..ETCH_W {
                let xx = x as f32;
                let dx = xx - cx;
                let ds = d_row[x];
                let h_val = match profile_key {
                    "special_illustration_rare" => {
                        0.70 * (ds * 1.55).sin()
                            + 0.30 * ((xx * 0.66 + yy * 0.75) * 1.40 + (ds * 0.35).sin() * 2.4).sin()
                    }
                    "full_art_etched" => {
                        let rad = (dx * dx + dy * dy).sqrt();
                        let ang = dy.atan2(dx);
                        0.55 * (ds * 1.45).sin() + 0.45 * (rad * 1.35 + ang * 2.0).sin()
                    }
                    "vmax_kinetic" => {
                        0.46 * (ds * 1.35).sin() + 0.54 * ((dx.abs() * 0.95 + yy * 0.85) * 1.50).sin()
                    }
                    "gold_secret" | "rainbow_hyper" | "classic_gold_break" => {
                        0.44 * (ds * 1.55).sin()
                            + 0.30 * ((xx + yy) * 1.60).sin()
                            + 0.26 * ((xx - yy) * 1.60).sin()
                    }
                    "vstar_aura" | "shiny_radiant" | "ace_spec" | "prism_star" | "amazing_rare" => {
                        let rad = (dx * dx + dy * dy).sqrt();
                        let ang = dy.atan2(dx);
                        0.44 * (ds * 1.35).sin() + 0.56 * (rad * 1.45 + (ang * 8.0).cos() * 1.6).sin()
                    }
                    "pokeball_holo" | "masterball_holo" => {
                        let tile = 34.0f32;
                        let row_idx = (yy / tile).floor();
                        let tx = (xx + (row_idx % 2.0) * (tile * 0.5)).rem_euclid(tile) - (tile * 0.5);
                        let ty = yy.rem_euclid(tile) - (tile * 0.5);
                        let br = (tx * tx + ty * ty).sqrt();
                        let outer_ring = (-((br - 11.5).powi(2)) / 2.2).exp();
                        let center_btn = (-((br - 3.6).powi(2)) / 1.4).exp();
                        let mid_band = if (3.2..=11.8).contains(&br) {
                            (-(ty * ty) / 1.5).exp()
                        } else {
                            0.0
                        };
                        let mut ball_relief = outer_ring + center_btn * 1.15 + mid_band * 0.95;
                        if profile_key == "masterball_holo" {
                            let bump_l = (-(((tx + 5.2).powi(2) + (ty + 5.8).powi(2)) / 6.0)).exp();
                            let bump_r = (-(((tx - 5.2).powi(2) + (ty + 5.8).powi(2)) / 6.0)).exp();
                            ball_relief += 0.85 * (bump_l + bump_r);
                        }
                        ball_relief * 1.6 - 0.5 + 0.22 * ((xx + yy) * 1.3).sin()
                    }
                    _ => {
                        0.36 * (ds * 1.20).sin() + 0.64 * ((xx * 0.78 - yy * 0.62) * 1.75).sin()
                    }
                };
                row[x] = h_val;
            }
        });

    // Derivadas Sobel 3x3 -> (nx, ny, ridge)
    let mut nx = vec![0.0f32; ETCH_W * ETCH_H];
    let mut ny = vec![0.0f32; ETCH_W * ETCH_H];
    let mut ridge = vec![0.0f32; ETCH_W * ETCH_H];

    let wi = ETCH_W as isize;
    let hi = ETCH_H as isize;
    for y in 0..ETCH_H {
        let ym = (y as isize - 1).clamp(0, hi - 1) as usize * ETCH_W;
        let y0 = y * ETCH_W;
        let yp = (y as isize + 1).clamp(0, hi - 1) as usize * ETCH_W;
        for x in 0..ETCH_W {
            let xm = (x as isize - 1).clamp(0, wi - 1) as usize;
            let xp = (x as isize + 1).clamp(0, wi - 1) as usize;
            let gx = -height_map[ym + xm] + height_map[ym + xp]
                - 2.0 * height_map[y0 + xm] + 2.0 * height_map[y0 + xp]
                - height_map[yp + xm] + height_map[yp + xp];
            let gy = -height_map[ym + xm] - 2.0 * height_map[ym + x] - height_map[ym + xp]
                + height_map[yp + xm] + 2.0 * height_map[yp + x] + height_map[yp + xp];
            let mag = (gx * gx + gy * gy + 1.0).sqrt();
            let idx = y0 + x;
            nx[idx] = (gx / mag).clamp(-1.0, 1.0);
            ny[idx] = (gy / mag).clamp(-1.0, 1.0);
            ridge[idx] = (0.5 + 0.5 * height_map[idx]).clamp(0.0, 1.0);
        }
    }

    Some((
        f32_slice_to_bytes(&nx),
        f32_slice_to_bytes(&ny),
        f32_slice_to_bytes(&ridge),
    ))
}
