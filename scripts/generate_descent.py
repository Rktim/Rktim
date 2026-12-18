#!/usr/bin/env python3
"""Generate Omarchy-themed 3D Gradient Descent animated SVGs and commits.json
from live GitHub contribution activity (GitHub GraphQL API).

Zero third-party dependencies — runs directly on standard Python 3.10+ in GitHub Actions.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Dict, List, Tuple

# Matte Black + Monochrome Wireframe, Matrix Green Gradient Line Only
THEME = {
    "darker_bg": "#050507",
    "dark_bg": "#090a0c",
    "bg": "#101216",
    "lighter_bg": "#181b21",
    "selection": "#20242c",
    "muted": "#323844",
    "dark_fg": "#6b7280",
    "fg": "#b4bcc8",
    "bright_fg": "#eef2f7",
    "accent": "#00ff7f",
    "cyan": "#82fb9c",
    "orange": "#00ff7f",
    "red": "#00c864",
}

GRAPHQL_ENDPOINT = "https://api.github.com/graphql"

CONTRIB_QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
          }
        }
      }
    }
  }
}
"""


def fetch_year_contributions(username: str, year: int, token: str) -> Tuple[List[List[int]], int]:
    """Fetch a 52x7 matrix of daily commit/contribution counts for a calendar year."""
    payload = json.dumps(
        {
            "query": CONTRIB_QUERY,
            "variables": {
                "login": username,
                "from": f"{year}-01-01T00:00:00Z",
                "to": f"{year}-12-31T23:59:59Z",
            },
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        GRAPHQL_ENDPOINT,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "rktim-gradient-descent-readme",
        },
        method="POST",
    )

    with urllib.request.urlopen(req, timeout=25) as resp:
        body = json.loads(resp.read().decode("utf-8"))

    if "errors" in body:
        raise RuntimeError(f"GitHub GraphQL error: {body['errors']}")

    cal = body["data"]["user"]["contributionsCollection"]["contributionCalendar"]
    total = int(cal["totalContributions"])
    weeks = cal["weeks"]

    matrix: List[List[int]] = []
    for week in weeks[:52]:
        col = [int(d["contributionCount"]) for d in week["contributionDays"]]
        while len(col) < 7:
            col.append(0)
        matrix.append(col[:7])
    while len(matrix) < 52:
        matrix.append([0] * 7)
    return matrix, total


def generate_demo_contributions(year: int) -> Tuple[List[List[int]], int]:
    """Deterministic realistic developer contribution pattern for offline previews."""
    seed = (year * 2654435761) & 0xFFFFFFFF
    peaks = [
        (11 + (seed % 5), 2.2, 16.0, 5.2, 1.8),
        (38 - (seed % 6), 4.1, 13.0, 6.0, 2.0),
        (26 + ((seed >> 4) % 4), 5.0, 7.5, 4.2, 1.5),
    ]
    matrix: List[List[int]] = []
    total = 0
    for w in range(52):
        col = []
        for d in range(7):
            val = 0.0
            for pw, pd, amp, sw, sd in peaks:
                val += amp * math.exp(-((w - pw) ** 2) / (2 * sw * sw) - ((d - pd) ** 2) / (2 * sd * sd))
            # Subtle deterministic jitter
            h = math.sin((w + 1) * 12.9898 + (d + 1) * 78.233 + year) * 43758.5453
            frac = h - math.floor(h)
            count = max(0, int(round(val * (0.7 + 0.6 * frac))))
            col.append(count)
            total += count
        matrix.append(col)
    return matrix, total


