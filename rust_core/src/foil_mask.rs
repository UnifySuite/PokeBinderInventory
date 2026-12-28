//! Compositor nativo rápido (Nivel-1) de máscaras físicas de foil (White Underprint) en 360x504.
//! Cuando `use_ai == true`, delega devolviendo `None` para que el worker en segundo plano ejecute
//! el refinamiento con rembg/GrabCut.

use rayon::prelude::*;

use crate::img_ops::{
    gaussian_blur_f32, median_f32, morph_dilate_u8, morph_erode_u8, normalize_simple,
    percentile_f32, rgb_to_cv_lab, rgb_to_gray_f32, rgb_to_gray_u8, rgba_to_rgb_resized,
    CANONICAL_H, CANONICAL_W,
};

fn detect_art_window(rgb: &[u8], w: usize, h: usize) -> ((usize, usize, usize, usize), f32, usize, bool) {
    let gray = rgb_to_gray_f32(rgb, w, h);

    let x_a = (w as f32 * 0.20) as usize;
    let x_b = (w as f32 * 0.80) as usize;
    let span_x = (x_b - x_a).max(1) as f32;

    let mut row_score = vec![0.0f32; h.saturating_sub(1)];
    for y in 0..row_score.len() {
        let r0 = y * w;
        let r1 = (y + 1) * w;
        let mut acc = 0.0f32;
        for x in x_a..x_b {
            acc += (gray[r1 + x] - gray[r0 + x]).abs();
        }
        row_score[y] = acc / span_x;
    }

    let y_top_s = (h as f32 * 0.082) as usize;
    let y_top_e = ((h as f32 * 0.135) as usize).min(row_score.len());
    let y_top_band = &row_score[y_top_s..y_top_e];
    let (top_idx, top_max) = argmax_f32(y_top_band);
    let y1 = y_top_s + top_idx;

    let y_bot_s = (h as f32 * 0.450) as usize;
    let y_bot_e = ((h as f32 * 0.525) as usize).min(row_score.len());
    let y_bot_band = &row_score[y_bot_s..y_bot_e];
    let (bot_idx, bot_max) = argmax_f32(y_bot_band);
    let y2 = y_bot_s + bot_idx;

    let cy0 = (y1 + 8).min(h - 1);
    let cy1 = (y2.saturating_sub(8)).max(y1 + 16).min(h);
    let span_y = (cy1 - cy0).max(1) as f32;

    let mut col_score = vec![0.0f32; w.saturating_sub(1)];
    for x in 0..col_score.len() {
        let mut acc = 0.0f32;
        for y in cy0..cy1 {
            let idx = y * w + x;
            acc += (gray[idx + 1] - gray[idx]).abs();
        }
        col_score[x] = acc / span_y;
    }

    let x_left_s = (w as f32 * 0.060) as usize;
    let x_left_e = ((w as f32 * 0.135) as usize).min(col_score.len());
    let x_left_band = &col_score[x_left_s..x_left_e];
    let (left_idx, left_max) = argmax_f32(x_left_band);
    let x1 = x_left_s + left_idx;

    let x_right_s = (w as f32 * 0.865) as usize;
    let x_right_e = ((w as f32 * 0.940) as usize).min(col_score.len());
    let x_right_band = &col_score[x_right_s..x_right_e];
    let (right_idx, right_max) = argmax_f32(x_right_band);
    let x2 = x_right_s + right_idx;

    let p_top = top_max - median_f32(y_top_band);
    let p_bot = bot_max - median_f32(y_bot_band);
    let p_left = left_max - median_f32(x_left_band);
    let p_right = right_max - median_f32(x_right_band);
    let prom = (p_top + p_bot + p_left + p_right) * 0.25;
    let sides_ok = [p_top, p_bot, p_left, p_right].iter().filter(|&&p| p > 14.0).count();
    let is_windowed = sides_ok >= 3 && prom >= 23.0;

    let art_rect = if is_windowed
        && x2.saturating_sub(x1) >= (w as f32 * 0.70) as usize
        && y2.saturating_sub(y1) >= (h as f32 * 0.30) as usize
    {
        (x1, y1, x2, y2)
    } else {
        (
            (w as f32 * 0.082) as usize,
            (h as f32 * 0.098) as usize,
            (w as f32 * 0.918) as usize,
            (h as f32 * 0.482) as usize,
        )
    };

    (art_rect, prom, sides_ok, is_windowed)
}

