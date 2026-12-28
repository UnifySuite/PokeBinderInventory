"""Renderizador GPU (QOpenGLWidget + GLSL) para el visor 3D interactivo de cartas.

Descarga la perspectiva 3D, sombra suave, canto físico de cartón, bordes redondeados
anti-aliased, los 21 perfiles holográficos y la iluminación anisotrópica del mapa de
relieve grabado (etch normal map) directamente a la tarjeta gráfica.

Si OpenGL no está disponible (por ejemplo, en modo ``offscreen`` o GPUs sin soporte),
informa el fallo de forma silenciosa para que ``InteractiveCard3DWidget`` continúe con
el renderizador ``QPainter`` de respaldo sin interrumpir al usuario.
"""

from __future__ import annotations

import array
import math
import os
from typing import Optional

from PyQt6.QtCore import QByteArray, QPointF, Qt
from PyQt6.QtGui import (
    QColor,
    QImage,
    QMatrix4x4,
    QOffscreenSurface,
    QOpenGLContext,
    QPixmap,
    QSurfaceFormat,
    QVector2D,
    QVector3D,
    QVector4D,
)
from PyQt6.QtOpenGL import (
    QOpenGLBuffer,
    QOpenGLFramebufferObject,
    QOpenGLFramebufferObjectFormat,
    QOpenGLShader,
    QOpenGLShaderProgram,
    QOpenGLTexture,
    QOpenGLVersionFunctionsFactory,
    QOpenGLVersionProfile,
)

try:
    import numpy as _np
except Exception:
    _np = None

# Mapeo determinista de los 21 perfiles holográficos a enteros para el Fragment Shader
PROFILE_TO_ID: dict[str, int] = {
    "matte_none": 0,
    "reverse_holo": 1,
    "rare_holo": 2,
    "double_rare_ex_v": 3,
    "vmax_kinetic": 4,
    "vstar_aura": 5,
    "full_art_etched": 6,
    "illustration_rare": 7,
    "special_illustration_rare": 8,
    "rainbow_hyper": 9,
    "gold_secret": 10,
    "shiny_radiant": 11,
    "ace_spec": 12,
    "prism_star": 13,
    "amazing_rare": 14,
    "classic_gold_break": 15,
    "cosmo_holo": 16,
    "pokeball_holo": 17,
    "masterball_holo": 18,
    "cracked_ice": 19,
    "confetti_holo": 20,
}

# Intensidad del relieve grabado (etch) por perfil — idéntica a card_holo_effects.py
ETCH_STRENGTH_BY_PROFILE: dict[str, float] = {
    "special_illustration_rare": 0.84,
    "full_art_etched": 0.78,
    "vmax_kinetic": 0.74,
    "rainbow_hyper": 0.78,
    "gold_secret": 0.80,
    "classic_gold_break": 0.68,
    "vstar_aura": 0.64,
    "shiny_radiant": 0.66,
    "ace_spec": 0.68,
    "prism_star": 0.62,
    "amazing_rare": 0.60,
    "pokeball_holo": 0.66,
    "masterball_holo": 0.72,
    "illustration_rare": 0.36,
    "double_rare_ex_v": 0.34,
    "reverse_holo": 0.32,
}

# Constantes OpenGL estándar (evitan depender de PyOpenGL)
_GL_COLOR_BUFFER_BIT = 0x00004000
_GL_BLEND = 0x0BE2
_GL_DEPTH_TEST = 0x0B71
_GL_CULL_FACE = 0x0B44
_GL_ONE = 1
_GL_ONE_MINUS_SRC_ALPHA = 0x0303
_GL_TRIANGLES = 0x0004
_GL_FLOAT = 0x1406


def is_gpu_renderer_allowed() -> bool:
    """Indica si el entorno permite inicializar el renderizador GPU OpenGL."""
    if os.environ.get("POKEBINDER_DISABLE_GPU_SHADERS", "").strip().lower() in ("1", "true", "yes"):
        return False
    platform = os.environ.get("QT_QPA_PLATFORM", "").strip().lower()
    if platform in ("offscreen", "minimal", "minimalegl"):
        return False
    return True


# ---------------------------------------------------------------------------
# Shaders GLSL 120 (compatibles con OpenGL 2.1+ en Intel, AMD y NVIDIA)
# ---------------------------------------------------------------------------

_VERTEX_SHADER_SRC = """#version 120
attribute vec2 aPos;
attribute vec2 aUv;

uniform mat4 uMvp;

varying vec2 vUv;

void main() {
    vUv = aUv;
    gl_Position = uMvp * vec4(aPos, 0.0, 1.0);
}
"""

_SOLID_FRAGMENT_SHADER_SRC = """#version 120
varying vec2 vUv;

uniform vec2 uQuadSize;
uniform vec2 uRectSize;
uniform float uCornerRadius;
uniform vec4 uColor;
uniform vec4 uBorderColor;
uniform float uBorderWidth;
uniform float uSoftness;

float sdRoundedBox(vec2 p, vec2 b, float r) {
    vec2 q = abs(p) - (b - vec2(r));
    return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
}

void main() {
    vec2 p = (vUv - vec2(0.5)) * uQuadSize;
    float d = sdRoundedBox(p, uRectSize * 0.5, uCornerRadius);
    float alpha = 1.0 - smoothstep(-uSoftness, uSoftness, d);
    if (alpha <= 0.002) {
        discard;
    }

    vec3 rgb = uColor.rgb;
    float outA = uColor.a * alpha;

    if (uBorderWidth > 0.01 && uBorderColor.a > 0.001) {
        float borderBand = smoothstep(-uBorderWidth - 0.8, -uBorderWidth + 0.4, d) * alpha;
        rgb = mix(rgb, uBorderColor.rgb, borderBand * uBorderColor.a);
    }

    // Salida premultiplicada para composición limpia sobre el FBO de QOpenGLWidget
    gl_FragColor = vec4(rgb * outA, outA);
}
"""