def build_surface(matrix: List[List[int]], nx: int = 44, ny: int = 24) -> List[List[float]]:
    """Convert a 52x7 commit grid into a smooth continuous 3D heightfield [0, 1]."""
    # Map 52x7 onto (nx, ny) via Gaussian kernel smoothing so crests represent activity sprints
    raw = [[0.0] * nx for _ in range(ny)]
    max_c = max((c for col in matrix for c in col), default=1) or 1

    # Pre-collect non-zero points for fast kernel evaluation
    pts = []
    for w in range(len(matrix)):
        for d in range(7):
            c = matrix[w][d]
            if c > 0:
                u = (w / max(1, len(matrix) - 1)) * (nx - 1)
                v = (d / 6.0) * (ny - 1)
                pts.append((u, v, math.log1p(c) / math.log1p(max_c)))

    sigma_x = 3.4
    sigma_y = 2.8
    inv2sx = 1.0 / (2.0 * sigma_x * sigma_x)
    inv2sy = 1.0 / (2.0 * sigma_y * sigma_y)

    for j in range(ny):
        for i in range(nx):
            acc = 0.0
            for u, v, weight in pts:
                dx = i - u
                dy = j - v
                if abs(dx) < 12 and abs(dy) < 10:
                    acc += weight * math.exp(-(dx * dx * inv2sx + dy * dy * inv2sy))
            # Add gentle base undulation so sparse periods still form a crisp 3D topology
            base = 0.08 * math.sin(i * 0.22) * math.cos(j * 0.35) + 0.08
            raw[j][i] = acc + base

    lo = min(val for row in raw for val in row)
    hi = max(val for row in raw for val in row)
    span = (hi - lo) or 1.0
    return [[(val - lo) / span for val in row] for row in raw]


def sample_height_and_grad(grid: List[List[float]], x: float, y: float) -> Tuple[float, float, float]:
    """Bilinearly sample height z and central-difference gradient (dz/dx, dz/dy)."""
    ny = len(grid)
    nx = len(grid[0])

    def h_at(px: float, py: float) -> float:
        cx = max(0.0, min(nx - 1.0001, px))
        cy = max(0.0, min(ny - 1.0001, py))
        x0, y0 = int(cx), int(cy)
        tx, ty = cx - x0, cy - y0
        z00 = grid[y0][x0]
        z10 = grid[y0][x0 + 1]
        z01 = grid[y0 + 1][x0]
        z11 = grid[y0 + 1][x0 + 1]
        return (
            z00 * (1 - tx) * (1 - ty)
            + z10 * tx * (1 - ty)
            + z01 * (1 - tx) * ty
            + z11 * tx * ty
        )

    eps = 0.45
    z = h_at(x, y)
    gx = (h_at(x + eps, y) - h_at(x - eps, y)) / (2.0 * eps)
    gy = (h_at(x, y + eps) - h_at(x, y - eps)) / (2.0 * eps)
    return z, gx, gy


def run_gradient_descent(
    grid: List[List[float]], lr: float = 0.30, steps: int = 26
) -> List[Tuple[float, float, float]]:
    """Run momentum gradient descent from the highest commit crest to a valley minimum."""
    ny = len(grid)
    nx = len(grid[0])

    # Start near the highest interior crest (avoiding outer border clamp)
    best_z = -1.0
    sx, sy = nx * 0.28, ny * 0.35
    for j in range(3, ny - 3):
        for i in range(4, nx - 4):
            if grid[j][i] > best_z:
                best_z = grid[j][i]
                sx, sy = float(i), float(j)

    # Nudge slightly off exact zero-gradient crest toward the steepest downhill neighbor
    best_slope = 0.0
    dx0, dy0 = 0.6, 0.3
    for ang_deg in range(0, 360, 20):
        rad = math.radians(ang_deg)
        nx_p, ny_p = sx + math.cos(rad) * 1.1, sy + math.sin(rad) * 1.1
        z_p, _, _ = sample_height_and_grad(grid, nx_p, ny_p)
        drop = best_z - z_p
        if drop > best_slope:
            best_slope = drop
            dx0, dy0 = math.cos(rad) * 0.6, math.sin(rad) * 0.6

    x, y = sx + dx0, sy + dy0
    vx, vy = 0.0, 0.0
    momentum = 0.55
    step_scale = lr * 18.0

    path: List[Tuple[float, float, float]] = []
    for _ in range(steps):
        z, gx, gy = sample_height_and_grad(grid, x, y)
        path.append((x, y, z))
        vx = momentum * vx - step_scale * gx
        vy = momentum * vy - step_scale * gy
        # Clamp per-step jump for clean visual nodes
        speed = math.hypot(vx, vy)
        max_step = 2.6
        if speed > max_step:
            vx *= max_step / speed
            vy *= max_step / speed
        x = max(1.5, min(nx - 2.5, x + vx))
        y = max(1.5, min(ny - 2.5, y + vy))
    return path