fn argmax_f32(slice: &[f32]) -> (usize, f32) {
    let mut best_i = 0usize;
    let mut best_v = f32::NEG_INFINITY;
    for (i, &v) in slice.iter().enumerate() {
        if v > best_v {
            best_v = v;
            best_i = i;
        }
    }
    if slice.is_empty() {
        (0, 0.0)
    } else {
        (best_i, best_v)
    }
}

fn detect_silver_holo_border(rgb: &[u8], w: usize, h: usize) -> bool {
    let y_a = (h as f32 * 0.15) as usize;
    let y_b = (h as f32 * 0.85) as usize;
    let rx0 = w.saturating_sub(13).max(14);
    let rx1 = w.saturating_sub(4).max(15).min(w);

    let mut sats = Vec::with_capacity((y_b - y_a) * 18);
    let mut vals = Vec::with_capacity((y_b - y_a) * 18);

    for y in y_a..y_b {
        for x in (4..13.min(w)).chain(rx0..rx1) {
            let p = (y * w + x) * 3;
            let r = rgb[p] as f32;
            let g = rgb[p + 1] as f32;
            let b = rgb[p + 2] as f32;
            let maxc = r.max(g).max(b);
            let minc = r.min(g).min(b);
            let s = if maxc > 0.0 { ((maxc - minc) / maxc) * 255.0 } else { 0.0 };
            sats.push(s);
            vals.push(maxc);
        }
    }

    let med_sat = median_f32(&sats);
    let med_val = median_f32(&vals);
    med_sat < 42.0 && (90.0..=242.0).contains(&med_val)
}

fn resolve_effective_archetype(
    profile_key: &str,
    is_windowed: bool,
    rarity: Option<&str>,
    prom: f32,
) -> &'static str {
    if profile_key == "matte_none" {
        return "none";
    }
    if matches!(profile_key, "reverse_holo" | "pokeball_holo" | "masterball_holo") {
        return if is_windowed { "reverse_frame" } else { "full_art_etched" };
    }
    if matches!(profile_key, "rare_holo" | "cosmo_holo" | "cracked_ice" | "confetti_holo") {
        return if is_windowed { "art_window_bg" } else { "full_art_etched" };
    }
    if matches!(
        profile_key,
        "amazing_rare" | "prism_star" | "shiny_radiant" | "classic_gold_break" | "double_rare_ex_v"
    ) {
        return if is_windowed { "splash_hybrid" } else { "full_art_etched" };
    }
    if is_windowed && normalize_simple(rarity) == "rare secret" && prom > 38.0 {
        return "splash_hybrid";
    }
    "full_art_etched"
}

fn detect_evolution_box_rect(
    is_windowed: bool,
    art_rect: (usize, usize, usize, usize),
    w: usize,
    h: usize,
    stage: Option<&str>,
    especial_type: Option<&str>,
) -> Option<(usize, usize, usize, usize)> {
    let stage_norm = normalize_simple(stage);
    let esp_norm = normalize_simple(especial_type);
    if !matches!(stage_norm.as_str(), "stage 1" | "stage 2" | "restored")
        && !matches!(esp_norm.as_str(), "vmax" | "vstar")
    {
        return None;
    }
    if is_windowed && art_rect.0 > (w as f32 * 0.095) as usize {
        Some((
            (w as f32 * 0.028) as usize,
            (h as f32 * 0.032) as usize,
            (w as f32 * 0.205) as usize,
            (h as f32 * 0.168) as usize,
        ))
    } else {
        Some((
            (w as f32 * 0.028) as usize,
            (h as f32 * 0.032) as usize,
            (w as f32 * 0.195) as usize,
            (h as f32 * 0.175) as usize,
        ))
    }
}