_CARD_FRAGMENT_SHADER_SRC = """#version 120
varying vec2 vUv;

uniform sampler2D uCardTex;
uniform sampler2D uFoilMaskTex;
uniform sampler2D uEtchTex;

uniform vec2 uCardSize;
uniform float uCornerRadius;
uniform float uPixelAA;
uniform vec2 uTilt;       // (nx, ny) en [-1, 1]
uniform float uTiltMag;   // tilt en [0, 1]
uniform int uProfileId;   // 0..20
uniform float uEtchStrength;
uniform float uIsBack;
uniform float uHasFoilMask;
uniform float uHasEtch;

const float PI = 3.14159265;
const float TAU = 6.28318530;

float sdRoundedBox(vec2 p, vec2 b, float r) {
    vec2 q = abs(p) - (b - vec2(r));
    return length(max(q, 0.0)) + min(max(q.x, q.y), 0.0) - r;
}

float hash12(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * 0.1031);
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.x + p3.y) * p3.z);
}

vec2 hash22(vec2 p) {
    vec3 p3 = fract(vec3(p.xyx) * vec3(0.1031, 0.1030, 0.0973));
    p3 += dot(p3, p3.yzx + 33.33);
    return fract((p3.xx + p3.yz) * p3.zy);
}

float sdSegment(vec2 p, vec2 a, vec2 b) {
    vec2 pa = p - a;
    vec2 ba = b - a;
    float h = clamp(dot(pa, ba) / max(dot(ba, ba), 1e-5), 0.0, 1.0);
    return length(pa - ba * h);
}

vec3 screenBlend(vec3 base, vec3 top) {
    return 1.0 - (1.0 - base) * (1.0 - clamp(top, 0.0, 1.0));
}

vec3 overlayBlend(vec3 base, vec3 top, float amt) {
    vec3 ov = mix(
        2.0 * base * top,
        1.0 - 2.0 * (1.0 - base) * (1.0 - top),
        step(0.5, base)
    );
    return mix(base, ov, clamp(amt, 0.0, 1.0));
}

vec3 rainbowSpectrum(float t) {
    float p = t * TAU;
    return clamp(0.55 + 0.45 * sin(vec3(p, p + 2.0944, p + 4.1888)), 0.0, 1.0);
}

float artWindowMask(vec2 uv) {
    // Ventana de ilustración aproximada de respaldo si no hay máscara externa
    vec2 p = uv - vec2(0.50, 0.315);
    vec2 b = vec2(0.42, 0.195);
    float d = sdRoundedBox(p, b, 0.012);
    return 1.0 - smoothstep(-0.004, 0.004, d);
}

float diagonalLines(vec2 uv, float freq, float shift, float thickness) {
    float s = fract((uv.x + uv.y * 0.85) * freq + shift);
    return 1.0 - smoothstep(0.0, thickness, abs(s - 0.5));
}

float crossSparkleGrid(vec2 uv, vec2 grid, vec2 tilt, float phaseScale) {
    vec2 g = uv * grid;
    vec2 id = floor(g);
    vec2 f = fract(g) - 0.5;
    vec2 rnd = hash22(id + vec2(17.3, 9.1));
    vec2 offset = (rnd - 0.5) * 0.48;
    vec2 d = f - offset;
    float tw = 0.5 + 0.5 * sin(rnd.x * TAU + tilt.x * phaseScale - tilt.y * (phaseScale * 0.85));
    float gate = smoothstep(0.52, 0.96, tw);
    float core = exp(-dot(d, d) * 140.0);
    float armX = exp(-abs(d.y) * 58.0) * exp(-abs(d.x) * 9.5);
    float armY = exp(-abs(d.x) * 58.0) * exp(-abs(d.y) * 9.5);
    return gate * clamp(core + 0.65 * (armX + armY), 0.0, 1.0);
}

float stardustDots(vec2 uv, vec2 grid, vec2 tilt) {
    vec2 g = uv * grid;
    vec2 id = floor(g);
    vec2 f = fract(g) - 0.5;
    vec2 rnd = hash22(id + vec2(31.7, 53.2));
    vec2 d = f - (rnd - 0.5) * 0.62;
    float r = 0.045 + 0.055 * rnd.y;
    float dotMask = 1.0 - smoothstep(r * 0.4, r, length(d));
    float tw = 0.4 + 0.6 * (0.5 + 0.5 * sin(rnd.x * TAU + tilt.x * 3.8 + tilt.y * 3.2));
    return dotMask * tw;
}

vec4 evalVoronoiFacet(vec2 uv, vec2 cells, float jitter) {
    vec2 p = uv * cells;
    vec2 n = floor(p);
    vec2 f = fract(p);

    float minDist = 8.0;
    float secondDist = 8.0;
    vec2 bestId = vec2(0.0);

    for (int j = -1; j <= 1; j++) {
        for (int i = -1; i <= 1; i++) {
            vec2 g = vec2(float(i), float(j));
            vec2 id = n + g;
            vec2 o = 0.5 + (hash22(id) - 0.5) * jitter;
            vec2 r = g + o - f;
            float dist = dot(r, r);
            if (dist < minDist) {
                secondDist = minDist;
                minDist = dist;
                bestId = id;
            } else if (dist < secondDist) {
                secondDist = dist;
            }
        }
    }
    float edge = clamp(sqrt(secondDist) - sqrt(minDist), 0.0, 1.0);
    return vec4(bestId.x, bestId.y, edge, sqrt(minDist));
}

vec4 evalBallPattern(vec2 uv, vec2 tilt, float eff, bool isMaster) {
    vec2 beam = vec2(0.5 + 0.45 * tilt.x, 0.5 + 0.45 * tilt.y);
    float spotDist = length((uv - beam) * vec2(0.92, 1.15));
    float spot = clamp(1.0 - spotDist / 0.58, 0.0, 1.0);

    vec3 baseTint = isMaster ? vec3(0.85, 0.27, 0.94) : vec3(0.97, 0.44, 0.44);
    vec3 lineCol = isMaster ? vec3(0.96, 0.82, 1.0) : vec3(1.0, 0.89, 0.89);
    vec3 accentCol = isMaster ? vec3(0.91, 0.47, 0.98) : vec3(0.97, 0.44, 0.44);

    // Velo especular suave bajo el foco
    vec3 col = mix(baseTint * 0.22, vec3(0.95, 0.95, 1.0) * 0.30, spot * spot) * spot * eff;
    float alpha = 0.28 * spot * eff;

    // Rejilla escalonada de 5x7
    vec2 grid = vec2(5.0, 7.0);
    vec2 guv = uv * grid;
    float row = floor(guv.y);
    guv.x += mod(row, 2.0) * 0.5;
    vec2 cell = fract(guv) - 0.5;
    // Compensar aspecto 2.5:3.5 para círculos perfectos
    vec2 p = vec2(cell.x, cell.y * 1.0);

    float vis = max(0.10, 1.0 - spotDist / 0.55) * eff;
    float rBall = 0.37;
    float rBtn = rBall * 0.26;
    float lw = 0.028;

    float dOuter = abs(length(p) - rBall);
    float outerRing = 1.0 - smoothstep(lw * 0.6, lw * 1.35, dOuter);

    float dBtn = abs(length(p) - rBtn);
    float btnRing = 1.0 - smoothstep(lw * 0.6, lw * 1.35, dBtn);

    float btnCore = 1.0 - smoothstep(rBtn * 0.36, rBtn * 0.56, length(p));

    float eqLine = (1.0 - smoothstep(lw * 0.55, lw * 1.25, abs(p.y)))
                 * step(rBtn, abs(p.x))
                 * step(abs(p.x), rBall);

    float stroke = max(max(outerRing, btnRing), eqLine);
    float accent = btnCore;

    if (isMaster) {
        // Cápsulas superiores características de Master Ball (Y positivo apunta hacia abajo en vUv)
        vec2 cL = (p - vec2(-rBall * 0.46, -rBall * 0.44)) / vec2(rBall * 0.17, rBall * 0.12);
        vec2 cR = (p - vec2( rBall * 0.46, -rBall * 0.44)) / vec2(rBall * 0.17, rBall * 0.12);
        float capL = 1.0 - smoothstep(0.75, 1.05, length(cL));
        float capR = 1.0 - smoothstep(0.75, 1.05, length(cR));
        accent = max(accent, max(capL, capR));

        // Letra 'M' geométrica en la mitad superior
        vec2 m0 = vec2(-0.30, -0.30) * rBall;
        vec2 m1 = vec2(-0.30, -0.66) * rBall;
        vec2 m2 = vec2( 0.00, -0.40) * rBall;
        vec2 m3 = vec2( 0.30, -0.66) * rBall;
        vec2 m4 = vec2( 0.30, -0.30) * rBall;
        float dM = min(
            min(sdSegment(p, m0, m1), sdSegment(p, m1, m2)),
            min(sdSegment(p, m2, m3), sdSegment(p, m3, m4))
        );
        float mStroke = 1.0 - smoothstep(lw * 0.55, lw * 1.25, dM);
        stroke = max(stroke, mStroke);
    }

    vec3 patCol = lineCol * stroke * 0.85 + accentCol * accent * 0.72;
    float patA = clamp((stroke * 0.82 + accent * 0.65) * vis, 0.0, 0.90);
    col += patCol * vis;
    alpha = clamp(max(alpha, patA), 0.0, 0.92);
    return vec4(col, alpha);
}

vec4 evalHoloEffect(int pid, vec2 uv, vec2 tilt, float tiltMag) {
    float nx = tilt.x;
    float ny = tilt.y;
    float eff = 0.25 + 0.75 * tiltMag;

    // 0: matte_none (se maneja aparte)
    if (pid == 0) {
        return vec4(0.0);
    }

    // 1: reverse_holo
    if (pid == 1) {
        float region = (uHasFoilMask > 0.5) ? 1.0 : (1.0 - artWindowMask(uv));
        float t = fract((uv.x * 0.9 + uv.y * 0.7 + nx * 0.7 + ny * 0.35) * 0.85);
        float tri = abs(t * 2.0 - 1.0);
        vec3 foil = mix(vec3(0.58, 0.64, 0.72), vec3(0.97, 0.98, 1.0), smoothstep(0.0, 0.6, tri));
        foil = mix(foil, vec3(0.73, 0.90, 0.99), smoothstep(0.6, 1.0, tri));
        float lines = diagonalLines(uv, 32.0, (nx - ny) * 0.5, 0.16);
        float beamPos = 0.5 + 0.42 * (nx - ny * 0.5);
        float beam = exp(-pow((uv.x + uv.y * 0.35 - beamPos - 0.17) / 0.14, 2.0));
        vec3 col = foil * (0.34 * eff) + vec3(0.97, 0.98, 1.0) * (lines * 0.18 + beam * 0.48) * eff;
        float a = clamp((0.36 + lines * 0.18 + beam * 0.45) * eff, 0.0, 0.88) * region;
        return vec4(col * region, a);
    }

    // 2: rare_holo
    if (pid == 2) {
        float region = (uHasFoilMask > 0.5) ? 1.0 : artWindowMask(uv);
        float effR = 0.22 + 0.78 * tiltMag;
        float t = (uv.x + uv.y * 0.18) * 1.2 + nx * 0.85;
        vec3 prism = mix(vec3(0.85, 0.90, 0.96), rainbowSpectrum(t * 0.55), 0.58);
        float beamCenter = 0.5 + 0.45 * nx;
        float vBands = pow(0.5 + 0.5 * cos(uv.x * 9.0 * TAU), 3.0);
        float vEnv = clamp(1.0 - abs(uv.x - beamCenter) / 0.38, 0.0, 1.0);
        float vBeam = vBands * vEnv;
        vec3 col = prism * (0.34 * effR) + vec3(1.0) * (vBeam * 0.50 * effR);
        float a = clamp((0.34 + vBeam * 0.48) * effR, 0.0, 0.88) * region;
        return vec4(col * region, a);
    }

    // 3: double_rare_ex_v
    if (pid == 3) {
        vec3 wash = mix(vec3(0.22, 0.74, 0.97), vec3(0.51, 0.55, 0.97), uv.y);
        float pos1 = 0.5 + 0.45 * (nx - ny * 0.6);
        float b1 = exp(-pow((uv.x + uv.y * 0.45 - pos1 - 0.22) / 0.11, 2.0));
        float pos2 = 0.5 - 0.45 * (nx + ny * 0.6);
        float b2 = exp(-pow((uv.x - uv.y * 0.42 - pos2 + 0.21) / 0.085, 2.0));
        vec2 focus = vec2(0.5 + 0.32 * nx, 0.44 + 0.30 * ny);
        vec2 df = uv - focus;
        float halo = exp(-dot(df, df) * 28.0);
        float crossF = exp(-abs(df.y) * 52.0) * exp(-abs(df.x) * 5.2)
                     + exp(-abs(df.x) * 52.0) * exp(-abs(df.y) * 5.2);
        float sp = crossSparkleGrid(uv, vec2(4.0, 6.0), tilt, 4.2);
        vec3 col = wash * (0.18 * eff)
                 + vec3(0.88, 0.95, 1.0) * (b1 * 0.68 * eff)
                 + vec3(0.22, 0.74, 0.97) * (b2 * 0.56 * eff)
                 + vec3(1.0) * ((halo * 0.62 + crossF * 0.72 + sp * 0.65) * eff);
        float a = clamp((0.22 + b1 * 0.55 + b2 * 0.45 + halo * 0.55 + crossF * 0.6 + sp * 0.5) * eff, 0.0, 0.95);
        return vec4(col, a);
    }

    // 4: vmax_kinetic
    if (pid == 4) {
        float w = 0.5 + 0.5 * sin((uv.x * 3.5 + uv.y * 2.8 + nx * 2.5 + ny * 2.0));
        vec3 wave = mix(vec3(0.91, 0.47, 0.98), vec3(0.13, 0.83, 0.93), w);
        float phase = nx * 2.4 + ny * 1.6;
        float rippleY = uv.y * 20.0 + sin(uv.x * TAU * 2.0 + phase + floor(uv.y * 20.0) * 0.55) * 0.42;
        float ripple = 1.0 - smoothstep(0.0, 0.14, abs(fract(rippleY) - 0.5));
        float sp = crossSparkleGrid(uv, vec2(5.0, 7.0), tilt, 4.8);
        vec3 col = wave * (0.36 * eff) + mix(vec3(0.94, 0.67, 0.99), vec3(0.40, 0.91, 0.98), w) * (ripple * 0.30 * eff)
                 + vec3(0.99, 0.96, 1.0) * (sp * 0.75 * eff);
        float a = clamp((0.36 + ripple * 0.28 + sp * 0.55) * eff, 0.0, 0.92);
        return vec4(col, a);
    }

    // 5: vstar_aura
    if (pid == 5) {
        vec2 center = vec2(0.5 + 0.22 * nx, 0.46 + 0.22 * ny);
        vec2 d = (uv - center) * vec2(1.0, 1.4);
        float r = length(d);
        float ang = atan(d.y, d.x) - (nx * 0.28 + ny * 0.16);
        float rays = pow(0.5 + 0.5 * cos(ang * 16.0), 4.0) * smoothstep(0.95, 0.05, r);
        vec3 aura = mix(vec3(1.0, 0.98, 0.92), vec3(0.99, 0.88, 0.28), smoothstep(0.0, 0.30, r));
        aura = mix(aura, vec3(0.22, 0.74, 0.97), smoothstep(0.28, 0.65, r));
        float auraEnv = 1.0 - smoothstep(0.0, 0.88, r);
        float sp = crossSparkleGrid(uv, vec2(6.0, 8.0), tilt, 4.2);
        vec3 col = aura * (auraEnv * 0.58 * eff) + vec3(1.0, 0.94, 0.54) * (rays * 0.34 * eff)
                 + vec3(1.0, 0.98, 0.80) * (sp * 0.68 * eff);
        float a = clamp((auraEnv * 0.55 + rays * 0.32 + sp * 0.50) * eff, 0.0, 0.92);
        return vec4(col, a);
    }

    // 6: full_art_etched
    if (pid == 6) {
        float effF = 0.26 + 0.74 * tiltMag;
        float t = (uv.x + uv.y * 0.9) * 0.9 + nx * 0.75 + ny * 0.45;
        vec3 metal = mix(vec3(0.86, 0.91, 0.96), rainbowSpectrum(t * 0.55), 0.32);
        float l1 = diagonalLines(uv, 42.0, (nx - ny) * 0.5, 0.18);
        float l2 = diagonalLines(vec2(uv.x, 1.0 - uv.y), 31.0, (nx + ny) * 0.5, 0.16);
        float hatch = max(l1, l2 * 0.85);
        float beamPos = 0.5 + 0.46 * (nx - ny * 0.5);
        float beam = exp(-pow((uv.x + uv.y * 0.35 - beamPos - 0.17) / 0.13, 2.0));
        vec3 col = metal * (0.35 * effF) + vec3(1.0) * ((hatch * 0.26 + beam * 0.56) * effF);
        float a = clamp((0.35 + hatch * 0.25 + beam * 0.50) * effF, 0.0, 0.90);
        return vec4(col, a);
    }

    // 7: illustration_rare
    if (pid == 7) {
        float t = (uv.x + uv.y) * 0.65 + nx * 0.75 + ny * 0.75;
        vec3 pastel = mix(vec3(0.98, 0.88, 0.94), rainbowSpectrum(t * 0.5) * 0.42 + 0.58, 0.75);
        vec2 gpos = vec2(0.5 + 0.35 * nx, 0.5 + 0.35 * ny);
        float pearl = exp(-dot(uv - gpos, uv - gpos) * 5.2);
        float dust = stardustDots(uv, vec2(8.0, 11.0), tilt);
        vec3 col = pastel * (0.31 * eff) + vec3(1.0) * ((pearl * 0.36 + dust * 0.65) * eff);
        float a = clamp((0.30 + pearl * 0.32 + dust * 0.52) * eff, 0.0, 0.86);
        return vec4(col, a);
    }

    // 8: special_illustration_rare
    if (pid == 8) {
        float effS = 0.28 + 0.72 * tiltMag;
        float t = (uv.x + uv.y) * 0.8 + nx * 0.85 + ny * 0.85;
        vec3 aurora = mix(vec3(0.75, 0.52, 0.99), rainbowSpectrum(t * 0.65), 0.78);
        float etchL = diagonalLines(uv, 38.0, (nx - ny) * 0.5, 0.16);
        // Ribete prismático dorado-violeta en el perímetro
        float edgeD = min(min(uv.x, 1.0 - uv.x), min(uv.y, 1.0 - uv.y));
        float rim = (1.0 - smoothstep(0.012, 0.028, edgeD)) * smoothstep(0.002, 0.008, edgeD);
        vec3 rimCol = mix(vec3(0.99, 0.88, 0.28), vec3(0.66, 0.33, 0.97), 0.5 + 0.5 * sin((uv.x + uv.y + nx) * 5.0));
        float sp = crossSparkleGrid(uv, vec2(5.0, 7.0), tilt, 4.0);
        vec3 col = aurora * (0.37 * effS) + vec3(1.0, 0.95, 0.78) * (etchL * 0.22 * effS)
                 + rimCol * (rim * 0.80 * effS) + vec3(1.0, 0.98, 0.76) * (sp * 0.72 * effS);
        float a = clamp((0.37 + etchL * 0.20 + rim * 0.72 + sp * 0.55) * effS, 0.0, 0.94);
        return vec4(col, a);
    }

    // 9: rainbow_hyper
    if (pid == 9) {
        float effH = 0.28 + 0.72 * tiltMag;
        float t = (uv.x + uv.y) * 1.15 + nx * 1.15 + ny * 1.15;
        vec3 rb = rainbowSpectrum(t * 0.85);
        float l1 = diagonalLines(uv, 42.0, (nx - ny) * 0.5, 0.18);
        float l2 = diagonalLines(vec2(uv.x, 1.0 - uv.y), 31.0, (nx + ny) * 0.5, 0.16);
        float hatch = max(l1, l2 * 0.85);
        float beamPos = 0.5 + 0.45 * (nx - ny * 0.5);
        float beam = exp(-pow((uv.x + uv.y * 0.35 - beamPos - 0.17) / 0.13, 2.0));
        vec3 col = rb * (0.48 * effH) + vec3(1.0) * ((hatch * 0.26 + beam * 0.52) * effH);
        float a = clamp((0.48 + hatch * 0.24 + beam * 0.46) * effH, 0.0, 0.94);
        return vec4(col, a);
    }

    // 10: gold_secret
    if (pid == 10) {
        float effG = 0.28 + 0.72 * tiltMag;
        float t = 0.5 + 0.5 * sin((uv.x * 4.0 + uv.y * 3.4 + nx * 4.5 + ny * 2.5));
        vec3 gold = mix(vec3(0.96, 0.62, 0.04), vec3(0.99, 0.88, 0.28), t);
        gold = mix(gold, vec3(1.0, 0.98, 0.92), smoothstep(0.65, 1.0, t));
        float lines = diagonalLines(uv, 38.0, (nx - ny) * 0.5, 0.17);
        float beamPos = 0.5 + 0.44 * (nx - ny * 0.45);
        float beam = exp(-pow((uv.x + uv.y * 0.35 - beamPos - 0.17) / 0.14, 2.0));
        float sp = crossSparkleGrid(uv, vec2(5.0, 7.0), tilt, 4.4);
        vec3 col = gold * (0.46 * effG) + vec3(0.99, 0.88, 0.28) * (lines * 0.26 * effG)
                 + vec3(1.0, 0.98, 0.92) * ((beam * 0.58 + sp * 0.78) * effG);
        float a = clamp((0.46 + lines * 0.22 + beam * 0.50 + sp * 0.56) * effG, 0.0, 0.95);
        return vec4(col, a);
    }

    // 11: shiny_radiant
    if (pid == 11) {
        float effSh = 0.26 + 0.74 * tiltMag;
        vec2 g = uv * vec2(6.0, 8.0);
        vec2 id = floor(g);
        vec2 f = fract(g) - 0.5;
        float manhattan = abs(f.x) + abs(f.y);
        float diamondFill = 1.0 - smoothstep(0.45, 0.49, manhattan);
        float diamondEdge = 1.0 - smoothstep(0.0, 0.045, abs(manhattan - 0.47));
        vec2 centerUv = (id + 0.5) / vec2(6.0, 8.0);
        vec2 beam = vec2(0.5 + 0.45 * nx, 0.5 + 0.45 * ny);
        float dist = length((centerUv - beam) * vec2(1.0, 1.1));
        float strength = clamp(1.0 - dist / 0.58, 0.0, 1.0) * effSh;
        float checker = mod(id.x + id.y, 2.0);
        vec3 fillCol = mix(vec3(0.73, 0.90, 0.99), vec3(0.88, 0.95, 1.0), checker);
        float sp = crossSparkleGrid(uv, vec2(6.0, 8.0), tilt, 4.6) * smoothstep(0.35, 0.85, strength);
        vec3 col = fillCol * (diamondFill * (0.09 + 0.36 * strength) * effSh)
                 + vec3(0.88, 0.95, 1.0) * (diamondEdge * (0.16 + 0.44 * strength) * effSh)
                 + vec3(1.0) * (sp * 0.82);
        float a = clamp((diamondFill * (0.10 + 0.36 * strength) + diamondEdge * 0.35 * strength + sp * 0.60) * effSh, 0.0, 0.92);
        return vec4(col, a);
    }

    // 12: ace_spec
    if (pid == 12) {
        float effA = 0.28 + 0.72 * tiltMag;
        float t = 0.5 + 0.5 * sin((uv.x * 4.5 + uv.y * 2.5 + nx * 4.0 + ny * 2.0));
        vec3 neon = mix(vec3(0.93, 0.28, 0.60), vec3(0.96, 0.25, 0.37), t);
        neon = mix(neon, vec3(0.99, 0.64, 0.69), smoothstep(0.7, 1.0, t));
        float beamU = 0.5 + 0.45 * (nx - ny * 0.4);
        float slant = uv.x + uv.y * 0.38;
        float stripes = smoothstep(0.45, 0.88, 0.5 + 0.5 * sin(slant * 10.0 * PI));
        float sEnv = max(0.18, 1.0 - abs(slant - beamU - 0.18) / 0.45);
        float beam = exp(-pow((slant - beamU - 0.19) / 0.12, 2.0));
        vec3 col = neon * (0.42 * effA) + vec3(0.96, 0.25, 0.45) * (stripes * sEnv * 0.42 * effA)
                 + vec3(0.99, 0.95, 0.97) * (beam * 0.58 * effA);
        float a = clamp((0.42 + stripes * sEnv * 0.36 + beam * 0.50) * effA, 0.0, 0.94);
        return vec4(col, a);
    }

    // 13: prism_star
    if (pid == 13) {
        float effP = 0.28 + 0.72 * tiltMag;
        vec4 vor = evalVoronoiFacet(uv, vec2(4.0, 6.0), 0.72);
        float ang = hash12(vor.xy + vec2(13.0, 43.0)) * TAU;
        vec2 fNorm = vec2(cos(ang), sin(ang));
        vec2 dir = (abs(nx) + abs(ny) > 0.05) ? vec2(nx, ny) : vec2(0.45, -0.35);
        float refractVal = max(0.08, 0.45 + 0.65 * dot(fNorm, dir)) * effP;
        float hue = hash12(vor.xy + vec2(7.0, 19.0)) + (nx + 1.0) * 0.35;
        vec3 facetCol = rainbowSpectrum(hue);
        float edge = 1.0 - smoothstep(0.0, 0.045, vor.z);
        vec3 col = facetCol * (0.52 * refractVal) + vec3(1.0) * (edge * 0.38 * refractVal);
        float a = clamp((0.50 * refractVal + edge * 0.34 * refractVal), 0.0, 0.90);
        return vec4(col, a);
    }

    // 14: amazing_rare
    if (pid == 14) {
        float effAm = 0.28 + 0.72 * tiltMag;
        vec3 acc = vec3(0.0);
        float aAcc = 0.0;
        vec2 p0 = vec2(0.24 + nx * 0.08, 0.28 - ny * 0.08);
        vec2 p1 = vec2(0.76 - nx * 0.08, 0.25 + ny * 0.08);
        vec2 p2 = vec2(0.52 + nx * 0.08, 0.46 - ny * 0.08);
        vec2 p3 = vec2(0.22 - nx * 0.08, 0.64 + ny * 0.08);
        vec2 p4 = vec2(0.78 + nx * 0.08, 0.68 - ny * 0.08);
        vec2 p5 = vec2(0.48 - nx * 0.08, 0.82 + ny * 0.08);

        float s0 = exp(-dot(uv - p0, uv - p0) * 16.0);
        float s1 = exp(-dot(uv - p1, uv - p1) * 18.0);
        float s2 = exp(-dot(uv - p2, uv - p2) * 14.0);
        float s3 = exp(-dot(uv - p3, uv - p3) * 16.0);
        float s4 = exp(-dot(uv - p4, uv - p4) * 15.0);
        float s5 = exp(-dot(uv - p5, uv - p5) * 17.0);

        acc += vec3(0.02, 0.71, 0.83) * s0;
        acc += vec3(0.96, 0.25, 0.37) * s1;
        acc += vec3(0.96, 0.62, 0.04) * s2;
        acc += vec3(0.66, 0.33, 0.97) * s3;
        acc += vec3(0.13, 0.77, 0.37) * s4;
        acc += vec3(0.22, 0.74, 0.97) * s5;
        aAcc = clamp((s0 + s1 + s2 + s3 + s4 + s5) * 0.48, 0.0, 0.86);

        float dots = stardustDots(uv, vec2(7.0, 10.0), tilt);
        vec3 dotCol = rainbowSpectrum(uv.x * 1.5 + uv.y * 1.2 + nx * 0.5);
        vec3 col = (acc * 0.55 + dotCol * dots * 0.65) * effAm;
        float a = clamp((aAcc + dots * 0.45) * effAm, 0.0, 0.92);
        return vec4(col, a);
    }

    // 15: classic_gold_break
    if (pid == 15) {
        float effB = 0.26 + 0.74 * tiltMag;
        float barIdx = floor(uv.y * 16.0);
        float barF = fract(uv.y * 16.0);
        float barMask = 1.0 - smoothstep(0.78, 0.86, barF);
        float vc = (barIdx + 0.5) / 16.0;
        float beamV = 0.5 + 0.45 * ny;
        float strength = max(0.18, 1.0 - abs(vc - beamV) / 0.45) * effB;
        float shiftStop = clamp(0.5 + 0.35 * nx, 0.15, 0.85);
        float hGlow = exp(-pow((uv.x - shiftStop) / 0.28, 2.0));
        vec3 cBronze = vec3(0.71, 0.33, 0.04);
        vec3 cGold = vec3(0.96, 0.62, 0.04);
        vec3 cShine = vec3(1.0, 0.95, 0.78);
        vec3 midCol = (mod(barIdx, 2.0) < 0.5) ? cShine : cGold;
        vec3 col = mix(cBronze, midCol, hGlow) * (0.58 * strength * barMask);
        float a = clamp((0.34 + 0.36 * hGlow) * strength * barMask, 0.0, 0.90);
        return vec4(col, a);
    }

    // 16: cosmo_holo
    if (pid == 16) {
        float effC = 0.26 + 0.74 * tiltMag;
        vec2 beam = vec2(0.5 + 0.44 * nx, 0.5 + 0.44 * ny);
        vec3 acc = vec3(0.0);
        float aAcc = 0.0;

        // Dos capas de orbes y anillos bokeh iridiscentes
        for (int layer = 0; layer < 2; layer++) {
            float sc = (layer == 0) ? 5.0 : 7.5;
            vec2 g = uv * vec2(sc, sc * 1.35) + vec2(float(layer) * 3.7, float(layer) * 2.1);
            vec2 id = floor(g);
            vec2 f = fract(g) - 0.5;
            vec2 rnd = hash22(id + vec2(101.0 * float(layer + 1), 203.0));
            vec2 center = (rnd - 0.5) * 0.45;
            vec2 cellUv = (id + 0.5 + center) / vec2(sc, sc * 1.35);
            float distBeam = length((cellUv - beam) * vec2(1.0, 0.9));
            float strength = max(0.08, 1.0 - distBeam / 0.58) * effC;
            float rad = 0.18 + 0.20 * rnd.x;
            float d = length(f - center);
            vec3 orbCol = rainbowSpectrum(rnd.y + (nx + 1.0) * 0.25);
            bool isRing = mod(id.x + id.y + float(layer), 3.0) < 0.5;
            if (isRing) {
                float ring = 1.0 - smoothstep(0.02, 0.055, abs(d - rad));
                acc += orbCol * ring * strength * 0.72;
                aAcc = max(aAcc, ring * strength * 0.68);
            } else {
                float orb = 1.0 - smoothstep(0.0, rad, d);
                vec3 fill = mix(orbCol, vec3(1.0), orb * 0.55);
                acc += fill * orb * strength * 0.60;
                aAcc = max(aAcc, orb * strength * 0.55);
            }
        }
        float beamPos = 0.5 + 0.42 * (nx - ny * 0.4);
        float beamGlow = exp(-pow((uv.x + uv.y * 0.35 - beamPos - 0.17) / 0.16, 2.0));
        acc += vec3(0.88, 0.91, 1.0) * (beamGlow * 0.28 * effC);
        float a = clamp(max(aAcc, beamGlow * 0.28 * effC), 0.0, 0.90);
        return vec4(acc, a);
    }

    // 17: pokeball_holo
    if (pid == 17) {
        return evalBallPattern(uv, tilt, 0.26 + 0.74 * tiltMag, false);
    }

    // 18: masterball_holo
    if (pid == 18) {
        return evalBallPattern(uv, tilt, 0.26 + 0.74 * tiltMag, true);
    }

    // 19: cracked_ice
    if (pid == 19) {
        float effI = 0.26 + 0.74 * tiltMag;
        vec4 vor = evalVoronoiFacet(uv, vec2(5.0, 7.0), 0.85);
        float ang = hash12(vor.xy + vec2(31.0, 74.0)) * TAU;
        vec2 fNorm = vec2(cos(ang), sin(ang));
        vec2 dir = (abs(nx) + abs(ny) > 0.05) ? vec2(nx, ny) : vec2(0.35, 0.45);
        float align = max(0.0, dot(fNorm, dir));
        float glint = (0.12 + 0.88 * pow(align, 1.3)) * effI;
        float kind = mod(floor(vor.x + vor.y * 2.0), 3.0);
        vec3 iceCol = (kind < 0.5)
            ? vec3(0.88, 0.95, 1.0)
            : ((kind < 1.5) ? vec3(0.40, 0.91, 0.98) : vec3(0.77, 0.71, 0.99));
        float edge = 1.0 - smoothstep(0.0, 0.04, vor.z);
        vec3 col = iceCol * (0.64 * glint) + vec3(1.0) * (edge * 0.52 * glint);
        float a = clamp(0.62 * glint + edge * 0.42 * glint, 0.0, 0.92);
        return vec4(col, a);
    }

    // 20: confetti_holo
    if (pid == 20) {
        float effCf = 0.26 + 0.74 * tiltMag;
        float beamPos = 0.5 + 0.44 * (nx - ny * 0.35);
        float beamGlow = exp(-pow((uv.x + uv.y * 0.35 - beamPos - 0.17) / 0.16, 2.0));
        vec2 g = uv * vec2(7.0, 10.0);
        vec2 id = floor(g);
        vec2 f = fract(g) - 0.5;
        vec2 rnd = hash22(id + vec2(503.0, 607.0));
        vec2 d = f - (rnd - 0.5) * 0.56;
        float rad = 0.11 + 0.09 * rnd.y;
        float dotM = 1.0 - smoothstep(rad * 0.72, rad, length(d));
        float coreM = 1.0 - smoothstep(rad * 0.25, rad * 0.48, length(d));
        float sp = 0.5 + 0.5 * sin(rnd.x * TAU + nx * 5.2 - ny * 4.4);
        float strength = (0.15 + 0.85 * pow(sp, 1.6)) * effCf;
        vec3 cDot = rainbowSpectrum(hash12(id + vec2(709.0, 811.0)));
        vec3 col = vec3(1.0) * (beamGlow * 0.26 * effCf)
                 + cDot * (dotM * strength * 0.82)
                 + vec3(1.0) * (coreM * smoothstep(0.45, 0.85, strength) * 0.75);
        float a = clamp(max(beamGlow * 0.26 * effCf, dotM * strength * 0.82), 0.0, 0.92);
        return vec4(col, a);
    }

    return vec4(0.0);
}

vec4 evalEtchRelief(vec2 uv, vec2 tilt, float tiltMag, int pid) {
    if (uHasEtch < 0.5 || uEtchStrength <= 0.001) {
        return vec4(0.0);
    }
    vec3 etch = texture2D(uEtchTex, uv).rgb;
    vec2 eN = etch.rg * 2.0 - 1.0;
    float eRidge = etch.b;

    vec2 L = normalize(vec2(tilt.x * 1.18 + 0.24, tilt.y * 1.18 - 0.28));
    float dotL = dot(eN, L);
    float spec = max(0.0, dotL);
    float specSharp = spec * spec;
    float eff = (0.30 + 0.70 * tiltMag) * uEtchStrength;
    float intensity = clamp((spec * 0.58 + specSharp * 0.85) * (0.42 + 0.58 * eRidge) * eff, 0.0, 1.0);

    vec3 col;
    if (pid == 10 || pid == 15) {
        col = vec3(
            clamp(0.98 + 0.02 * specSharp, 0.0, 1.0),
            clamp(0.78 + 0.18 * specSharp, 0.0, 1.0),
            clamp(0.28 + 0.42 * specSharp, 0.0, 1.0)
        );
    } else if (pid == 12) {
        float ph = dotL * 3.8 + (uv.x - uv.y) * 4.0 + tilt.x * 5.0;
        float m = 0.5 + 0.5 * sin(ph);
        col = clamp(vec3(0.95 - 0.25 * m + 0.25 * specSharp, 0.24 + 0.52 * m + 0.30 * specSharp, 0.72 + 0.24 * m + 0.20 * specSharp), 0.0, 1.0);
    } else if (pid == 18) {
        float ph = dotL * 3.5 + (uv.x + uv.y) * 4.2 + tilt.x * 4.8;
        float m = 0.5 + 0.5 * sin(ph);
        col = clamp(vec3(0.74 + 0.22 * m + 0.22 * specSharp, 0.42 + 0.36 * m + 0.35 * specSharp, 0.96 + 0.04 * specSharp), 0.0, 1.0);
    } else if (pid == 17) {
        float ph = dotL * 3.0 + (uv.x + uv.y) * 3.6 + tilt.x * 4.0;
        float m = 0.5 + 0.5 * sin(ph);
        col = clamp(vec3(0.86 + 0.14 * m, 0.88 + 0.12 * specSharp, 0.94 + 0.06 * (1.0 - m)), 0.0, 1.0);
    } else {
        float ph = dotL * 4.2 + (uv.x + uv.y) * 5.2 + tilt.x * 6.8 - tilt.y * 5.4;
        col = 0.60 + 0.40 * sin(vec3(ph, ph + 2.0944, ph + 4.1888));
        col = clamp(col + vec3(specSharp * 0.48), 0.0, 1.0);
    }

    float a = clamp(intensity * 0.92, 0.0, 0.92);
    return vec4(col * a, a);
}

void main() {
    vec2 p = (vUv - vec2(0.5)) * uCardSize;
    float d = sdRoundedBox(p, uCardSize * 0.5, uCornerRadius);
    float cardAlpha = 1.0 - smoothstep(-uPixelAA, uPixelAA, d);
    if (cardAlpha <= 0.002) {
        discard;
    }

    vec4 cardSample = texture2D(uCardTex, vUv);
    vec3 rgb = cardSample.rgb;

    // Efecto holográfico + relieve físico solo en el anverso
    if (uIsBack < 0.5) {
        if (uProfileId == 0) {
            // Carta mate: brillo difuso cálido sutil + glare suave
            vec2 gpos = vec2(0.5 + 0.34 * uTilt.x, 0.5 + 0.34 * uTilt.y);
            float gd = length(vUv - gpos);
            float mattePeak = min(0.18, (10.0 + 34.0 * uTiltMag) / 255.0);
            float matteGlow = smoothstep(0.88, 0.0, gd) * mattePeak;
            rgb = mix(rgb, vec3(1.0, 0.988, 0.965), matteGlow);

            vec2 glpos = vec2(0.5 + 0.44 * uTilt.x, 0.5 + 0.44 * uTilt.y);
            float gld = length(vUv - glpos);
            float glareAmt = smoothstep(0.72, 0.0, gld) * 0.35 * (0.30 + 0.70 * uTiltMag) * 0.46;
            rgb = overlayBlend(rgb, vec3(1.0), glareAmt);
        } else {
            vec4 holo = evalHoloEffect(uProfileId, vUv, uTilt, uTiltMag);
            vec4 etch = evalEtchRelief(vUv, uTilt, uTiltMag, uProfileId);

            // Combinación Screen entre holo y relieve grabado
            vec3 combined = screenBlend(holo.rgb, etch.rgb * 0.95);
            float combA = clamp(max(holo.a, etch.a * 0.95), 0.0, 1.0);

            float mask = 1.0;
            if (uHasFoilMask > 0.5) {
                vec4 mSample = texture2D(uFoilMaskTex, vUv);
                mask = mSample.a;
            }

            vec3 maskedHolo = combined * mask;
            float maskedA = combA * mask;

            // 1. Tinte iridiscente sutil (SourceOver 30%) para visibilidad sobre fondos blancos
            rgb = mix(rgb, maskedHolo, clamp(maskedA * 0.30, 0.0, 0.35));
            // 2. Haz especular luminoso + relieve en modo Screen (94%)
            rgb = screenBlend(rgb, maskedHolo * 0.94);

            // 3. Glare radial en modo Overlay (.glare-tilt)
            vec2 glpos = vec2(0.5 + 0.44 * uTilt.x, 0.5 + 0.44 * uTilt.y);
            float gld = length(vUv - glpos);
            float glareFactor = (0.30 + 0.70 * uTiltMag);
            float glareAmt = smoothstep(0.72, 0.0, gld) * glareFactor * 0.46;
            rgb = overlayBlend(rgb, vec3(1.0), glareAmt);

            // 4. Brillo físico muy sutil del cartón inclinado
            vec2 spos = vec2(0.5 + 0.34 * uTilt.x, 0.5 + 0.34 * uTilt.y);
            float sheenPeak = min(0.055, (4.0 + 10.0 * uTiltMag) / 255.0);
            float sheen = smoothstep(0.88, 0.0, length(vUv - spos)) * sheenPeak;
            rgb = screenBlend(rgb, vec3(1.0, 0.988, 0.965) * sheen);
        }
    }

    // Borde interior blanco sutil (equivalente al QPen blanco 180/255 de 2px)
    float borderRing = smoothstep(-2.4, -1.0, d) * (1.0 - smoothstep(-0.3, 0.6, d));
    rgb = mix(rgb, vec3(1.0), borderRing * 0.70);

    // Salida premultiplicada
    gl_FragColor = vec4(rgb * cardAlpha, cardAlpha);
}
"""