def project_3d(
    gx: float,
    gy: float,
    gz: float,
    nx: int,
    ny: int,
    width: float,
    height: float,
    yaw: float = -0.58,
    pitch: float = 0.62,
) -> Tuple[float, float, float]:
    """Project normalized 3D grid coordinates onto 2D SVG canvas with depth."""
    # Center around origin
    x = (gx / (nx - 1) - 0.5) * 2.15
    y = (gy / (ny - 1) - 0.5) * 1.35
    z = (gz - 0.35) * 0.92

    # Rotate around Z (yaw)
    cy, sy = math.cos(yaw), math.sin(yaw)
    rx = x * cy - y * sy
    ry = x * sy + y * cy

    # Rotate around X (pitch)
    cp, sp = math.cos(pitch), math.sin(pitch)
    py = ry * cp - z * sp
    pz = ry * sp + z * cp

    # Perspective projection
    dist = 3.6
    scale = (width * 0.34) * (dist / (dist - py))
    sx = width * 0.50 + rx * scale
    sy_2d = height * 0.52 - pz * scale
    return sx, sy_2d, py


def lerp_hex(c1: str, c2: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    r1, g1, b1 = int(c1[1:3], 16), int(c1[3:5], 16), int(c1[5:7], 16)
    r2, g2, b2 = int(c2[1:3], 16), int(c2[3:5], 16), int(c2[5:7], 16)
    return f"#{int(r1 + (r2 - r1) * t):02x}{int(g1 + (g2 - g1) * t):02x}{int(b1 + (b2 - b1) * t):02x}"


def render_animated_svg(
    grid: List[List[float]],
    path: List[Tuple[float, float, float]],
    year: int,
    total_commits: int,
    lr: float = 0.30,
    width: int = 860,
    height: int = 500,
) -> str:
    """Render a self-contained CSS-animated SVG compatible with GitHub README Camo proxy."""
    ny = len(grid)
    nx = len(grid[0])

    # Pre-project all mesh vertices
    proj = [
        [project_3d(i, j, grid[j][i], nx, ny, width, height) for i in range(nx)]
        for j in range(ny)
    ]

    # Painter's algorithm: sort quads back-to-front by average depth
    quads = []
    for j in range(ny - 1):
        for i in range(nx - 1):
            p00 = proj[j][i]
            p10 = proj[j][i + 1]
            p11 = proj[j + 1][i + 1]
            p01 = proj[j + 1][i]
            depth = (p00[2] + p10[2] + p11[2] + p01[2]) * 0.25
            avg_z = (grid[j][i] + grid[j][i + 1] + grid[j + 1][i + 1] + grid[j + 1][i]) * 0.25
            quads.append((depth, avg_z, p00, p10, p11, p01))
    quads.sort(key=lambda q: q[0])

    mesh_svg = []
    for _, avg_z, p00, p10, p11, p01 in quads:
        pts_str = (
            f"{p00[0]:.1f},{p00[1]:.1f} "
            f"{p10[0]:.1f},{p10[1]:.1f} "
            f"{p11[0]:.1f},{p11[1]:.1f} "
            f"{p01[0]:.1f},{p01[1]:.1f}"
        )
        fill = lerp_hex("#0a0c10", "#1e232d", avg_z)
        stroke = lerp_hex("#262b36", "#586275", min(1.0, avg_z * 1.12 + 0.12))
        mesh_svg.append(
            f'<polygon points="{pts_str}" fill="{fill}" fill-opacity="0.88" '
            f'stroke="{stroke}" stroke-width="0.85" stroke-opacity="0.82"/>'
        )

    # Bounding box base frame (dashed bottom plane)
    b00 = project_3d(0, 0, 0.0, nx, ny, width, height)
    b10 = project_3d(nx - 1, 0, 0.0, nx, ny, width, height)
    b11 = project_3d(nx - 1, ny - 1, 0.0, nx, ny, width, height)
    b01 = project_3d(0, ny - 1, 0.0, nx, ny, width, height)
    top_axis = project_3d(0, 0, 1.02, nx, ny, width, height)

    # Project gradient descent path
    path_pts = [project_3d(px, py, pz + 0.015, nx, ny, width, height) for px, py, pz in path]
    d_attr = "M " + " L ".join(f"{p[0]:.1f},{p[1]:.1f}" for p in path_pts)

    # Compute approximate polyline length for CSS stroke-dashoffset animation
    path_len = 0.0
    for k in range(1, len(path_pts)):
        path_len += math.hypot(path_pts[k][0] - path_pts[k - 1][0], path_pts[k][1] - path_pts[k - 1][1])
    path_len = max(120.0, path_len)

    start_pt = path_pts[0]
    end_pt = path_pts[-1]
    final_loss = max(0.004, path[-1][2] * 0.15)

    # Pick spaced step nodes along the descent path
    node_indices = sorted(set([0, 2, 4, 7, 11, 15, 19, 22, len(path_pts) - 2]))
    nodes_svg = []
    for idx_i, idx in enumerate(node_indices):
        if 0 <= idx < len(path_pts) - 1:
            px, py, _ = path_pts[idx]
            delay = round((idx / max(1, len(path_pts) - 1)) * 2.6, 2)
            nodes_svg.append(
                f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3.6" fill="{THEME["orange"]}" '
                f'stroke="{THEME["darker_bg"]}" stroke-width="1.2" '
                f'class="step-node" style="animation-delay:{delay}s"/>'
            )

    # Callout leader coordinates
    start_lbl_x = min(width - 140, start_pt[0] + 68)
    start_lbl_y = max(56, start_pt[1] - 36)
    min_lbl_x = max(145, end_pt[0] - 86)
    min_lbl_y = min(height - 82, end_pt[1] + 66)

    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img" aria-label="3D Gradient Descent of GitHub Commits ({year})">
  <defs>
    <pattern id="dotGrid" width="22" height="22" patternUnits="userSpaceOnUse">
      <circle cx="2" cy="2" r="1.05" fill="{THEME["selection"]}" opacity="0.85"/>
    </pattern>
    <radialGradient id="bgGlow" cx="50%" cy="44%" r="58%">
      <stop offset="0%" stop-color="{THEME["bg"]}" stop-opacity="0.95"/>
      <stop offset="100%" stop-color="{THEME["darker_bg"]}" stop-opacity="1"/>
    </radialGradient>
    <linearGradient id="trailGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{THEME["orange"]}"/>
      <stop offset="100%" stop-color="{THEME["red"]}"/>
    </linearGradient>
    <radialGradient id="orbGrad" cx="35%" cy="35%" r="65%">
      <stop offset="0%" stop-color="#eafff0"/>
      <stop offset="45%" stop-color="{THEME["orange"]}"/>
      <stop offset="100%" stop-color="{THEME["red"]}"/>
    </radialGradient>
    <filter id="glow" x="-40%" y="-40%" width="180%" height="180%">
      <feGaussianBlur stdDeviation="3.5" result="blur"/>
      <feMerge>
        <feMergeNode in="blur"/>
        <feMergeNode in="SourceGraphic"/>
      </feMerge>
    </filter>
    <style>
      .trail {{
        stroke-dasharray: {path_len:.1f};
        stroke-dashoffset: {path_len:.1f};
        animation: drawTrail 5.4s cubic-bezier(0.25, 0.8, 0.25, 1) infinite;
      }}
      .step-node {{
        opacity: 0;
        animation: popNode 5.4s ease-out infinite;
      }}
      .min-orb {{
        transform-box: fill-box;
        transform-origin: center;
        animation: pulseOrb 2.6s ease-in-out infinite;
      }}
      .min-ring {{
        transform-box: fill-box;
        transform-origin: center;
        animation: ringPulse 2.6s ease-out infinite;
      }}
      @keyframes drawTrail {{
        0% {{ stroke-dashoffset: {path_len:.1f}; opacity: 0.25; }}
        52% {{ stroke-dashoffset: 0; opacity: 1; }}
        88% {{ stroke-dashoffset: 0; opacity: 1; }}
        100% {{ stroke-dashoffset: {path_len:.1f}; opacity: 0.25; }}
      }}
      @keyframes popNode {{
        0%, 6% {{ opacity: 0; }}
        18%, 84% {{ opacity: 1; }}
        100% {{ opacity: 0; }}
      }}
      @keyframes pulseOrb {{
        0%, 100% {{ transform: scale(1); }}
        50% {{ transform: scale(1.13); }}
      }}
      @keyframes ringPulse {{
        0% {{ transform: scale(0.95); opacity: 0.7; }}
        100% {{ transform: scale(2.1); opacity: 0; }}
      }}
      .serif-italic {{
        font-family: Georgia, "Times New Roman", serif;
        font-style: italic;
      }}
      .mono {{
        font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
      }}
      .title-serif {{
        font-family: Georgia, "Times New Roman", serif;
      }}
    </style>
  </defs>

  <!-- Omarchy Tokyo Night Dot-Grid Surface -->
  <rect width="{width}" height="{height}" rx="12" fill="url(#bgGlow)"/>
  <rect width="{width}" height="{height}" rx="12" fill="url(#dotGrid)"/>
  <rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="12" fill="none" stroke="{THEME["selection"]}" stroke-width="1"/>

  <!-- Subtle 3D Base Frame & Z-Axis -->
  <g stroke="{THEME["muted"]}" stroke-width="1" fill="none" opacity="0.55">
    <polyline points="{b00[0]:.1f},{b00[1]:.1f} {b10[0]:.1f},{b10[1]:.1f} {b11[0]:.1f},{b11[1]:.1f}" stroke-dasharray="4 4"/>
    <polyline points="{b00[0]:.1f},{b00[1]:.1f} {b01[0]:.1f},{b01[1]:.1f} {b11[0]:.1f},{b11[1]:.1f}"/>
    <line x1="{b00[0]:.1f}" y1="{b00[1]:.1f}" x2="{top_axis[0]:.1f}" y2="{top_axis[1]:.1f}" stroke-dasharray="3 4"/>
  </g>

  <!-- 3D Wireframe Commit Landscape -->
  <g id="wireframe-mesh">
    {"".join(mesh_svg)}
  </g>

  <!-- Gradient Descent Trajectory -->
  <path d="{d_attr}" fill="none" stroke="url(#trailGrad)" stroke-width="3.6" stroke-linecap="round" stroke-linejoin="round" filter="url(#glow)" class="trail"/>
  <g id="descent-nodes">
    {"".join(nodes_svg)}
  </g>

  <!-- Minimum Pulsing Orb -->
  <circle cx="{end_pt[0]:.1f}" cy="{end_pt[1]:.1f}" r="9.5" fill="none" stroke="{THEME["orange"]}" stroke-width="1.5" class="min-ring"/>
  <circle cx="{end_pt[0]:.1f}" cy="{end_pt[1]:.1f}" r="9.5" fill="url(#orbGrad)" stroke="{THEME["darker_bg"]}" stroke-width="1.6" filter="url(#glow)" class="min-orb"/>

  <!-- Start Callout -->
  <g stroke="{THEME["dark_fg"]}" stroke-width="1.1" fill="none">
    <polyline points="{start_pt[0]:.1f},{start_pt[1] - 5:.1f} {start_pt[0] + 24:.1f},{start_lbl_y + 5:.1f} {start_lbl_x - 8:.1f},{start_lbl_y + 5:.1f}"/>
  </g>
  <text x="{start_lbl_x:.1f}" y="{start_lbl_y + 10:.1f}" fill="{THEME["bright_fg"]}" font-size="18" class="serif-italic">Start</text>

  <!-- Minimum Callout -->
  <g stroke="{THEME["dark_fg"]}" stroke-width="1.1" fill="none">
    <polyline points="{end_pt[0]:.1f},{end_pt[1] + 12:.1f} {end_pt[0]:.1f},{min_lbl_y - 4:.1f} {min_lbl_x + 8:.1f},{min_lbl_y - 4:.1f}"/>
  </g>
  <text x="{min_lbl_x:.1f}" y="{min_lbl_y + 2:.1f}" text-anchor="end" fill="{THEME["bright_fg"]}" font-size="18" class="serif-italic">Minimum</text>

  <!-- Top-Right Live Telemetry Readout -->
  <g transform="translate({width - 210}, 40)">
    <circle cx="0" cy="0" r="4.5" fill="{THEME["orange"]}" filter="url(#glow)"/>
    <text x="14" y="5" fill="{THEME["fg"]}" font-size="14" class="mono">Loss <tspan fill="{THEME["bright_fg"]}" font-weight="700">{final_loss:.3f}</tspan></text>
    <text x="14" y="25" fill="{THEME["dark_fg"]}" font-size="11.5" class="mono">{total_commits:,} commits · {year}</text>
  </g>

  <!-- Bottom Caption Bar (Title + Year / Learning Rate Pill) -->
  <g transform="translate(34, {height - 26})">
    <text x="0" y="0" fill="{THEME["bright_fg"]}" font-size="20" class="title-serif" font-weight="600">Gradient descent</text>
    <text x="166" y="0" fill="{THEME["fg"]}" font-size="17" class="mono">↗</text>
  </g>

  <g transform="translate({width - 252}, {height - 48})">
    <text x="0" y="22" fill="{THEME["dark_fg"]}" font-size="13.5" class="title-serif">Year / LR</text>
    <rect x="74" y="2" width="144" height="30" rx="5" fill="{THEME["bg"]}" stroke="{THEME["muted"]}" stroke-width="1"/>
    <text x="90" y="22" fill="{THEME["bright_fg"]}" font-size="13" class="mono">{year} · {lr:.2f}</text>
    <path d="M 196 14 L 201 19 L 206 14" fill="none" stroke="{THEME["fg"]}" stroke-width="1.5" stroke-linecap="round"/>
  </g>
</svg>
'''
    return svg


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate 3D GitHub Commit Gradient Descent SVGs & JSON.")
    parser.add_argument("--user", default="Rktim", help="GitHub username (default: Rktim)")
    parser.add_argument(
        "--years",
        type=int,
        nargs="+",
        default=[dt.datetime.now(dt.timezone.utc).year, dt.datetime.now(dt.timezone.utc).year - 1, dt.datetime.now(dt.timezone.utc).year - 2],
        help="Years to generate (e.g. --years 2026 2025 2024)",
    )
    parser.add_argument("--lr", type=float, default=0.30, help="Default learning rate for SVG descent")
    parser.add_argument("--demo", action="store_true", help="Use deterministic demo commit data (offline mode)")
    parser.add_argument("--assets-dir", default="assets", help="Output folder for animated SVGs")
    parser.add_argument("--json-out", default="docs/data/commits.json", help="Output path for GitHub Pages JSON")
    args = parser.parse_args()

    token = os.environ.get("GITHUB_TOKEN", "").strip()
    use_demo = args.demo or not token
    if not token and not args.demo:
        print("Notice: GITHUB_TOKEN not set; falling back to --demo data.", file=sys.stderr)

    assets_dir = Path(args.assets_dir)
    assets_dir.mkdir(parents=True, exist_ok=True)
    json_path = Path(args.json_out)
    json_path.parent.mkdir(parents=True, exist_ok=True)

    dataset: Dict[str, object] = {
        "user": args.user,
        "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "demo" if use_demo else "github_graphql",
        "years": {},
    }

    for yr in sorted(args.years, reverse=True):
        if use_demo:
            matrix, total = generate_demo_contributions(yr)
        else:
            try:
                matrix, total = fetch_year_contributions(args.user, yr, token)
            except (urllib.error.URLError, RuntimeError) as exc:
                print(f"Warning: GraphQL fetch failed for {yr} ({exc}); using demo data.", file=sys.stderr)
                matrix, total = generate_demo_contributions(yr)

        surface = build_surface(matrix)
        path = run_gradient_descent(surface, lr=args.lr)
        svg_str = render_animated_svg(surface, path, year=yr, total_commits=total, lr=args.lr)

        out_svg = assets_dir / f"descent-{yr}.svg"
        out_svg.write_text(svg_str, encoding="utf-8")
        print(f"Wrote {out_svg} ({total} commits)")

        dataset["years"][str(yr)] = {
            "total": total,
            "matrix": matrix,
        }

    json_path.write_text(json.dumps(dataset, separators=(",", ":")), encoding="utf-8")
    print(f"Wrote {json_path}")


if __name__ == "__main__":
    main()