fn paint_evo_mask_f32(
    target: &mut [f32],
    w: usize,
    evo_rect: Option<(usize, usize, usize, usize)>,
    is_windowed: bool,
    art_rect: (usize, usize, usize, usize),
    val: f32,
) {
    let Some((ex1, ey1, ex2, ey2)) = evo_rect else {
        return;
    };
    if is_windowed && art_rect.0 > (w as f32 * 0.095) as usize {
        let cx = ((ex1 + ex2) / 2) as f32;
        let cy = ((ey1 + ey2) / 2) as f32;
        let rx = ((ex2 - ex1) / 2).max(4) as f32;
        let ry = ((ey2 - ey1) / 2).max(4) as f32;
        for y in ey1..ey2 {
            let ny = (y as f32 - cy) / ry;
            let ny2 = ny * ny;
            for x in ex1..ex2 {
                let nx = (x as f32 - cx) / rx;
                if nx * nx + ny2 <= 1.0 {
                    target[y * w + x] = val;
                }
            }
        }
    } else {
        for y in ey1..ey2 {
            for x in ex1..ex2 {
                target[y * w + x] = val;
            }
        }
    }
}

fn filter_glyph_components(bin: &[u8], w: usize, h: usize, max_w: usize, max_h: usize) -> Vec<u8> {
    let n = w * h;
    let mut visited = vec![0u8; n];
    let mut out = vec![0u8; n];
    let mut stack = Vec::with_capacity(256);
    let mut comp = Vec::with_capacity(256);

    for start in 0..n {
        if bin[start] == 0 || visited[start] != 0 {
            continue;
        }
        visited[start] = 1;
        stack.clear();
        comp.clear();
        stack.push(start);
        let mut min_x = start % w;
        let mut max_x = min_x;
        let mut min_y = start / w;
        let mut max_y = min_y;

        while let Some(idx) = stack.pop() {
            comp.push(idx);
            let x = idx % w;
            let y = idx / w;
            if x < min_x { min_x = x; }
            if x > max_x { max_x = x; }
            if y < min_y { min_y = y; }
            if y > max_y { max_y = y; }

            let x0 = x.saturating_sub(1);
            let x1 = (x + 1).min(w - 1);
            let y0 = y.saturating_sub(1);
            let y1 = (y + 1).min(h - 1);
            for ny in y0..=y1 {
                let row = ny * w;
                for nx in x0..=x1 {
                    let ni = row + nx;
                    if bin[ni] > 0 && visited[ni] == 0 {
                        visited[ni] = 1;
                        stack.push(ni);
                    }
                }
            }
        }

        let cw = max_x - min_x + 1;
        let ch = max_y - min_y + 1;
        if comp.len() >= 4 && cw <= max_w && ch <= max_h {
            for &idx in &comp {
                out[idx] = 255;
            }
        }
    }
    out
}