class CardGLRenderer:
    """
    Renderizador GPU OpenGL offscreen (QOffscreenSurface + QOpenGLFramebufferObject).

    Al renderizar en un FBO offscreen en lugar de incrustar un QOpenGLWidget hijo:
      1. Nunca recrea el HWND nativo de MainWindow en Windows (cero parpadeo/cierre).
      2. Preserva canal alfa real 100% transparente (cero rectángulo negro detrás de la carta).
      3. Mantiene el 100% de los 21 shaders holográficos + relieve etch ejecutándose en GPU.
    """

    def __init__(self):
        # Estado de la carta sincronizado desde InteractiveCard3DWidget
        self._card_w: float = 340.0
        self._card_h: float = 476.0
        self._rot_x: float = 0.0
        self._rot_y: float = 0.0
        self._flip_angle: float = 0.0
        self._profile_key: str = "matte_none"

        self._front_image: Optional[QImage] = None
        self._back_image: Optional[QImage] = None
        self._foil_mask_image: Optional[QImage] = None
        self._etch_image: Optional[QImage] = None

        self._front_dirty: bool = False
        self._back_dirty: bool = False
        self._mask_dirty: bool = False
        self._etch_dirty: bool = False

        # Recursos OpenGL offscreen
        self._ctx: Optional[QOpenGLContext] = None
        self._surface: Optional[QOffscreenSurface] = None
        self._fbo: Optional[QOpenGLFramebufferObject] = None
        self._fbo_size: tuple[int, int] = (0, 0)
        self._gl = None
        self._card_prog: Optional[QOpenGLShaderProgram] = None
        self._solid_prog: Optional[QOpenGLShaderProgram] = None
        self._quad_vbo: Optional[QOpenGLBuffer] = None

        self._tex_front: Optional[QOpenGLTexture] = None
        self._tex_back: Optional[QOpenGLTexture] = None
        self._tex_mask: Optional[QOpenGLTexture] = None
        self._tex_etch: Optional[QOpenGLTexture] = None
        self._tex_white: Optional[QOpenGLTexture] = None
        self._tex_neutral_etch: Optional[QOpenGLTexture] = None

        self._initialized: bool = False
        self._gpu_ready: bool = False
        self._gpu_error: str = ""

    # ------------------------------------------------------------------
    # API de sincronización (llamada desde InteractiveCard3DWidget)
    # ------------------------------------------------------------------

    def is_gpu_ready(self) -> bool:
        return self._gpu_ready and not self._gpu_error

    def last_error(self) -> str:
        return self._gpu_error

    def set_card_dimensions(self, w: float, h: float):
        self._card_w = float(max(1.0, w))
        self._card_h = float(max(1.0, h))

    def set_angles(self, rot_x: float, rot_y: float, flip_angle: float):
        self._rot_x = float(rot_x)
        self._rot_y = float(rot_y)
        self._flip_angle = float(flip_angle)

    def set_profile(self, profile_key: str):
        self._profile_key = str(profile_key or "matte_none")

    def set_front_pixmap(self, pixmap: Optional[QPixmap]):
        if pixmap is not None and not pixmap.isNull():
            self._front_image = pixmap.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
        else:
            self._front_image = None
        self._front_dirty = True

    def set_back_pixmap(self, pixmap: Optional[QPixmap]):
        if pixmap is not None and not pixmap.isNull():
            self._back_image = pixmap.toImage().convertToFormat(QImage.Format.Format_RGBA8888)
        else:
            self._back_image = None
        self._back_dirty = True

    def set_foil_mask(self, mask_qimg: Optional[QImage]):
        if mask_qimg is not None and not mask_qimg.isNull():
            self._foil_mask_image = mask_qimg.convertToFormat(QImage.Format.Format_RGBA8888)
        else:
            self._foil_mask_image = None
        self._mask_dirty = True

    def set_etch_map(self, etch_map):
        """Empaqueta (e_nx, e_ny, e_ridge) float32 en una QImage RGBA8888 para GPU."""
        self._etch_image = self._pack_etch_map_to_qimage(etch_map)
        self._etch_dirty = True

    @staticmethod
    def _pack_etch_map_to_qimage(etch_map) -> Optional[QImage]:
        if etch_map is None or _np is None:
            return None
        try:
            e_nx, e_ny, e_ridge = etch_map
            h, w = e_nx.shape
            rgba = _np.empty((h, w, 4), dtype=_np.uint8)
            rgba[:, :, 0] = _np.clip((e_nx * 0.5 + 0.5) * 255.0, 0.0, 255.0).astype(_np.uint8)
            rgba[:, :, 1] = _np.clip((e_ny * 0.5 + 0.5) * 255.0, 0.0, 255.0).astype(_np.uint8)
            rgba[:, :, 2] = _np.clip(e_ridge * 255.0, 0.0, 255.0).astype(_np.uint8)
            rgba[:, :, 3] = 255
            return QImage(rgba.data, w, h, w * 4, QImage.Format.Format_RGBA8888).copy()
        except Exception:
            return None

    # ------------------------------------------------------------------
    # Ciclo de vida OpenGL Offscreen
    # ------------------------------------------------------------------

    def _fail_gpu(self, reason: str):
        self._gpu_ready = False
        self._gpu_error = reason

    def _resolve_gl_functions(self):
        if self._ctx is None or not self._ctx.isValid():
            return None
        for major, minor in ((2, 1), (2, 0)):
            try:
                profile = QOpenGLVersionProfile()
                profile.setVersion(major, minor)
                funcs = QOpenGLVersionFunctionsFactory.get(profile, self._ctx)
                if funcs is not None:
                    funcs.initializeOpenGLFunctions()
                    return funcs
            except Exception:
                continue
        return None

    def _compile_program(self, vert_src: str, frag_src: str, name: str) -> Optional[QOpenGLShaderProgram]:
        prog = QOpenGLShaderProgram()
        if not prog.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Vertex, vert_src):
            self._fail_gpu(f"Vertex shader ({name}) error: {prog.log()}")
            return None
        if not prog.addShaderFromSourceCode(QOpenGLShader.ShaderTypeBit.Fragment, frag_src):
            self._fail_gpu(f"Fragment shader ({name}) error: {prog.log()}")
            return None
        prog.bindAttributeLocation("aPos", 0)
        prog.bindAttributeLocation("aUv", 1)
        if not prog.link():
            self._fail_gpu(f"Shader link ({name}) error: {prog.log()}")
            return None
        return prog

    def _make_texture_from_qimage(self, qimg: QImage, mipmaps: bool = False) -> QOpenGLTexture:
        gen_mips = (
            QOpenGLTexture.MipMapGeneration.GenerateMipMaps
            if mipmaps
            else QOpenGLTexture.MipMapGeneration.DontGenerateMipMaps
        )
        tex = QOpenGLTexture(qimg, gen_mips)
        tex.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)
        if mipmaps:
            tex.setMinificationFilter(QOpenGLTexture.Filter.LinearMipMapLinear)
        else:
            tex.setMinificationFilter(QOpenGLTexture.Filter.Linear)
        tex.setMagnificationFilter(QOpenGLTexture.Filter.Linear)
        return tex

    def _destroy_texture(self, attr_name: str):
        tex = getattr(self, attr_name, None)
        if tex is not None:
            try:
                tex.destroy()
            except Exception:
                pass
            setattr(self, attr_name, None)

    def cleanup(self):
        """Libera contexto OpenGL, FBO, texturas y VBO."""
        if self._ctx is not None and self._surface is not None:
            try:
                if self._ctx.makeCurrent(self._surface):
                    for attr in (
                        "_tex_front", "_tex_back", "_tex_mask",
                        "_tex_etch", "_tex_white", "_tex_neutral_etch",
                    ):
                        self._destroy_texture(attr)
                    if self._quad_vbo is not None:
                        try:
                            self._quad_vbo.destroy()
                        except Exception:
                            pass
                        self._quad_vbo = None
                    self._fbo = None
                    self._fbo_size = (0, 0)
                    self._card_prog = None
                    self._solid_prog = None
                    self._ctx.doneCurrent()
            except Exception:
                pass
        if self._surface is not None:
            try:
                self._surface.destroy()
            except Exception:
                pass
            self._surface = None
        self._ctx = None
        self._gl = None
        self._gpu_ready = False

    def ensure_initialized(self) -> bool:
        if self._initialized:
            return self._gpu_ready
        self._initialized = True
        try:
            fmt = QSurfaceFormat()
            fmt.setAlphaBufferSize(8)
            fmt.setRedBufferSize(8)
            fmt.setGreenBufferSize(8)
            fmt.setBlueBufferSize(8)

            ctx = QOpenGLContext()
            ctx.setFormat(fmt)
            if not ctx.create():
                self._fail_gpu("No se pudo crear QOpenGLContext offscreen")
                return False

            surf = QOffscreenSurface()
            surf.setFormat(ctx.format())
            surf.create()
            if not surf.isValid():
                self._fail_gpu("QOffscreenSurface inválida")
                return False

            if not ctx.makeCurrent(surf):
                self._fail_gpu("No se pudo activar QOpenGLContext en QOffscreenSurface")
                return False

            self._ctx = ctx
            self._surface = surf
            try:
                self._gl = self._resolve_gl_functions()
                if self._gl is None:
                    self._fail_gpu("No se pudo obtener QOpenGLFunctions 2.1/2.0")
                    return False

                self._solid_prog = self._compile_program(_VERTEX_SHADER_SRC, _SOLID_FRAGMENT_SHADER_SRC, "solid")
                if self._solid_prog is None:
                    return False

                self._card_prog = self._compile_program(_VERTEX_SHADER_SRC, _CARD_FRAGMENT_SHADER_SRC, "card")
                if self._card_prog is None:
                    return False

                verts = array.array(
                    "f",
                    [
                        -0.5,  0.5,  0.0, 0.0,
                         0.5,  0.5,  1.0, 0.0,
                         0.5, -0.5,  1.0, 1.0,
                        -0.5,  0.5,  0.0, 0.0,
                         0.5, -0.5,  1.0, 1.0,
                        -0.5, -0.5,  0.0, 1.0,
                    ],
                )
                self._quad_vbo = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
                if not self._quad_vbo.create():
                    self._fail_gpu("No se pudo crear VBO de OpenGL")
                    return False
                self._quad_vbo.bind()
                raw = verts.tobytes()
                self._quad_vbo.allocate(raw, len(raw))
                self._quad_vbo.release()

                white_img = QImage(1, 1, QImage.Format.Format_RGBA8888)
                white_img.fill(QColor(255, 255, 255, 255))
                self._tex_white = self._make_texture_from_qimage(white_img, mipmaps=False)

                neutral_img = QImage(1, 1, QImage.Format.Format_RGBA8888)
                neutral_img.fill(QColor(128, 128, 128, 255))
                self._tex_neutral_etch = self._make_texture_from_qimage(neutral_img, mipmaps=False)

                self._front_dirty = self._front_image is not None
                self._back_dirty = self._back_image is not None
                self._mask_dirty = self._foil_mask_image is not None
                self._etch_dirty = self._etch_image is not None

                self._gpu_ready = True
                self._gpu_error = ""
                return True
            finally:
                ctx.doneCurrent()
        except Exception as exc:
            self._fail_gpu(f"Excepción al inicializar OpenGL offscreen: {exc}")
            return False

    def _ensure_fbo(self, phys_w: int, phys_h: int) -> bool:
        if self._fbo is not None and self._fbo_size == (phys_w, phys_h):
            return True
        self._fbo = None
        for samples in (4, 0):
            fbo_fmt = QOpenGLFramebufferObjectFormat()
            if samples > 0:
                fbo_fmt.setSamples(samples)
            fbo = QOpenGLFramebufferObject(phys_w, phys_h, fbo_fmt)
            if fbo.isValid():
                self._fbo = fbo
                self._fbo_size = (phys_w, phys_h)
                return True
        self._fail_gpu("No se pudo crear QOpenGLFramebufferObject")
        return False

    def _sync_dirty_textures(self):
        if self._front_dirty:
            self._destroy_texture("_tex_front")
            if self._front_image is not None and not self._front_image.isNull():
                self._tex_front = self._make_texture_from_qimage(self._front_image, mipmaps=True)
            self._front_dirty = False

        if self._back_dirty:
            self._destroy_texture("_tex_back")
            if self._back_image is not None and not self._back_image.isNull():
                self._tex_back = self._make_texture_from_qimage(self._back_image, mipmaps=True)
            self._back_dirty = False

        if self._mask_dirty:
            self._destroy_texture("_tex_mask")
            if self._foil_mask_image is not None and not self._foil_mask_image.isNull():
                self._tex_mask = self._make_texture_from_qimage(self._foil_mask_image, mipmaps=False)
            self._mask_dirty = False

        if self._etch_dirty:
            self._destroy_texture("_tex_etch")
            if self._etch_image is not None and not self._etch_image.isNull():
                self._tex_etch = self._make_texture_from_qimage(self._etch_image, mipmaps=False)
            self._etch_dirty = False

    def _build_mvp(
        self,
        w: float,
        h: float,
        quad_w: float,
        quad_h: float,
        rot_x_deg: float,
        rot_y_deg: float,
        dx_px: float = 0.0,
        dy_px: float = 0.0,
        z_offset: float = 0.0,
    ) -> QMatrix4x4:
        """Construye la matriz MVP en espacio de píxeles con perspectiva equivalente a QTransform."""
        # Distancia de cámara proporcional al tamaño de la carta (~1000-1300 px)
        cam_dist = max(920.0, max(self._card_w, self._card_h) * 2.15)
        fov_y_deg = math.degrees(2.0 * math.atan((h * 0.5) / cam_dist))
        aspect = max(1e-4, w / max(1.0, h))

        proj = QMatrix4x4()
        proj.perspective(fov_y_deg, aspect, 80.0, cam_dist * 4.0)

        view = QMatrix4x4()
        view.translate(0.0, 0.0, -cam_dist)

        model = QMatrix4x4()
        # dy_px es en coordenadas de pantalla (+abajo), en OpenGL +Y es arriba
        model.translate(dx_px, -dy_px, z_offset)
        # Signos verificados frente a QTransform().rotate(..., YAxis/XAxis)
        model.rotate(-rot_y_deg, 0.0, 1.0, 0.0)
        model.rotate(-rot_x_deg, 1.0, 0.0, 0.0)
        model.scale(quad_w, quad_h, 1.0)

        return proj * view * model

    def _bind_quad_attributes(self, prog: QOpenGLShaderProgram):
        self._quad_vbo.bind()
        stride = 4 * 4  # 4 floats por vértice
        prog.enableAttributeArray(0)
        prog.setAttributeBuffer(0, _GL_FLOAT, 0, 2, stride)
        prog.enableAttributeArray(1)
        prog.setAttributeBuffer(1, _GL_FLOAT, 2 * 4, 2, stride)

    def _unbind_quad_attributes(self, prog: QOpenGLShaderProgram):
        prog.disableAttributeArray(0)
        prog.disableAttributeArray(1)
        self._quad_vbo.release()

    def render_frame(self, width: int, height: int, dpr: float = 1.0) -> Optional[QImage]:
        """Renderiza un frame 3D completo en GPU sobre FBO transparente y devuelve el QImage."""
        if not self.ensure_initialized():
            return None
        if self._ctx is None or self._surface is None or self._gl is None:
            return None
        if width <= 1 or height <= 1:
            return None

        dpr = max(1.0, float(dpr))
        phys_w = max(2, int(round(width * dpr)))
        phys_h = max(2, int(round(height * dpr)))

        if not self._ctx.makeCurrent(self._surface):
            return None
        try:
            if not self._ensure_fbo(phys_w, phys_h):
                return None

            self._fbo.bind()
            gl = self._gl
            gl.glViewport(0, 0, phys_w, phys_h)
            gl.glClearColor(0.0, 0.0, 0.0, 0.0)
            gl.glClear(_GL_COLOR_BUFFER_BIT)

            self._sync_dirty_textures()

            current_flip = self._flip_angle % 360.0
            is_back = 90.0 <= current_flip <= 270.0
            active_tex = self._tex_back if is_back else self._tex_front
            if active_tex is None:
                self._fbo.release()
                return None

            w = float(width)
            h = float(height)
            cw = self._card_w
            ch = self._card_h
            pixel_aa = 1.20 / dpr

            effective_flip = current_flip if not is_back else (current_flip - 180.0)
            outer_radius = max(16.0, cw * 0.047)
            inner_radius = max(14.0, cw * 0.043)

            gl.glDisable(_GL_DEPTH_TEST)
            gl.glDisable(_GL_CULL_FACE)
            gl.glEnable(_GL_BLEND)
            gl.glBlendFunc(_GL_ONE, _GL_ONE_MINUS_SRC_ALPHA)

            # 1. SOMBRA PROYECTADA DINÁMICA SUAVE
            shadow_pad = 22.0
            shadow_dx = -self._rot_y * 0.75 + 10.0
            shadow_dy = self._rot_x * 0.75 + 16.0
            shadow_mvp = self._build_mvp(
                w, h,
                cw + shadow_pad * 2.0,
                ch + shadow_pad * 2.0,
                self._rot_x * 0.9,
                (self._rot_y + effective_flip) * 0.9,
                dx_px=shadow_dx,
                dy_px=shadow_dy,
                z_offset=-12.0,
            )

            self._solid_prog.bind()
            self._bind_quad_attributes(self._solid_prog)

            self._solid_prog.setUniformValue("uMvp", shadow_mvp)
            self._solid_prog.setUniformValue("uQuadSize", QVector2D(cw + shadow_pad * 2.0, ch + shadow_pad * 2.0))
            self._solid_prog.setUniformValue("uRectSize", QVector2D(cw + 4.0, ch + 4.0))
            self._solid_prog.setUniformValue("uCornerRadius", float(outer_radius + 2.0))
            self._solid_prog.setUniformValue("uColor", QVector4D(0.0, 0.0, 0.0, 0.56))
            self._solid_prog.setUniformValue("uBorderColor", QVector4D(0.0, 0.0, 0.0, 0.0))
            self._solid_prog.setUniformValue("uBorderWidth", 0.0)
            self._solid_prog.setUniformValue("uSoftness", 16.0)
            gl.glDrawArrays(_GL_TRIANGLES, 0, 6)

            # 2. CANTO FÍSICO 3D (Grosor lateral de cartón — 5 láminas)
            edge_rgb = QVector3D(0.90, 0.92, 0.96) if not is_back else QVector3D(0.14, 0.10, 0.22)
            for i in range(5, 0, -1):
                edge_dx = (self._rot_y / 34.0) * i * 0.85
                edge_dy = (-self._rot_x / 34.0) * i * 0.85
                shade = 1.0 - (i * 0.05)
                edge_mvp = self._build_mvp(
                    w, h,
                    cw, ch,
                    self._rot_x,
                    self._rot_y + effective_flip,
                    dx_px=edge_dx,
                    dy_px=edge_dy,
                    z_offset=-float(i) * 0.6,
                )
                self._solid_prog.setUniformValue("uMvp", edge_mvp)
                self._solid_prog.setUniformValue("uQuadSize", QVector2D(cw, ch))
                self._solid_prog.setUniformValue("uRectSize", QVector2D(cw, ch))
                self._solid_prog.setUniformValue("uCornerRadius", float(outer_radius))
                self._solid_prog.setUniformValue(
                    "uColor",
                    QVector4D(edge_rgb.x() * shade, edge_rgb.y() * shade, edge_rgb.z() * shade, 1.0),
                )
                self._solid_prog.setUniformValue("uBorderColor", QVector4D(0.06, 0.09, 0.16, 0.55))
                self._solid_prog.setUniformValue("uBorderWidth", 1.1)
                self._solid_prog.setUniformValue("uSoftness", float(pixel_aa))
                gl.glDrawArrays(_GL_TRIANGLES, 0, 6)

            self._unbind_quad_attributes(self._solid_prog)
            self._solid_prog.release()

            # 3. CARA PRINCIPAL + SHADER HOLOGRÁFICO + RELIEVE ETCH EN GPU
            card_mvp = self._build_mvp(
                w, h,
                cw, ch,
                self._rot_x,
                self._rot_y + effective_flip,
                dx_px=0.0,
                dy_px=0.0,
                z_offset=0.0,
            )

            rx = max(-34.0, min(34.0, self._rot_x))
            ry = max(-34.0, min(34.0, self._rot_y))
            nx = ry / 34.0
            ny = -rx / 34.0
            tilt = min(1.0, (abs(rx) + abs(ry)) / 48.0)

            profile_id = PROFILE_TO_ID.get(self._profile_key, 0)
            etch_strength = ETCH_STRENGTH_BY_PROFILE.get(self._profile_key, 0.0)

            mask_tex = self._tex_mask if self._tex_mask is not None else self._tex_white
            etch_tex = self._tex_etch if self._tex_etch is not None else self._tex_neutral_etch

            self._card_prog.bind()
            self._bind_quad_attributes(self._card_prog)

            active_tex.bind(0)
            mask_tex.bind(1)
            etch_tex.bind(2)

            self._card_prog.setUniformValue("uMvp", card_mvp)
            self._card_prog.setUniformValue("uCardTex", 0)
            self._card_prog.setUniformValue("uFoilMaskTex", 1)
            self._card_prog.setUniformValue("uEtchTex", 2)
            self._card_prog.setUniformValue("uCardSize", QVector2D(cw, ch))
            self._card_prog.setUniformValue("uCornerRadius", float(inner_radius))
            self._card_prog.setUniformValue("uPixelAA", float(pixel_aa))
            self._card_prog.setUniformValue("uTilt", QVector2D(nx, ny))
            self._card_prog.setUniformValue("uTiltMag", float(tilt))
            self._card_prog.setUniformValue("uProfileId", int(profile_id))
            self._card_prog.setUniformValue("uEtchStrength", float(etch_strength))
            self._card_prog.setUniformValue("uIsBack", 1.0 if is_back else 0.0)
            self._card_prog.setUniformValue("uHasFoilMask", 1.0 if self._tex_mask is not None else 0.0)
            self._card_prog.setUniformValue("uHasEtch", 1.0 if self._tex_etch is not None else 0.0)

            gl.glDrawArrays(_GL_TRIANGLES, 0, 6)

            etch_tex.release(2)
            mask_tex.release(1)
            active_tex.release(0)

            self._unbind_quad_attributes(self._card_prog)
            self._card_prog.release()

            self._fbo.release()
            img = self._fbo.toImage()
            if img.format() == QImage.Format.Format_ARGB32:
                img.reinterpretAsFormat(QImage.Format.Format_ARGB32_Premultiplied)
            img.setDevicePixelRatio(dpr)
            return img
        finally:
            self._ctx.doneCurrent()


# Alias retrocompatible
CardGLCanvas = CardGLRenderer