fn detect_opaque_ui_mask(
    rgb: &[u8],
    w: usize,
    h: usize,
    is_windowed: bool,
    art_rect: (usize, usize, usize, usize),
    rarity: Option<&str>,
    especial_type: Option<&str>,
    stage: Option<&str>,
) -> Vec<f32> {
    let n = w * h;
    let gray = rgb_to_gray_u8(rgb, w, h);
    let mut min_rgb = vec![0u8; n];
    for i in 0..n {
        let p = i * 3;
        min_rgb[i] = rgb[p].min(rgb[p + 1]).min(rgb[p + 2]);
    }

    // Black-Hat & Top-Hat con radio 5 (equivalente 11x11 elíptico)
    let close_g = morph_erode_u8(&morph_dilate_u8(&gray, w, h, 5), w, h, 5);
    let open_g = morph_dilate_u8(&morph_erode_u8(&gray, w, h, 5), w, h, 5);
    let close_m = morph_erode_u8(&morph_dilate_u8(&min_rgb, w, h, 5), w, h, 5);

    let mut dark_bg = vec![0u8; n];
    for i in 0..n {
        if gray[i] < 85 {
            dark_bg[i] = 255;
        }
    }
    let dark_bg_dil = morph_dilate_u8(&dark_bg, w, h, 2);

    let y_z1_a = (h as f32 * 0.020) as usize;
    let y_z1_b = (h as f32 * 0.125) as usize;
    let y_z2_a = (h as f32 * 0.100) as usize;
    let y_z2_b = (h as f32 * 0.175) as usize;
    let x_z2_a = (w as f32 * 0.60) as usize;
    let x_z2_b = (w as f32 * 0.97) as usize;
    let y_z3_a = (h as f32 * 0.465) as usize;
    let y_z3_b = (h as f32 * 0.992) as usize;
    let x_m_a = (w as f32 * 0.02) as usize;
    let x_m_b = (w as f32 * 0.98) as usize;

    let mut thin_dark = vec![0u8; n];
    let mut thin_white = vec![0u8; n];

    for y in 0..h {
        let in_z1 = y >= y_z1_a && y < y_z1_b;
        let in_z2_y = y >= y_z2_a && y < y_z2_b;
        let in_z3 = y >= y_z3_a && y < y_z3_b;
        if !in_z1 && !in_z2_y && !in_z3 {
            continue;
        }
        for x in x_m_a..x_m_b {
            let in_zone = in_z1 || in_z3 || (in_z2_y && x >= x_z2_a && x < x_z2_b);
            if !in_zone {
                continue;
            }
            let idx = y * w + x;
            let bhat_g = close_g[idx].saturating_sub(gray[idx]);
            let bhat_m = close_m[idx].saturating_sub(min_rgb[idx]);
            let that_g = gray[idx].saturating_sub(open_g[idx]);
            if (bhat_g > 46 && gray[idx] < 105) || (bhat_m > 54 && min_rgb[idx] < 68) {
                thin_dark[idx] = 255;
            }
            if that_g > 52 && gray[idx] > 185 && dark_bg_dil[idx] > 0 {
                thin_white[idx] = 255;
            }
        }
    }

    let max_cw = (w as f32 * 0.32) as usize;
    let max_ch = (h as f32 * 0.085) as usize;
    let f_dark = filter_glyph_components(&thin_dark, w, h, max_cw, max_ch);
    let f_white = filter_glyph_components(&thin_white, w, h, max_cw, max_ch);

    let mut glyph_cores = vec![0u8; n];
    for i in 0..n {
        glyph_cores[i] = f_dark[i] | f_white[i];
    }

    let mut ui_u8 = morph_dilate_u8(&glyph_cores, w, h, if is_windowed { 1 } else { 2 });

    // Etiqueta superior izquierda de Etapa (BASIC / STAGE 1 / VMAX / VSTAR)
    let sx1 = (w as f32 * 0.022) as usize;
    let sy1 = (h as f32 * 0.028) as usize;
    let sx2 = (w as f32 * 0.175) as usize;
    let sy2 = (h as f32 * 0.068) as usize;
    for y in sy1..sy2 {
        for x in sx1..sx2 {
            ui_u8[y * w + x] = 255;
        }
    }

    // Orbe de energía superior derecho aproximado
    let orb_cx = (w as f32 * 0.905) as isize;
    let orb_cy = (h as f32 * 0.068) as isize;
    let orb_r = ((w as f32 * 0.036) as isize).max(8);
    for dy in -orb_r..=orb_r {
        for dx in -orb_r..=orb_r {
            if dx * dx + dy * dy <= orb_r * orb_r {
                let xx = (orb_cx + dx).clamp(0, w as isize - 1) as usize;
                let yy = (orb_cy + dy).clamp(0, h as isize - 1) as usize;
                ui_u8[yy * w + xx] = 255;
            }
        }
    }

    let mut ui_f: Vec<f32> = ui_u8.into_iter().map(|v| v as f32).collect();

    // Recuadro de pre-evolución
    let evo_rect = detect_evolution_box_rect(is_windowed, art_rect, w, h, stage, especial_type);
    paint_evo_mask_f32(&mut ui_f, w, evo_rect, is_windowed, art_rect, 255.0);

    // Rule Box en cartas Rule Box Full-Bleed
    let rarity_norm = normalize_simple(rarity);
    let esp_norm = normalize_simple(especial_type);
    let is_rule_box = matches!(esp_norm.as_str(), "ex" | "v" | "vmax" | "vstar" | "gx")
        || matches!(
            rarity_norm.as_str(),
            "double rare"
                | "rare holo v"
                | "rare holo vmax"
                | "rare holo vstar"
                | "rare holo gx"
                | "rare holo ex"
                | "hyper rare"
        );
    if !is_windowed && is_rule_box {
        let rx1 = (w as f32 * 0.338) as usize;
        let ry1 = (h as f32 * 0.894) as usize;
        let rx2 = (w as f32 * 0.966) as usize;
        let ry2 = (h as f32 * 0.968) as usize;
        for y in ry1..ry2 {
            for x in rx1..rx2 {
                ui_f[y * w + x] = 255.0;
            }
        }
    }

    gaussian_blur_f32(&ui_f, w, h, 1, 0.7)
}

fn compute_window_subject(rgb: &[u8], w: usize, art_rect: (usize, usize, usize, usize)) -> (Vec<f32>, usize, usize) {
    let (x1, y1, x2, y2) = art_rect;
    let cw = x2.saturating_sub(x1);
    let ch = y2.saturating_sub(y1);
    if cw < 16 || ch < 16 {
        return (vec![128.0f32; cw * ch], cw, ch);
    }

    let mut lab = vec![[0.0f32; 3]; cw * ch];
    for y in 0..ch {
        let sy = y1 + y;
        for x in 0..cw {
            let p = (sy * w + (x1 + x)) * 3;
            lab[y * cw + x] = rgb_to_cv_lab(rgb[p], rgb[p + 1], rgb[p + 2]);
        }
    }

    let ey0 = (ch as f32 * 0.12) as usize;
    let ey1 = (ch as f32 * 0.88) as usize;
    let mut ch0 = Vec::new();
    let mut ch1 = Vec::new();
    let mut ch2 = Vec::new();
    for y in ey0..ey1 {
        for x in (2..8.min(cw)).chain((cw.saturating_sub(8))..(cw.saturating_sub(2))) {
            let l = lab[y * cw + x];
            ch0.push(l[0]);
            ch1.push(l[1]);
            ch2.push(l[2]);
        }
    }
    let q20 = [percentile_f32(&ch0, 20.0), percentile_f32(&ch1, 20.0), percentile_f32(&ch2, 20.0)];
    let q50 = [percentile_f32(&ch0, 50.0), percentile_f32(&ch1, 50.0), percentile_f32(&ch2, 50.0)];
    let q80 = [percentile_f32(&ch0, 80.0), percentile_f32(&ch1, 80.0), percentile_f32(&ch2, 80.0)];

    let mut prior = vec![0.0f32; cw * ch];
    let hw = (cw as f32 * 0.5).max(1.0);
    let hh = (ch as f32 * 0.52).max(1.0);

    for y in 0..ch {
        let cy_n = (y as f32 - hh) / hh;
        for x in 0..cw {
            let l = lab[y * cw + x];
            let d1 = dist3(l, q20);
            let d2 = dist3(l, q50);
            let d3 = dist3(l, q80);
            let min_d = d1.min(d2).min(d3);
            let color_fg = ((min_d - 17.0) / 27.0).clamp(0.0, 1.0) * 255.0;
            let cx_n = (x as f32 - hw) / hw;
            let spatial = (1.18 - 0.38 * (cx_n * cx_n + cy_n * cy_n)).clamp(0.35, 1.0);
            prior[y * cw + x] = (color_fg * spatial).clamp(0.0, 255.0);
        }
    }

    let sm = gaussian_blur_f32(&prior, cw, ch, 3, 1.6);
    let subj = sm
        .into_iter()
        .map(|v| ((v - 82.0) / 72.0).clamp(0.0, 1.0) * 255.0)
        .collect();
    (subj, cw, ch)
}

fn compute_fullart_subject_and_rim(rgb: &[u8], w: usize, h: usize) -> (Vec<f32>, Vec<f32>) {
    let x1 = (w as f32 * 0.05) as usize;
    let y1 = (h as f32 * 0.08) as usize;
    let x2 = (w as f32 * 0.95) as usize;
    let y2 = (h as f32 * 0.88) as usize;
    let iw = x2 - x1;
    let ih = y2 - y1;
    let sw = (iw / 2).max(16);
    let sh = (ih / 2).max(16);

    let mut lab = vec![[0.0f32; 3]; sw * sh];
    for y in 0..sh {
        let sy = y1 + (y * ih) / sh;
        for x in 0..sw {
            let sx = x1 + (x * iw) / sw;
            let p = (sy * w + sx) * 3;
            lab[y * sw + x] = rgb_to_cv_lab(rgb[p], rgb[p + 1], rgb[p + 2]);
        }
    }

    let mut ch0 = Vec::new();
    let mut ch1 = Vec::new();
    let mut ch2 = Vec::new();
    let bx0 = (sw as f32 * 0.08) as usize;
    let bx1 = (sw as f32 * 0.92) as usize;
    for y in 0..4.min(sh) {
        for x in bx0..bx1 {
            let l = lab[y * sw + x];
            ch0.push(l[0]);
            ch1.push(l[1]);
            ch2.push(l[2]);
        }
    }
    let by0 = (sh as f32 * 0.06) as usize;
    let by1 = (sh as f32 * 0.75) as usize;
    for y in by0..by1 {
        for x in (0..3.min(sw)).chain((sw.saturating_sub(3).max(4).min(sw))..sw) {
            let l = lab[y * sw + x];
            ch0.push(l[0]);
            ch1.push(l[1]);
            ch2.push(l[2]);
        }
    }

    let q20 = [percentile_f32(&ch0, 20.0), percentile_f32(&ch1, 20.0), percentile_f32(&ch2, 20.0)];
    let q50 = [percentile_f32(&ch0, 50.0), percentile_f32(&ch1, 50.0), percentile_f32(&ch2, 50.0)];
    let q80 = [percentile_f32(&ch0, 80.0), percentile_f32(&ch1, 80.0), percentile_f32(&ch2, 80.0)];

    let mut prior_small = vec![0.0f32; sw * sh];
    let hw = (sw as f32 * 0.5).max(1.0);
    let cy_c = sh as f32 * 0.44;
    let cy_s = (sh as f32 * 0.52).max(1.0);

    for y in 0..sh {
        let cy_n = (y as f32 - cy_c) / cy_s;
        for x in 0..sw {
            let l = lab[y * sw + x];
            let min_d = dist3(l, q20).min(dist3(l, q50)).min(dist3(l, q80));
            let color_fg = ((min_d - 19.0) / 30.0).clamp(0.0, 1.0) * 255.0;
            let cx_n = (x as f32 - hw) / hw;
            let spatial = (1.12 - 0.35 * (cx_n * cx_n + cy_n * cy_n)).clamp(0.35, 1.0);
            prior_small[y * sw + x] = (color_fg * spatial).clamp(0.0, 255.0);
        }
    }

    // Re-escalar bilinealmente prior_small -> (iw, ih) y suavizar
    let mut prior_inner = vec![0.0f32; iw * ih];
    let sx_ratio = (sw - 1) as f32 / (iw - 1).max(1) as f32;
    let sy_ratio = (sh - 1) as f32 / (ih - 1).max(1) as f32;
    for y in 0..ih {
        let fy = y as f32 * sy_ratio;
        let y0 = fy.floor() as usize;
        let y1 = (y0 + 1).min(sh - 1);
        let wy = fy - y0 as f32;
        for x in 0..iw {
            let fx = x as f32 * sx_ratio;
            let x0 = fx.floor() as usize;
            let x1 = (x0 + 1).min(sw - 1);
            let wx = fx - x0 as f32;
            let top = prior_small[y0 * sw + x0] * (1.0 - wx) + prior_small[y0 * sw + x1] * wx;
            let bot = prior_small[y1 * sw + x0] * (1.0 - wx) + prior_small[y1 * sw + x1] * wx;
            prior_inner[y * iw + x] = top * (1.0 - wy) + bot * wy;
        }
    }
    let prior_smooth = gaussian_blur_f32(&prior_inner, iw, ih, 3, 1.6);

    let mut subj_full = vec![0.0f32; w * h];
    let mut subj_bin = vec![0u8; w * h];
    for y in 0..ih {
        for x in 0..iw {
            let v = ((prior_smooth[y * iw + x] - 78.0) / 76.0).clamp(0.0, 1.0) * 255.0;
            let idx = (y1 + y) * w + (x1 + x);
            subj_full[idx] = v;
            if v > 110.0 {
                subj_bin[idx] = 255;
            }
        }
    }

    let dil = morph_dilate_u8(&subj_bin, w, h, 2);
    let ero = morph_erode_u8(&subj_bin, w, h, 2);
    let rim_raw: Vec<f32> = dil
        .iter()
        .zip(ero.iter())
        .map(|(&d, &e)| d.saturating_sub(e) as f32)
        .collect();
    let rim_full = gaussian_blur_f32(&rim_raw, w, h, 1, 0.8);

    (subj_full, rim_full)
}

#[inline]
fn dist3(a: [f32; 3], b: [f32; 3]) -> f32 {
    let d0 = a[0] - b[0];
    let d1 = a[1] - b[1];
    let d2 = a[2] - b[2];
    (d0 * d0 + d1 * d1 + d2 * d2).sqrt()
}

/// Punto de entrada principal: compone máscara foil Nivel-1 uint8 (`360 x 504`) desde buffer RGBA8888.
pub fn compose_foil_mask_from_rgba(
    rgba: &[u8],
    width: usize,
    height: usize,
    stride: usize,
    profile_key: &str,
    rarity: Option<&str>,
    especial_type: Option<&str>,
    stage: Option<&str>,
    _set_id: Option<&str>,
    use_ai: bool,
) -> Option<Vec<u8>> {
    // Nivel-2 (rembg / GrabCut) se ejecuta en el worker asíncrono Python
    if use_ai || profile_key.is_empty() || profile_key == "matte_none" {
        return None;
    }

    let w = CANONICAL_W;
    let h = CANONICAL_H;
    let rgb = rgba_to_rgb_resized(rgba, width, height, stride, w, h)?;

    let (art_rect, prom, _sides, is_windowed) = detect_art_window(&rgb, w, h);
    let archetype = resolve_effective_archetype(profile_key, is_windowed, rarity, prom);
    if archetype == "none" {
        return Some(vec![0u8; w * h]);
    }

    let has_silver_border = detect_silver_holo_border(&rgb, w, h);
    let evo_rect = detect_evolution_box_rect(is_windowed, art_rect, w, h, stage, especial_type);
    let ui_mask = detect_opaque_ui_mask(&rgb, w, h, is_windowed, art_rect, rarity, especial_type, stage);
    let (x1, y1, x2, y2) = art_rect;

    let mut foil = vec![0.0f32; w * h];

    match archetype {
        "art_window_bg" => {
            if has_silver_border {
                let bx = ((w as f32 * 0.036) as usize).max(8);
                let by = ((h as f32 * 0.028) as usize).max(10);
                for y in 0..h {
                    for x in 0..w {
                        if y < by || y >= h - by || x < bx || x >= w - bx {
                            foil[y * w + x] = 185.0;
                        }
                    }
                }
            }
            let (subj_win, cw, ch) = compute_window_subject(&rgb, w, art_rect);
            let subj_bin: Vec<u8> = subj_win.iter().map(|&v| if v > 115.0 { 255 } else { 0 }).collect();
            let dil = morph_dilate_u8(&subj_bin, cw, ch, 2);
            let rim_raw: Vec<f32> = dil
                .iter()
                .zip(subj_bin.iter())
                .map(|(&d, &s)| d.saturating_sub(s) as f32)
                .collect();
            let rim_w = gaussian_blur_f32(&rim_raw, cw, ch, 1, 0.7);

            for y in 0..ch {
                for x in 0..cw {
                    let s_norm = (subj_win[y * cw + x] / 255.0).clamp(0.0, 1.0);
                    let base = 255.0 * (1.0 - s_norm) + 14.0 * s_norm;
                    let rim = (rim_w[y * cw + x] / 255.0) * 75.0;
                    foil[(y1 + y) * w + (x1 + x)] = base.max(rim);
                }
            }
            paint_evo_mask_f32(&mut foil, w, evo_rect, is_windowed, art_rect, 0.0);
            return Some(foil.into_iter().map(|v| v.clamp(0.0, 255.0) as u8).collect());
        }
        "reverse_frame" => {
            let bx = ((w as f32 * 0.042) as usize).max(8);
            let by = ((h as f32 * 0.032) as usize).max(10);
            if has_silver_border {
                foil.fill(205.0);
            }
            for y in by..(h - by) {
                for x in bx..(w - bx) {
                    foil[y * w + x] = 245.0;
                }
            }
            for y in y1.saturating_sub(1)..(y2 + 1).min(h) {
                for x in x1.saturating_sub(1)..(x2 + 1).min(w) {
                    foil[y * w + x] = 0.0;
                }
            }
            paint_evo_mask_f32(&mut foil, w, evo_rect, is_windowed, art_rect, 0.0);
        }
        "splash_hybrid" => {
            if has_silver_border
                || matches!(profile_key, "shiny_radiant" | "prism_star" | "classic_gold_break")
            {
                let bx = ((w as f32 * 0.036) as usize).max(8);
                let by = ((h as f32 * 0.028) as usize).max(10);
                for y in 0..h {
                    for x in 0..w {
                        if y < by || y >= h - by || x < bx || x >= w - bx {
                            foil[y * w + x] = 215.0;
                        }
                    }
                }
            }
            if profile_key == "amazing_rare" {
                let cx_a = (x1 + x2) as f32 * 0.5;
                let cy_a = (y1 + y2) as f32 * 0.5;
                let rw = ((x2 - x1) as f32 * 0.64).max(1.0);
                let rh = ((y2 - y1) as f32 * 0.64).max(1.0);
                for y in 0..h {
                    let dy = (y as f32 - cy_a) / rh;
                    for x in 0..w {
                        let dx = (x as f32 - cx_a) / rw;
                        let dist = (dx * dx + dy * dy).sqrt();
                        let splash = (1.0 - (dist - 0.72) / 0.42).clamp(0.0, 1.0) * 135.0;
                        let idx = y * w + x;
                        if splash > foil[idx] {
                            foil[idx] = splash;
                        }
                    }
                }
            }
            let (subj_win, cw, ch) = compute_window_subject(&rgb, w, art_rect);
            for y in 0..ch {
                for x in 0..cw {
                    let s_norm = (subj_win[y * cw + x] / 255.0).clamp(0.0, 1.0);
                    foil[(y1 + y) * w + (x1 + x)] = 255.0 * (1.0 - 0.90 * s_norm);
                }
            }
            paint_evo_mask_f32(&mut foil, w, evo_rect, is_windowed, art_rect, 0.0);
        }
        _ => {
            // Full Art / SIR / Etched
            let (subj_full, rim_full) = compute_fullart_subject_and_rim(&rgb, w, h);
            let interior_val = if matches!(
                profile_key,
                "illustration_rare" | "special_illustration_rare" | "double_rare_ex_v"
            ) {
                22.0f32
            } else {
                55.0f32
            };
            foil.par_iter_mut().enumerate().for_each(|(i, f)| {
                let s_norm = (subj_full[i] / 255.0).clamp(0.0, 1.0);
                let r_norm = (rim_full[i] / 255.0).clamp(0.0, 1.0);
                *f = (255.0 * (1.0 - s_norm) + interior_val * s_norm).max(r_norm * 215.0);
            });
        }
    }

    // Bloquear tipografía/iconos UI opacos
    let out: Vec<u8> = foil
        .par_iter()
        .zip(ui_mask.par_iter())
        .map(|(&f, &u)| {
            let ui_block = 1.0 - (u / 255.0).clamp(0.0, 1.0);
            (f * ui_block).clamp(0.0, 255.0) as u8
        })
        .collect();

    Some(out)
}
