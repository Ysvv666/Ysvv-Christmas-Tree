#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Render the Christmas tree, opening sequence, and gift gallery."""

import argparse
import ctypes
import math
import os
import subprocess
import sys
import tempfile
import re
import time
import tomllib
from collections import deque
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import numpy as np

WINDOW_W, WINDOW_H = 1280, 780
TREE_HEIGHT = 9.35
QUALITY_SCALE = {"low": 0.54, "medium": 1.0, "high": 1.65}
RIBBON_BOTTOM, RIBBON_TOP = 0.88, 9.50
RIBBON_RADIUS, RIBBON_TURNS = 3.72, 6.85

# Keep the galaxy crisp. The old bloom/exposure washed out the tree.
DEFAULT_EXPOSURE = 0.90
DEFAULT_BLOOM = 0.44
BLOOM_THRESHOLD = 0.57
IGNITION_END = 2.35
RIBBON_REVEAL_END = 9.60
CROWN_REVEAL_END = 10.55
INTRO_DURATION = 26.70
GREETING_FADE_SECONDS = 1.80
SCHOOL_SWEEP_START, SCHOOL_SWEEP_END = .65, 23.50
SCHOOL_LANDING_START = 18.98
SCHOOL_SWEEP_RATE = 2 * math.tau / (SCHOOL_SWEEP_END - SCHOOL_SWEEP_START)
SCHOOL_SWEEP_PHASE = -3.5 * math.pi + SCHOOL_SWEEP_RATE * (16.3 - SCHOOL_SWEEP_START)
PHOTO_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".heic", ".heif"}
VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v"}
MUSIC_SUFFIXES = (".mp3", ".wav", ".ogg", ".flac")
SCENE_DEFAULTS = {
    "sender": "xxx",
    "recipient": "xxx",
    "main_title": "Merry Christmas!",
    "greeting": "{recipient}，圣诞快乐！",
    "opening_title": "这是{sender}送给{recipient}的一颗圣诞树",
    "fish_caption": "{sender}送给{recipient}的一颗圣诞树...",
    "camera_default": True,
    "record_default": True,
}


def _gift_directory(project):
    directory = project / "Gifts"
    legacy = project / "gifts"
    return legacy if not directory.is_dir() and legacy.is_dir() else directory


def _scene_settings(project):
    path = _gift_directory(project) / "settings.toml"
    settings = SCENE_DEFAULTS.copy()
    try:
        with path.open("rb") as stream:
            overrides = tomllib.load(stream)
    except FileNotFoundError:
        overrides = {}
    except (OSError, UnicodeError, tomllib.TOMLDecodeError) as exc:
        print(f"无法读取 {path.name}，使用默认设置：{exc}", file=sys.stderr)
        overrides = {}
    for name, default in SCENE_DEFAULTS.items():
        value = overrides.get(name, default)
        if isinstance(default, bool):
            if isinstance(value, bool):
                settings[name] = value
            continue
        if isinstance(value, str) and value.strip():
            settings[name] = " ".join(value.split())[:100]
    names = {key: settings[key][:24] for key in ("sender", "recipient")}
    settings.update(names)
    for name in ("main_title", "greeting", "opening_title", "fish_caption"):
        settings[name] = re.sub(r"{(sender|recipient)}", lambda match: names[match[1]], settings[name])[:100]
    return settings


def smooth_progress(value, start, end):
    fraction = min(1.0, max(0.0, (value - start) / (end - start)))
    return fraction * fraction * (3.0 - 2.0 * fraction)


def opening_scene_time(clock_time):
    # Stretch the foreground pass on the shared clock for fish, wake and subtitle.
    slowdown_start, slowdown_end, speed = 13.40, 19.00, .62
    slowed_time = min(max(0.0, clock_time - slowdown_start),
                      (slowdown_end - slowdown_start) / speed)
    return min(INTRO_DURATION + 2.0, clock_time - slowed_time * (1.0 - speed))


def school_caption_layout(seconds, width, height, text_size):
    """Follow the foreground sweep in school_sweep, with room for the ink to exit."""
    if not 14.05 < seconds < 18.85:
        return None
    approach = smooth_progress(seconds, 13.40, 15.65)
    approach *= 1.0 - smooth_progress(seconds, 17.05, 19.0)
    angle = SCHOOL_SWEEP_PHASE - SCHOOL_SWEEP_RATE * (seconds - SCHOOL_SWEEP_START)
    angle += .05 * (1.0 + 1.9 * approach)
    scale = min(1.0, width * .70 / text_size[0], height * .10 / text_size[1])
    scale *= .27 + .73 * approach
    ink_w = text_size[0] * scale
    center_x = width * (.525 - .69 * math.cos(angle))
    x = center_x - ink_w / 2
    if x >= width or x + ink_w <= 0:
        return None
    school_y = -(.78 - .56 * approach) * math.sin(angle) + .075 * math.cos(2 * angle)
    center_y = height * (.50 - .12 * school_y)
    reveal = smooth_progress(seconds, 14.05, 14.85) * (1.0 - smooth_progress(seconds, 18.3, 18.85))
    flow = (seconds - 14.05) / (18.85 - 14.05)
    return x, center_y, scale, reveal, .28 * approach, flow


def opening_cue(seconds):
    """Move the original star along the same helix as the ribbon particles."""
    travel = min(1.0, max(0.0, (seconds - IGNITION_END) /
                          (RIBBON_REVEAL_END - IGNITION_END)))
    # Ease into and out of a near-constant turning speed.
    progress = .63 * travel + .37 * smooth_progress(travel, 0.0, 1.0)
    join = smooth_progress(seconds, 1.30, IGNITION_END)
    crown = smooth_progress(seconds, RIBBON_REVEAL_END, CROWN_REVEAL_END)
    radius, angle, height = helix_path(progress)
    first_hop = math.sin(math.pi * smooth_progress(seconds, .36, 1.22))
    second_hop = math.sin(math.pi * smooth_progress(seconds, 1.22, 2.05))
    bounce = .72 * first_hop + .96 * second_hop
    position = (radius * math.cos(angle) * join, radius * math.sin(angle) * join,
                .39 + (height - .39) * join + bounce + (9.93 - RIBBON_TOP) * crown)
    crown_flash = math.sin(math.pi * crown) ** 3
    return (
        progress,
        position,
        smooth_progress(seconds, .04, .48) * (.64 + .36 * crown + .75 * crown_flash),
        .14 + .86 * smooth_progress(seconds, .45, CROWN_REVEAL_END),
        1.0 - crown,
    )


def opening_camera(seconds, distance, yaw, pitch):
    """Start near the base and pull back to the chosen orbit as the tree grows."""
    pullback = 1.0 - smooth_progress(seconds, 1.40, 9.80)
    return (
        max(8.0, distance * (1.0 - .41 * pullback)),
        yaw - .45 * pullback,
        pitch - .25 * pullback,
        4.10 - 2.58 * pullback,
    )


def gift_mount_height(index):
    return .11 + .70 * ((.22 + index * .618034) % 1.0)


# A conservative envelope for the bottom of the tree and the crown's halo.
TREE_FRAME = np.array(
    [(4.2 * math.cos(a), 4.2 * math.sin(a), .06, 1.0)
     for a in np.linspace(0, math.tau, 32, endpoint=False)]
    + [(0, 0, 10.6, 1.0)]
)


def tree_projection(view_projection, framing=1.0):
    # Fit the same tree silhouette throughout the opening and the gift scene.
    clip = TREE_FRAME @ view_projection.T
    screen = clip[:, :2] / clip[:, 3, None]
    bottom, top = screen[:, 1].min(), screen[:, 1].max()
    half_width = max(abs(screen[:, 0]))
    zoom = framing * min(2.0, .90 / half_width, 1.95 / (top - bottom))
    tree = view_projection.copy()
    tree[:2] *= zoom
    tree[1] -= zoom * (top + bottom) / 2 * tree[3]
    return tree, zoom


def gift_layout(count, view_projection, w, h, elapsed, opacity, arrival_time=None):
    """Project gift boxes onto the surface of the tree."""
    boxes = []
    focal_length = h * .5 / math.tan(math.radians(47) / 2)
    for index in range(count):
        height = gift_mount_height(index)
        angle = math.tau * index / count - .065 * elapsed + .47
        radius, _, z = helix_path(height)
        radius = float(radius) + .45
        clip = view_projection @ (radius * math.cos(angle), radius * math.sin(angle), z, 1.0)
        depth = clip[3]
        if depth < .1:
            continue
        extent = min(78.0, max(22.0, 1.30 * focal_length / depth))
        x = w * (.5 + .5 * clip[0] / depth)
        y = h * (.5 - .5 * clip[1] / depth)
        base_depth = (view_projection @ (0.0, 0.0, z, 1.0))[3]
        light = .63 + .37 * smooth_progress(base_depth - depth, -2.4, 1.8)
        alpha = light * opacity
        if arrival_time is not None:
            delay = .52 * index / count
            progress = smooth_progress(arrival_time, delay, 4.0 + delay)
            angle = math.tau * index / count + .26 + 1.45 * progress
            entry_x = w * (.5 + .60 * math.cos(angle))
            entry_y = h * (.5 + .64 * math.sin(angle))
            x += (entry_x - x) * (1.0 - progress)
            y += (entry_y - y) * (1.0 - progress)
            extent *= 1.0 + 1.55 * (1.0 - progress)
            alpha *= smooth_progress(arrival_time, delay + .16, delay + 1.05)
        boxes.append((index, (x - extent / 2, y - extent / 2, extent, extent), alpha, depth))
    return sorted(boxes, key=lambda box: box[3], reverse=True)


def fit_photo(aspect, max_w, max_h):
    width = min(max_w, max_h * aspect)
    return width, width / aspect


def _subtract_rectangle(spaces, obstacle):
    """Keep the maximal rectangles that do not intersect the occupied area."""
    ox, oy, ex, ey = obstacle
    remaining = []
    for left, top, right, bottom in spaces:
        if ox >= right or ex <= left or oy >= bottom or ey <= top:
            remaining.append((left, top, right, bottom))
            continue
        remaining.extend(((left, top, ox, bottom), (ex, top, right, bottom),
                          (left, top, right, oy), (left, ey, right, bottom)))
    remaining = list(dict.fromkeys(rect for rect in remaining
                                   if rect[2] - rect[0] > 1e-6 and rect[3] - rect[1] > 1e-6))
    return tuple(rect for rect in remaining if not any(
        rect != other and other[0] <= rect[0] and other[1] <= rect[1]
        and other[2] >= rect[2] and other[3] >= rect[3] for other in remaining
    ))


@lru_cache(maxsize=16)
def gallery_spaces(w, h, reserved):
    padding = min(6, .009 * min(w, h))
    spaces = ((padding, padding, w - padding, h - padding),)
    for x, y, width, height in reserved:
        spaces = _subtract_rectangle(spaces, (x - padding, y - padding,
                                              x + width + padding, y + height + padding))
    return spaces


@lru_cache(maxsize=12)
def _gallery_targets(aspects, w, h, reserved):
    count = len(aspects)
    inset = min(28, .028 * w, .035 * h)
    gap = min(20, .027 * min(w, h), .40 * min(w, h) / math.sqrt(count))
    stagger = min(6, .25 * gap)
    interior_w, interior_h = w - 2 * inset, h - 2 * inset
    padding = min(11, .014 * min(w, h))
    obstacles = sorted((x - padding, y - padding, x + ow + padding, y + oh + padding)
                       for x, y, ow, oh in reserved)

    def spans(top, bottom):
        left = inset
        for ox, oy, ex, ey in obstacles:
            if oy < bottom and ey > top and ex > left and ox < w - inset:
                if ox > left:
                    yield left, ox
                left = min(w - inset, ex)
        if left < w - inset:
            yield left, w - inset

    def fill_row(center, height, first, end):
        cards = []
        half = height / 2 + stagger
        for left, right in spans(center - half, center + half):
            last, filled = first, 0
            while last < end:
                width = height * aspects[last]
                needed = width + (gap if last > first else 0)
                if filled + needed > right - left:
                    break
                filled += needed
                last += 1
            x = (left + right - filled) / 2
            for index in range(first, last):
                width = height * aspects[index]
                offset = stagger * math.sin(.65 + index * 2.40)
                cards.append((x, center - height / 2 + offset, width, height))
                x += width + gap
            first = last
            if last == end:
                break
        return cards

    def arrange(size, bands):
        first = 0
        rows = []
        for center, limit in bands:
            height = min(size, limit)
            cards = fill_row(center, height, first, count)
            if cards:
                rows.append((center, limit, height, first, cards))
                first += len(cards)
            if first == count:
                return rows
        return None

    boundaries = sorted({inset, h - inset, *(y for _, top, _, bottom in obstacles
                                               for y in (top, bottom) if inset < y < h - inset)})
    free_area = sum((bottom - top) * sum(right - left for left, right in spans(top, bottom))
                    for top, bottom in zip(boundaries, boundaries[1:]))
    target_area = free_area * .75
    max_rows = min(count, max(3, round(math.sqrt(sum(aspects) * interior_h / interior_w)) + 4))
    best, best_score = None, 0
    profiles = ((1, 1), (.70, 1), (.48, 1), (1, .70), (.65, .80))
    first_edges = {inset, *(bottom for _, top, _, bottom in obstacles
                            if top < h * .08 and inset < bottom < h * .20)}
    for start, rows in ((edge, count) for edge in sorted(first_edges)
                        for count in range(1, max_rows + 1)):
        band_height = h - inset - start - (rows - 1) * gap
        for top_weight, bottom_weight in profiles if rows > 1 else profiles[:1]:
            weights = (top_weight,) + (1,) * max(0, rows - 2)
            if rows > 1:
                weights += (bottom_weight,)
            top = start
            bands = []
            for weight in weights:
                depth = band_height * weight / sum(weights)
                bands.append((top + depth / 2, depth - 2 * stagger))
                top += depth + gap
            if min(limit for _, limit in bands) <= 0:
                continue
            lower, upper = 0, max(limit for _, limit in bands)
            plan = None
            while upper - lower > .3:
                size = (lower + upper) / 2
                result = arrange(size, bands)
                if result:
                    lower, plan = size, result
                else:
                    upper = size
            if plan is None:
                continue
            cards = []
            for center, limit, height, first, row in plan:
                end = first + len(row)
                lower, upper = height, min(limit, height * 1.28)
                while upper - lower > .3:
                    size = (lower + upper) / 2
                    result = fill_row(center, size, first, end)
                    if len(result) == end - first:
                        lower, row = size, result
                    else:
                        upper = size
                cards.extend(row)
            area = sum(width * height for _, _, width, height in cards)
            heights = [height for _, _, _, height in cards]
            score = min(area, target_area) * (.85 + .15 * min(heights) / max(heights))
            if score > best_score:
                best, best_score = cards, score

    if best:
        area = sum(width * height for _, _, width, height in best)
        scale = min(1.0, math.sqrt(target_area / area))
        return [(x + width * (1 - scale) / 2, y + height * (1 - scale) / 2,
                 width * scale, height * scale) for x, y, width, height in best]

    # Keep a readable order even when the window is unusually narrow or short.
    left, top, right, bottom = max(gallery_spaces(w, h, reserved),
                                   key=lambda rect: (rect[2] - rect[0]) * (rect[3] - rect[1]))
    width, height = right - left, bottom - top
    columns = min(count, max(1, round(math.sqrt(count * width / height))))
    cell_w, cell_h = width / columns, height / math.ceil(count / columns)
    cards = []
    for index, aspect in enumerate(aspects):
        row, column = divmod(index, columns)
        pw, ph = fit_photo(aspect, cell_w * .88, cell_h * .88)
        cards.append((left + (column + .5) * cell_w - pw / 2,
                      top + (row + .5) * cell_h - ph / 2, pw, ph))
    return cards


def _place_gallery_rect(rect, spaces):
    """Keep an animated image clear of the overlays, including during zoom."""
    x, y, width, height = rect
    if any(left <= x and top <= y and x + width <= right and y + height <= bottom
           for left, top, right, bottom in spaces):
        return rect
    cx, cy = x + width / 2, y + height / 2
    candidates = []
    for left, top, right, bottom in spaces:
        scale = min(1.0, (right - left) / width, (bottom - top) / height)
        half_w, half_h = width * scale / 2, height * scale / 2
        nx = min(right - half_w, max(left + half_w, cx))
        ny = min(bottom - half_h, max(top + half_h, cy))
        candidates.append((-scale, (nx - cx)**2 + (ny - cy)**2,
                           (nx - half_w, ny - half_h, 2 * half_w, 2 * half_h)))
    return min(candidates)[2]


def gallery_layout(aspects, w, h, seconds, origin, *, reserved=()):
    if not aspects:
        return []
    targets = _gallery_targets(tuple(aspects), w, h, reserved)
    spaces = gallery_spaces(w, h, reserved)
    cards = []
    for index, (left, top, end_w, end_h) in enumerate(targets):
        cx, cy = left + end_w / 2, top + end_h / 2
        floor_x = w * (.14 + .72 * (index + .5) / len(targets))
        floor_y = h * (.84 + .043 * math.sin(index * 3.2))
        delay = min(.33, index * .055)
        fall = max(0.0, min(1.0, (seconds - delay) / .82))
        lift = smooth_progress(seconds, 1.07 + delay, 2.48 + delay)
        scatter_x = origin[0] + (floor_x - origin[0]) * smooth_progress(fall, 0, 1)
        scatter_y = origin[1] + (floor_y - origin[1]) * fall ** 2 - h * .125 * math.sin(math.pi * fall)
        x = scatter_x + (cx - scatter_x) * lift
        y = scatter_y + (cy - scatter_y) * lift - h * .08 * math.sin(math.pi * lift)
        extent = .26 + .21 * fall + .53 * lift
        card_w, card_h = end_w * extent, end_h * extent
        rect = (x - card_w / 2, y - card_h / 2, card_w, card_h)
        opacity = smooth_progress(seconds, delay, delay + .22)
        cards.append((index, _place_gallery_rect(rect, spaces), opacity))
    return cards


def gallery_focus(aspect, spaces, floating):
    candidates = []
    for left, top, right, bottom in spaces:
        width, height = right - left, bottom - top
        pw, ph = fit_photo(aspect, width * .98, height * .98)
        sway = min(height * .01, 4) * floating / 4
        candidates.append((left + (width - pw) / 2, top + (height - ph) / 2 + sway, pw, ph))
    return max(candidates, key=lambda rect: rect[2] * rect[3])


def butterfly_pose(w, h, view_projection, seconds, start_yaw, camera_yaw):
    phase = seconds * math.tau / 9.5
    heading = start_yaw - math.pi / 2 + phase
    radius = 4.94 + .30 * math.sin(phase + .25)
    z = 5.10 + .95 * math.cos(phase + .18) + .42 * math.sin(2 * phase - .25)
    clip = view_projection @ (radius * math.cos(heading), radius * math.sin(heading), z, 1.0)
    axis_depth = view_projection[3, 2] * z + view_projection[3, 3]
    near = smooth_progress(axis_depth - clip[3], -.65, .65)
    size = min(72, w * .13, h * .105) * (axis_depth / clip[3]) ** .75 * (2 / 3)
    x = w * (.5 + .5 * clip[0] / clip[3])
    y = h * (.5 - .5 * clip[1] / clip[3])
    x = min(w - size * .56, max(size * .56, x))
    y = min(h - size * .56, max(size * .56, y))
    wing = size * (.69 + .31 * math.cos(seconds * math.tau * 2.7))
    bank = .25 * math.cos(heading - camera_yaw) + .06 * math.sin(3 * phase)
    return (x - wing / 2, y - size / 2, wing, size), bank, near


def contains(rect, pos, angle=0.0):
    x, y, width, height = rect
    dx, dy = pos[0] - x - width / 2, pos[1] - y - height / 2
    c, s = math.cos(angle), math.sin(angle)
    return abs(c * dx + s * dy) <= width / 2 and abs(-s * dx + c * dy) <= height / 2


def _particle_block(rng, positions, colors, sizes, kind, speed=0.0):
    """Pack xyz, RGB, point radius, phase, category, and animation speed."""
    p = np.asarray(positions, dtype="f4").reshape(-1, 3)
    n = len(p)
    c = np.broadcast_to(np.asarray(colors, dtype="f4"), (n, 3))
    s = np.broadcast_to(np.asarray(sizes, dtype="f4"), (n,))
    v = np.broadcast_to(np.asarray(speed, dtype="f4"), (n,))
    phase = rng.uniform(0.0, 2.0 * np.pi, n).astype("f4")
    block = np.empty((n, 10), dtype="f4")
    block[:, :3] = p
    block[:, 3:6] = c
    block[:, 6] = s
    block[:, 7] = phase
    block[:, 8] = float(kind)
    block[:, 9] = v
    return block


def _palette(rng, n, colors, weights=None):
    palette = np.asarray(colors, dtype="f4")
    idx = rng.choice(len(palette), size=n, p=weights)
    jitter = rng.uniform(0.85, 1.15, (n, 1)).astype("f4")
    return palette[idx] * jitter


def helix_path(t, phase=0.0):
    """One continuous tapered ribbon; no independent horizontal tree rings."""
    t = np.asarray(t)
    remaining = np.maximum(1.0-t,0.0)
    r = RIBBON_RADIUS*remaining**.90
    a = 2*np.pi*RIBBON_TURNS*t+.35+phase
    z = RIBBON_BOTTOM+(RIBBON_TOP-RIBBON_BOTTOM)*t
    return r,a,z


def ribbon_width(t):
    t = np.asarray(t)
    remaining = np.maximum(1-t,0)
    width = (.26+.075*np.sin(t*2*np.pi*3.4+.6)**2)*np.sqrt(remaining)
    # The sheet must not cross the cone axis in its final few samples.
    return np.minimum(width,.72*(RIBBON_TOP-RIBBON_BOTTOM)/.90*remaining)


def sample_helix(rng,n,start=0.0,end=1.0):
    """Sample by distance, avoiding excessive light density at the tip."""
    grid = np.linspace(start,end,4097)
    r,a,z = helix_path(grid)
    p = np.column_stack((r*np.cos(a),r*np.sin(a),z))
    cumulative = np.r_[0.0,np.cumsum(np.linalg.norm(np.diff(p,axis=0),axis=1))]
    return np.interp(rng.uniform(0,cumulative[-1],n),cumulative,grid)


def crown_tint(colors,t):
    """Pearl pink transitions gradually to champagne at the very top."""
    f = np.clip((np.asarray(t)-.78)/.17,0,1)
    f = f*f*(3-2*f)
    return colors*(1+f[:,None]*np.array([.18,-.035,-.62],dtype="f4"))


def build_scene(quality="medium",seed=2026):
    """Static geometry for broad glitter ribbons, a pearl-filled tree and a galaxy.

    Layout: xyz, linear HDR RGB, sprite diameter, phase, category, speed.
    The GPU animates these points; no particle geometry is rebuilt per frame.
    """
    if quality not in QUALITY_SCALE:
        raise ValueError("quality must be low, medium, or high")
    q = QUALITY_SCALE[quality]
    rng = np.random.default_rng(seed)
    blocks = []

    def add(p,c,size,kind,speed=0.0):
        blocks.append(_particle_block(rng,p,c,size,kind,speed))

    # Four flat, narrow orbits. The outer grains are both paler and dimmer.
    for orbit, (radius, opacity) in enumerate(zip(
        (4.15, 5.65, 7.30, 9.15), (1.0, .77, .57, .40)
    )):
        n = round(1_450 * radius * q)
        a = rng.uniform(0, 2 * np.pi, n)
        r = radius + .025 * np.sin(3 * a + orbit) + rng.normal(0, .052, n)
        color = _palette(rng, n, [(1.40, 1.55, 1.88), (1.48, 1.36, 1.58)])
        broken = .69 + .31 * np.sin(2 * a + orbit) ** 2
        color *= (opacity * broken * rng.uniform(.49, .88, n))[:, None]
        p = np.column_stack((r * np.cos(a), r * np.sin(a), rng.normal(.033, .012, n)))
        add(p, color, rng.uniform(.049, .078, n), 15, orbit)

    # Small isolated grains cover the whole disk, not just its ring lines.
    n = round(65_000*q)
    r = np.sqrt(rng.uniform(2.0**2,16.6**2,n))
    a = rng.uniform(0,2*np.pi,n)
    col = _palette(rng,n,[(1.48,1.17,.62),(1.90,1.49,.82),(1.65,.91,1.38)],
                   weights=[.40,.33,.27])
    col *= rng.uniform(.16,.62,(n,1))
    add(np.column_stack((r*np.cos(a),r*np.sin(a),rng.normal(.01,.05,n))),
        col,rng.uniform(.044,.096,n),0)

    n = round(30_000*q)
    arm = rng.integers(0,4,n)
    r = rng.uniform(2.5,16,n)
    a = arm*np.pi/2+r*.33+rng.normal(0,.10,n)
    col = _palette(rng,n,[(2.1,1.68,.85),(2.55,2.08,1.16)])
    pink = arm==1
    col[pink] = _palette(rng,pink.sum(),[(2.15,1.17,1.69),(1.85,1.13,1.63)])
    col *= rng.uniform(.18,.68,(n,1))
    add(np.column_stack((r*np.cos(a),r*np.sin(a),rng.normal(.04,.035,n))),
        col,rng.uniform(.050,.102,n),0)

    n = round(5_000*q)
    r = np.sqrt(rng.uniform(2.5**2,16.0**2,n))
    a = rng.uniform(0,2*np.pi,n)
    col = _palette(rng,n,[(3.65,2.95,1.65),(3.45,2.72,1.15),(3.65,2.12,2.83)],
                   weights=[.45,.29,.26])
    add(np.column_stack((r*np.cos(a),r*np.sin(a),rng.uniform(.03,.12,n))),
        col,rng.uniform(.09425,.21025,n),7)

    # A small warm fountain under the tree, not a bright ring or a gift box.
    n = round(950*q)
    r = np.abs(rng.normal(.20,.11,n))
    a = rng.uniform(0,2*np.pi,n)
    p = np.column_stack((r*np.cos(a),r*np.sin(a),rng.normal(.40,.18,n)))
    col = _palette(rng,n,[(2.95,2.06,.95),(3.2,2.5,1.3),(2.5,1.5,.62)])
    add(p,col,rng.uniform(.055,.11,n),7)
    add([[0,0,.35]],(1.12,.68,.26),1.45,6)
    add([[0,0,.39]],(2.4,1.55,.72),.52,6)

    # Thin sheet wound around a cone. Across-band displacement follows the
    # cone slope; its radial thickness is much less than its vertical width.
    n = round(72_000*q)
    t = sample_helix(rng,n)
    r,a,z = helix_path(t)
    w = ribbon_width(t)
    across = rng.uniform(-1,1,n)
    meridian = across*w
    slope = -.90*RIBBON_RADIUS/(RIBBON_TOP-RIBBON_BOTTOM)*np.maximum(1-t,1e-4)**(-.10)
    r += meridian*slope+rng.normal(0,.040*np.sqrt(1-t)+.002,n)
    z += meridian+rng.normal(0,.021*np.sqrt(1-t)+.001,n)
    col = _palette(rng,n,[(2.65,2.30,2.48),(2.40,1.88,2.17),(2.15,1.27,1.69),
                         (2.80,2.58,2.69)],weights=[.32,.30,.18,.20])
    edge_fade = .18+.82*np.maximum(1-across*across,0)**.7
    start_fade = np.clip(t/.12,0,1)
    start_fade = .40+.60*start_fade*start_fade*(3-2*start_fade)
    col *= (edge_fade*start_fade)[:,None]
    col = crown_tint(col,t)
    add(np.column_stack((r*np.cos(a),r*np.sin(a),z)),col,rng.uniform(.055,.108,n),1,t)

    # Fine threads distributed across the sheet, rather than one hard core.
    n = round(25_000*q)
    t = sample_helix(rng,n)
    r,a,z = helix_path(t)
    w = ribbon_width(t)
    across = rng.choice([-.75,-.28,.33,.78],n)+rng.normal(0,.11,n)
    r -= across*w*.38
    r += rng.normal(0,.022*np.sqrt(1-t)+.001,n)
    z += across*w+rng.normal(0,.017*np.sqrt(1-t)+.001,n)
    col = _palette(rng,n,[(3.05,2.86,2.96),(2.80,2.46,2.69),(3.2,2.8,2.96)])
    start_fade = np.clip(t/.12,0,1)
    start_fade = .40+.60*start_fade*start_fade*(3-2*start_fade)
    col *= start_fade[:,None]
    col = crown_tint(col,t)
    add(np.column_stack((r*np.cos(a),r*np.sin(a),z)),col,rng.uniform(.048,.092,n),2,t)

    # A loose train of pink dust below the sheet gives it a feathered edge.
    n = round(24_000*q)
    t = sample_helix(rng,n,0,.94)
    r,a,z = helix_path(t)
    along = rng.beta(1.2,2.0,n)
    drop = (.28+.42*(1-t))*along
    r += drop*.20+rng.normal(0,.12*np.sqrt(1-t),n)
    a += rng.normal(0,.023,n)
    z -= drop+rng.normal(0,.10*np.sqrt(1-t),n)
    col = _palette(rng,n,[(1.65,.76,1.29),(1.80,.98,1.44),(1.25,.77,1.4)])
    col *= rng.uniform(.24,.68,(n,1))
    add(np.column_stack((r*np.cos(a),r*np.sin(a),z)),col,rng.uniform(.042,.095,n),8)

    # A short, matching strand makes the final crown join the five-point star.
    n = round(2_100*q)
    t = sample_helix(rng,n,.81,1)
    r,a,z = helix_path(t,np.pi)
    w = ribbon_width(t)
    z += rng.uniform(-.50,.50,n)*w
    r += rng.normal(0,.014*np.sqrt(1-t),n)
    fade = np.clip((t-.81)/.075,0,1)
    col = _palette(rng,n,[(3.35,2.73,1.25),(3.55,2.86,1.42)])
    col *= (.72*fade)[:,None]
    add(np.column_stack((r*np.cos(a),r*np.sin(a),z)),col,rng.uniform(.048,.087,n),2,t)

    # Transparent rose tree volume. These points fill the cone without
    # forming extra outline circles or obscuring the large individual pearls.
    n = round(31_000*q)
    t = rng.beta(1.2,1.65,n)*.96
    maxr,a,z = helix_path(t)
    a = rng.uniform(0,2*np.pi,n)
    r = maxr*np.sqrt(rng.uniform(.035,1,n))
    col = _palette(rng,n,[(1.6,.85,1.38),(1.9,1.04,1.55),(1.12,.78,1.32)])
    col *= rng.uniform(.24,.70,(n,1))
    add(np.column_stack((r*np.cos(a),r*np.sin(a),z)),col,rng.uniform(.040,.096,n),3)

    # The medium-sized round pearls are a distinct scale of light, not tiny
    # dust enlarged by bloom. Most have a 2-4 pixel bright core at launch.
    n = round(650*q)
    t = rng.beta(1.20,2.10,n)*.93
    maxr,a,z = helix_path(t)
    a = rng.uniform(0,2*np.pi,n)
    r = maxr*np.sqrt(rng.uniform(.04,.96,n))
    col = _palette(rng,n,[(3.1,2.72,2.97),(3.45,3.14,3.27),(3.2,2.13,2.77),
                         (3.2,2.63,1.6)],weights=[.33,.31,.28,.08])
    size = rng.uniform(.16,.33,n)
    large = rng.random(n)<.055
    size[large] = rng.uniform(.34,.44,large.sum())
    add(np.column_stack((r*np.cos(a),r*np.sin(a),z)),col,size,11,rng.uniform(.15,.8,n))

    n = round(150*q)
    t = rng.beta(1.2,1.8,n)*.92
    r,a,z = helix_path(t)
    r *= rng.uniform(.45,1.03,n)
    a = rng.uniform(0,2*np.pi,n)
    col = _palette(rng,n,[(3.7,3.2,3.5),(3.9,2.92,1.6),(3.8,2.3,3.0)])
    add(np.column_stack((r*np.cos(a),r*np.sin(a),z)),col,rng.uniform(.33,.60,n),10,
        rng.uniform(.2,1.3,n))

    n = round(130*q)
    r = rng.uniform(3.5,15,n)
    a = rng.uniform(0,2*np.pi,n)
    col = _palette(rng,n,[(3.2,2.61,1.48),(3.5,2.78,1.4),(3.5,1.92,2.8)],
                   weights=[.45,.30,.25])
    add(np.column_stack((r*np.cos(a),r*np.sin(a),rng.uniform(.05,.18,n))),
        col,rng.uniform(.24,.48,n),10,rng.uniform(.2,1.2,n))

    # One billboard star; its five-point silhouette and halo are shader-made.
    add([[0,0,9.93]],(1,1,1),1.62,9)

    # Distant grains, visible falling snow, and very few large soft flakes.
    n = round(12_500*q)
    p = np.column_stack((rng.uniform(-45,45,n),rng.uniform(-45,45,n),rng.uniform(-7,33,n)))
    col = _palette(rng,n,[(1.9,1.52,.85),(2.30,1.97,1.28),(2.2,1.25,1.85)],
                   weights=[.43,.32,.25])
    col *= rng.uniform(.40,1.20,(n,1))
    add(p,col,rng.uniform(.090,.216,n),4)

    n = round(2_600*q)
    p = np.column_stack((rng.uniform(-18,18,n),rng.uniform(-18,18,n),rng.uniform(-4,27,n)))
    col = _palette(rng,n,[(2.65,2.20,1.3),(2.95,2.66,1.95),(2.80,1.75,2.40)],
                   weights=[.42,.32,.26])
    col *= rng.uniform(.62,1.28,(n,1))
    add(p,col,rng.uniform(.1125,.275,n),5,rng.uniform(.45,1.15,n))

    n = round(65*q)
    p = np.column_stack((rng.uniform(-16,16,n),rng.uniform(-10,12,n),rng.uniform(-3,20,n)))
    col = _palette(rng,n,[(.50,.40,.19),(.44,.34,.20),(.47,.23,.37)],weights=[.42,.32,.26])
    add(p,col,rng.uniform(.50,1.12,n),12,rng.uniform(.35,.85,n))

    # Additional layers use their own random stream. Ground/background edits
    # therefore do not shuffle the approved ribbon, pearls or star geometry.
    extra = np.random.default_rng(np.random.SeedSequence([seed,820]))

    # A clear intermediate size between fine floor dust and large flares.
    # These grains cover the spaces between rings, starting outside the base.
    n = round(11_000*q)
    r = np.sqrt(extra.uniform(3.8**2,16.5**2,n))
    a = extra.uniform(0,2*np.pi,n)
    col = _palette(extra,n,[(3.40,2.65,1.45),(3.55,3.00,1.85),(3.40,1.80,2.70)],
                   weights=[.44,.30,.26])
    col *= extra.uniform(.65,1.10,(n,1))
    p = np.column_stack((r*np.cos(a),r*np.sin(a),extra.uniform(.025,.10,n)))
    add(p,col,extra.uniform(.105,.220,n),13)

    # Lightly fill the outer disk without brightening its inner orbit.
    n = round(15_000*q)
    r = np.sqrt(extra.uniform(3.2**2,16.6**2,n))
    a = extra.uniform(0,2*np.pi,n)
    col = _palette(extra,n,[(1.85,1.46,.78),(2.0,1.64,1.0),(1.95,1.08,1.62)],
                   weights=[.44,.30,.26])
    col *= extra.uniform(.20,.58,(n,1))
    p = np.column_stack((r*np.cos(a),r*np.sin(a),extra.normal(.025,.04,n)))
    add(p,col,extra.uniform(.055,.110,n),0)

    # Forty percent more distant stars and mid-distance snow. Their bright
    # cores are larger; the separate large, defocused bokeh layer is not.
    n = round(5_000*q)
    p = np.column_stack((extra.uniform(-45,45,n),extra.uniform(-45,45,n),extra.uniform(-7,33,n)))
    col = _palette(extra,n,[(2.20,1.80,1.14),(2.60,2.30,1.62),(2.40,1.50,2.10)],
                   weights=[.43,.32,.25])
    col *= extra.uniform(.45,1.20,(n,1))
    add(p,col,extra.uniform(.090,.216,n),4)

    n = round(1_040*q)
    p = np.column_stack((extra.uniform(-18,18,n),extra.uniform(-18,18,n),extra.uniform(-4,27,n)))
    col = _palette(extra,n,[(2.80,2.35,1.45),(3.05,2.75,2.05),(2.95,1.90,2.55)],
                   weights=[.42,.32,.26])
    col *= extra.uniform(.62,1.28,(n,1))
    add(p,col,extra.uniform(.1125,.275,n),5,extra.uniform(.45,1.15,n))

    # A loose three-dimensional transition connects the disk to the sky.
    # Exponential height gives many low grains and a few higher drifting ones.
    n = round(5_000*q)
    r = np.sqrt(extra.uniform(7.0**2,22.0**2,n))
    a = extra.uniform(0,2*np.pi,n)
    z = extra.exponential(1.0,n)+.08
    edge = np.clip((r-10.0)/13.0,0.0,1.0)
    fade = (1.0-edge*edge*(3.0-2.0*edge))*np.exp(-z*.13)
    col = _palette(extra,n,[(2.80,2.20,1.28),(2.85,2.45,1.65),(2.65,1.50,2.20)],
                   weights=[.45,.30,.25])
    col *= (fade*extra.uniform(.30,.72,n))[:,None]
    add(np.column_stack((r*np.cos(a),r*np.sin(a),z)),
        col,extra.uniform(.085,.205,n),14,extra.uniform(.20,.65,n))

    # Short sprays of white needles protrude from gaps between the pink ribbons.
    branch_count = 30
    height = rng.uniform(.09, .78, (branch_count, 1, 1))
    radius, _, z = helix_path(height)
    axis = rng.uniform(0, math.tau, (branch_count, 1, 1))
    frond = np.linspace(-1, 1, 6).reshape(1, 6, 1)
    samples = round(87 * q)
    t = rng.random((branch_count, 6, samples))
    r = radius * (.47 + (.68 - .19 * np.abs(frond)) * t) + .17 * t
    angle = axis + .52 * frond * t + rng.normal(0, .035, t.shape)
    z = z - (.32 + .16 * np.abs(frond)) * t + rng.normal(0, .11, t.shape)
    p = np.column_stack(((r * np.cos(angle)).ravel(), (r * np.sin(angle)).ravel(), z.ravel()))
    color = _palette(rng, len(p), [(2.12, 2.04, 2.15), (2.32, 2.29, 2.32)])
    color *= (.76 - .51 * t.ravel() ** 2)[:, None]
    add(p, color, rng.uniform(.047, .106, len(p)), 3)

    # A translucent frost bed sits beneath the four brighter ring edges.
    n = round(39_000 * q)
    angle = rng.uniform(0, math.tau, n)
    radius = np.sqrt(rng.uniform(0, 11.8 ** 2, n))
    edge = np.clip((radius - 3.0) / (8.25 + .44 * np.sin(angle * 5)), 0, 1)
    feather = 1.0 - edge * edge * (3.0 - 2.0 * edge)
    veins = .28 + .72 * (.5 + .5 * np.sin(3.2 * radius + 1.6 * np.sin(angle * 7))) ** 1.5
    color = _palette(rng, n, [(.58, .92, 1.55), (.91, 1.15, 1.63), (.93, .89, 1.32)])
    color *= (feather * veins * rng.uniform(.34, 1.0, n))[:, None]
    frost = np.column_stack((radius * np.cos(angle), radius * np.sin(angle),
                             rng.normal(-.032, .023, n)))
    add(frost, color, rng.uniform(.060, .183, n), 16, radius)

    # Ice-blue flakes drift through the sky.
    n = max(70, round(136 * q))
    p = np.column_stack((rng.uniform(-17, 17, n), rng.uniform(-13, 15, n),
                         rng.uniform(1, 23, n)))
    color = _palette(rng, n, [(.70, 1.30, 1.79), (.95, 1.45, 1.93)])
    add(p, color, rng.uniform(.23, .48, n), 17, rng.uniform(.30, .88, n))

    # Fish share orbital paths within each school, with independent tail phases.
    school_orbits = ((5.2, -.28), (6.6, .23), (8.0, -.22),
                     (9.5, .18), (10.8, -.16), (12.2, .13))
    for school, (radius, speed) in enumerate(school_orbits):
        n = round((20 + school * 3) * math.sqrt(q))
        angle = school * 2.17 + rng.normal(0, .19, n)
        height = -.82 - .17 * school + rng.normal(0, .22, n)
        fish = np.column_stack((radius + rng.normal(0, .63, n), angle, height))
        color = _palette(rng, n, [(.70, 1.50, 2.68), (.75, 2.02, 2.32), (1.15, 1.38, 2.45)])
        add(fish, color, rng.uniform(.25, .64, n), 18, speed)
        n *= 29
        age = rng.beta(1.3, 1.65, n) * 4.2
        wake = np.column_stack((radius + rng.normal(0, .28 + .16 * age, n), age,
                                -.82 - .17 * school + rng.normal(0, .16 + .075 * age, n)))
        color = _palette(rng, n, [(.47, 1.18, 2.70), (.71, 1.34, 2.34),
                                  (1.61, .79, 1.57), (1.69, 1.36, .76)])
        color *= ((1.0 - age / 4.2) ** 1.45 * rng.uniform(.35, 1.0, n))[:, None]
        size = rng.uniform(.038, .126, n)
        size[rng.random(n) < .13] *= 2.45
        add(wake, color, size, 20, speed)

    # The whale size is a fraction of the projected tree height.
    add([[7.5, -.62, -.62]], (1.02, 1.81, 2.73), 2.0 / 3.0, 19, school_orbits[0][1])

    # Each speck samples an earlier part of the school’s flight. Older
    # specks spread outward, lose their glow, and leave a diffuse tail.
    dust = np.random.default_rng(509)
    n = round(4_800 * math.sqrt(q))
    age = dust.beta(1.35, 1.55, n) * 3.6
    spread = .025 + .043 * age
    path = np.column_stack((dust.normal(0, spread, n), age, dust.normal(0, spread * .70, n)))
    color = _palette(dust, n, [(.55, 1.36, 3.20), (.87, 1.58, 2.87),
                               (2.36, 1.86, 1.08), (2.50, 1.16, 2.18)])
    color *= dust.uniform(.27, 1.0, (n, 1))
    add(path, color, dust.uniform(1.1, 4.1, n), 21)
    n = round(950 * math.sqrt(q))
    age = dust.uniform(.10, 3.40, n)
    spread = .039 + .043 * age
    path = np.column_stack((dust.normal(0, spread, n), age, dust.normal(0, .86 * spread, n)))
    color = _palette(dust, n, [(.13, .41, 1.13), (.44, .20, .62), (.53, .36, .30)])
    add(path, color, dust.uniform(4.5, 15.0, n), 21)

    scene = np.ascontiguousarray(np.concatenate(blocks),dtype="f4")
    kind = scene[:,8].astype(int)
    ground = (kind==0)|(kind==13)|(((kind==7)|(kind==10))&(scene[:,2]<.25))
    radius = np.linalg.norm(scene[ground,:2],axis=1)
    edge = np.clip((radius-10.5)/6.5,0.0,1.0)
    fade = 1.0-edge*edge*(3.0-2.0*edge)
    scene[ground,3:6] *= fade[:,None]
    # Spread the last orbits instead of terminating every layer at one radius.
    spread = .10*np.maximum(radius-10.0,0.0)**2
    scene[ground,:2] *= (1.0+spread/np.maximum(radius,1e-4))[:,None]
    return scene


def build_silk_ribbon(samples=1800):
    """A faint continuous underlay for the broad particle sheet."""
    t = np.linspace(0,1,samples,dtype="f4")
    meshes,indices = [],[]
    offset = 0
    for track in range(2):
        r,a,z = helix_path(t,.018*track*(1-t))
        width = ribbon_width(t)*(1.0 if track==0 else .65)
        slope = -.90*RIBBON_RADIUS/(RIBBON_TOP-RIBBON_BOTTOM)*np.maximum(1-t,1e-4)**(-.10)
        color = np.tile(np.array((1.05,.55,.79) if track==0 else (.65,.47,.66),dtype="f4"),(samples,1))
        color = crown_tint(color,t)
        vertices = np.empty((2*samples,8),dtype="f4")
        for side in (0,1):
            sign = -1 if side==0 else 1
            rr = r+sign*width*slope
            vertices[side::2,:3] = np.column_stack((rr*np.cos(a),rr*np.sin(a),z+sign*width))
            vertices[side::2,3:6] = color
            vertices[side::2,6] = sign
            vertices[side::2,7] = t
        k = np.arange(samples-1,dtype="i4")*2
        faces = np.stack((k,k+1,k+2,k+2,k+1,k+3),axis=1).ravel()
        meshes.append(vertices)
        indices.append(faces+offset)
        offset += len(vertices)
    return np.concatenate(meshes),np.concatenate(indices)


def camera_matrices(aspect, distance, yaw, pitch, target_z=4.1):
    """OpenGL perspective/view matrices in column-vector convention (Z up)."""
    target = np.array([0.0, 0.0, target_z], dtype="f8")
    eye = target + distance * np.array([
        np.cos(pitch) * np.cos(yaw),
        np.cos(pitch) * np.sin(yaw),
        np.sin(pitch),
    ], dtype="f8")
    forward = target - eye
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, [0.0, 0.0, 1.0])
    right /= np.linalg.norm(right)
    up = np.cross(right, forward)
    view = np.eye(4, dtype="f4")
    view[:3, :3] = np.stack((right, up, -forward)).astype("f4")
    view[:3, 3] = [-right @ eye, -up @ eye, forward @ eye]
    fov, near, far = math.radians(47), 0.1, 180.0
    scale = 1.0 / math.tan(fov * .5)
    projection = np.zeros((4, 4), dtype="f4")
    projection[0, 0] = scale / aspect
    projection[1, 1] = scale
    projection[2, 2] = (far + near) / (near - far)
    projection[2, 3] = 2 * near * far / (near - far)
    projection[3, 2] = -1
    return projection @ view, view


PARTICLE_VS = """#version 330 core
uniform mat4 u_mvp;
uniform mat4 u_tree_mvp;
uniform float u_tree_zoom;
uniform float u_time;
uniform float u_pixel_scale;
uniform float u_aspect;
uniform float u_opening;
uniform float u_opening_time;
uniform vec4 u_school_motion;
uniform vec3 u_school_orbit;
uniform float u_reveal;
uniform float u_background;
uniform float u_star_gain;
uniform vec3 u_star_pos;
in vec3 in_pos;
in vec3 in_color;
in float in_size;
in float in_phase;
in float in_kind;
in float in_speed;
out vec3 v_color;
out float v_phase;
out float v_speed;
out float v_opening_gain;
out vec2 v_heading;
flat out int v_kind;

float school_close_pass(float time) {
    return smoothstep(13.40, 15.65, time)
         * (1.0 - smoothstep(17.05, 19.0, time));
}

float school_settle(float time) {
    return smoothstep(u_school_orbit.z, u_school_motion.y, time);
}

float school_angle(float time, float offset) {
    float age = clamp(time, u_school_motion.x, u_school_motion.y) - u_school_motion.x;
    return u_school_motion.z - u_school_motion.w * age
           + offset * mix(1.0, 2.9, school_close_pass(time));
}

vec2 school_sweep(float time, float offset, vec2 spread) {
    float close_pass = school_close_pass(time);
    float a = school_angle(time, offset);
    // Bring the second pass down into the foreground and fan the fish out.
    float c = cos(a);
    float s = sin(a);
    float width = 1.0 + spread.x * mix(1.0, 1.8, close_pass);
    float height = mix(.78 + spread.y, .22, close_pass);
    float x = -width * c;
    float y = -height * s + .075 * (c * c - s * s)
            + close_pass * (.14 + 3.6 * spread.y);
    return vec2(x, y);
}

vec4 school_ground(float time, float after, float offset) {
    // Rotate from sweep coordinates to world coordinates without changing the bearing.
    // Integrate the eased speed so schools turn gradually once they reach the base.
    const float turn_time = 1.75;
    float t = clamp(after / turn_time, 0.0, 1.0);
    float eased_time = turn_time * t * t * t * (1.0 - .5 * t) + max(0.0, after - turn_time);
    float arc = -u_school_motion.w * after + (in_speed + u_school_motion.w) * eased_time;
    float a = school_angle(time, offset) + u_school_orbit.x - 1.57079632679 + arc;
    float radius = in_pos.x + .26 * sin(a * 2.0 + in_phase * .22);
    vec3 p = vec3(radius * vec2(cos(a), sin(a)),
                  in_pos.z + .31 * sin(a * 1.7 + in_phase * .24));
    return u_tree_mvp * vec4(p, 1.0);
}

vec2 school_project(float time, float offset, vec2 spread, vec4 ground) {
    return mix(school_sweep(time, offset, spread), ground.xy / max(ground.w, .1),
               school_settle(time));
}

void main() {
    int kind = int(in_kind + 0.5);
    vec3 p = in_pos;
    if (kind == 5 || kind == 12) {
        p.z = mod(in_pos.z - u_time * in_speed + 38.0, 29.0) - 4.0;
        p.x += sin(u_time * 0.39 + in_phase) * 0.85;
        p.y += cos(u_time * 0.28 + in_phase * 0.81) * 0.48;
    } else if (kind == 17) {
        p.z = mod(in_pos.z - u_time * in_speed + 4.0, 28.0) - 4.0;
        p.x += .48 * sin(u_time * .34 + in_phase);
        p.y += .32 * cos(u_time * .25 + in_phase);
    } else if (kind == 1 || kind == 2 || kind == 3 || kind == 7 || kind == 8 || kind == 10 || kind == 11) {
        float a = u_time * ((p.z < .40) ? .014 : .065);
        p.xy = mat2(cos(a), -sin(a), sin(a), cos(a)) * p.xy;
        float taper = clamp((9.50 - p.z) / 2.5, 0.0, 1.0);
        p.xy += 0.012 * taper * vec2(sin(u_time * 1.2 + in_phase),
                                     cos(u_time * 1.1 + in_phase));
    } else if (kind == 0 || kind == 13 || kind == 14 || kind == 15 || kind == 16) {
        float a = u_time * 0.014;
        p.xy = mat2(cos(a), -sin(a), sin(a), cos(a)) * p.xy;
        if (kind == 14) {
            p.z += .13*sin(u_time*in_speed+in_phase);
            p.xy += .18*vec2(sin(u_time*.19+in_phase),cos(u_time*.17+in_phase));
        }
    }
    float opening_gain = 1.0;
    if (u_opening > 0.0) {
        if (kind == 9) {
            float a = u_time * .065;
            p = u_star_pos;
            p.xy = mat2(cos(a), -sin(a), sin(a), cos(a)) * p.xy;
            opening_gain = u_star_gain;
        } else if (kind == 15) {
            float delay = .18 * in_speed;
            float ripple = u_opening_time - 1.30 - delay;
            float wave = smoothstep(0.0, .16, ripple) *
                         (1.0 - smoothstep(.18, .65, ripple));
            float lit = smoothstep(.08, .95, ripple);
            opening_gain = mix(1.0, .06 + .94 * lit + .75 * wave, u_opening);
        } else if (kind == 16) {
            opening_gain = smoothstep(.78, 1.90 + .15 * in_speed, u_opening_time);
        } else if (kind == 1 || kind == 2 || kind == 3 || kind == 8 ||
                   kind == 11 || (kind == 10 && p.z > .4)) {
            bool ribbon = kind == 1 || kind == 2;
            float height = ribbon ? in_speed : clamp((in_pos.z - .88) / 8.62, 0.0, 1.0);
            float behind = u_reveal - height;
            float reveal = ribbon ? smoothstep(-.003, .017, behind) : smoothstep(.005, .052, behind);
            if (kind == 3 || kind == 8 || kind == 11 || kind == 10) {
                reveal = smoothstep(.02, .19, behind);
            }
            opening_gain = mix(1.0, reveal, u_opening);
            if (kind == 1 || kind == 2) {
                // A brief pearly gleam follows the gold star around the cone.
                opening_gain += 1.15 * u_opening * reveal *
                                (1.0 - smoothstep(.014, .064, behind));
            }
        } else {
            opening_gain = u_background;
            if (kind == 6) {
                opening_gain *= .62 + .38 * (1.0 - u_opening);
            }
        }
    }
    float settle = school_settle(u_opening_time);
    if (kind == 18) {
        opening_gain = mix(1.30 * smoothstep(u_school_motion.x, 1.55, u_opening_time), 1.0, settle);
    } else if (kind == 20) {
        opening_gain = settle;
    } else if (kind == 21) {
        float age = in_pos.y;
        float clock = u_opening_time - age;
        float wake = smoothstep(.68, 2.1, clock) * (1.0 - smoothstep(21.55, 24.7, u_opening_time));
        opening_gain = wake * (1.0 - smoothstep(.10, 3.70, age));
    }
    if (opening_gain <= 0.001) {
        gl_Position = vec4(2.0, 2.0, 2.0, 1.0);
        gl_PointSize = 1.0;
        return;
    }
    bool tree = kind == 1 || kind == 2 || kind == 3 || kind == 6 ||
                kind == 8 || kind == 9 || kind == 11 ||
                (kind == 10 && in_pos.z > .4) ||
                (kind == 7 && length(in_pos.xy) < 1.0);
    bool floor_particle = kind == 0 || kind == 7 || kind == 10 || kind == 13 ||
                          kind == 14 || kind == 15 || kind == 16;
    vec4 clip = ((tree || floor_particle) ? u_tree_mvp : u_mvp) * vec4(p, 1.0);
    gl_Position = clip;
    v_heading = vec2(1.0, 0.0);
    float sz = in_size * u_pixel_scale / max(clip.w, 0.1);
    if (kind == 6) sz *= 1.0 + 0.11 * sin(u_time * 3.4 + in_phase);
    if (kind == 0) sz *= 1.36;
    if (kind == 13) sz *= 1.15;
    if (kind == 1) sz *= 1.12;
    if (kind == 5) sz *= 1.25;
    // Reserve halo space around the star; its physical silhouette stays fixed.
    if (kind == 9) sz *= 1.6 * (1.0 - .38 * u_opening);
    float max_size = (kind == 9) ? 153.6 : ((kind == 6) ? 96.0 : ((kind == 12) ? 52.0 : ((kind == 5) ? 16.0 : ((kind == 13) ? 10.0 : ((kind == 11 || kind == 10) ? 24.0 : ((kind == 4 || kind == 7) ? 9.0 : 12.0))))));
    if (kind == 17) max_size = 23.0;
    if (kind == 18) max_size = 29.0;
    if (kind == 20) max_size = 13.0;
    if (kind == 18) {
        vec2 spread = vec2(.105 * sin(in_phase * 2.91) + .070 * sin(in_pos.z * 2.8),
                           .086 * cos(in_phase * 3.17) + .042 * sin(in_pos.x));
        float offset = .34 - .67 * fract(in_pos.y * .137 + in_phase * .276);
        float close_pass = school_close_pass(u_opening_time);
        float after = u_school_orbit.y;
        float next_time = u_opening_time + .016;
        float next_after = after + clamp(next_time - u_school_motion.y, 0.0, .016);
        vec4 ground = school_ground(u_opening_time, after, offset);
        vec2 orbit = school_project(u_opening_time, offset, spread, ground);
        vec2 ahead = school_project(next_time, offset, spread, school_ground(next_time, next_after, offset));
        v_heading = normalize((ahead - orbit) * vec2(u_aspect, -1.0) + vec2(1e-6, 0.0));
        gl_Position = vec4(orbit, 0.0, 1.0);
        float near_scale = (1.0 - orbit.y * .24) * mix(1.0, 2.15, close_pass);
        float ground_size = in_size * u_pixel_scale / max(ground.w, .1);
        sz = mix(in_size * .076 * u_pixel_scale * near_scale, ground_size, settle);
        max_size = mix(mix(52.0, 104.0, close_pass), 29.0, settle);
    } else if (kind == 20) {
        float age = in_pos.y;
        float after = u_school_orbit.y;
        float wake_time = min(u_opening_time, u_school_motion.y) - max(0.0, age - after);
        float offset = (.38 + .05 * age) * sin(in_phase * 3.07);
        gl_Position = school_ground(wake_time, max(0.0, after - age), offset);
        sz = in_size * u_pixel_scale / max(gl_Position.w, .1);
    } else if (kind == 21) {
        float wake_time = u_opening_time - in_pos.y;
        float wake_close = school_close_pass(wake_time);
        vec2 orbit = school_sweep(wake_time, .20, in_pos.xz);
        gl_Position = vec4(mix(orbit, vec2(0.0, -.58) + orbit * .27,
                              school_settle(wake_time)), 0.0, 1.0);
        sz = in_size * u_pixel_scale / 860.0 * mix(1.0, 1.5, wake_close);
        max_size = 22.0;
    }
    gl_PointSize = clamp(sz, 1.5, max_size) * (tree ? u_tree_zoom : 1.0);
    v_color = in_color;
    // Compare radial depth with the cone axis using the existing MVP.
    // The front glitters strongly; the far side remains softly visible.
    float axis_w = (u_mvp * vec4(0.0,0.0,p.z,1.0)).w;
    float facing = clamp((axis_w-clip.w)/max(length(p.xy),.05),-1.0,1.0);
    if (kind == 1 || kind == 2 || kind == 8) {
        v_color *= .48+.52*smoothstep(-.65,.65,facing);
    } else if (kind == 3 || kind == 11) {
        v_color *= .78+.22*smoothstep(-.65,.65,facing);
    }
    v_phase = in_phase;
    v_speed = (kind == 1 || kind == 2) ? 0.0 : in_speed;
    v_opening_gain = opening_gain;
    v_kind = kind;
}
"""

SEGMENT_DISTANCE_GLSL = """
float segment_distance(vec2 p, vec2 start, vec2 end) {
    vec2 arm = end - start;
    return length(p - start - clamp(dot(p - start, arm) / dot(arm, arm), 0.0, 1.0) * arm);
}
"""


FISH_EMISSION_GLSL = """
float fish_oval(vec2 p, vec2 center, vec2 radii) {
    return (length((p - center) / radii) - 1.0) * min(radii.x, radii.y);
}

vec3 fish_emission(vec2 p, vec2 heading, bool whale) {
    vec2 forward = normalize(heading);
    // Keep the top of the silhouette facing upward in both directions.
    vec2 down = vec2(-forward.y, forward.x) * (forward.x < 0.0 ? -1.0 : 1.0);
    vec2 q = vec2(dot(p, forward), dot(p, down));
    float stroke = u_time * (whale ? 2.2 : 7.0) + v_phase;
    float flutter = sin(stroke + (whale ? 2.6 * q.x : 0.0));
    q.y += (whale ? .24 : .18) * flutter * smoothstep(.12, .90, -q.x);
    float body = fish_oval(q, vec2(.13, -.03), whale ? vec2(.56, .24) : vec2(.49, .22));
    body = min(body, fish_oval(q, vec2(-.34, .015), whale ? vec2(.35, .115) : vec2(.30, .10)));
    float tail = segment_distance(q, vec2(-.56, .015), vec2(-.81, .015)) - .043;
    tail = min(tail, segment_distance(q, vec2(-.72, .02), vec2(-.90, -.20)) - .055);
    tail = min(tail, segment_distance(q, vec2(-.72, .02), vec2(-.91, .17)) - .056);
    float fin_tip = whale ? .38 + .055 * sin(stroke - .65) : .26;
    float fin = segment_distance(q, vec2(.04, .12), vec2(-.23, fin_tip)) - .040;
    float outline = min(min(body, tail), fin);
    float aa = max(fwidth(outline), .016);
    float fill = 1.0 - smoothstep(-aa, aa, outline);
    float rim = exp(-abs(outline) * (whale ? 38.0 : 25.0));
    float grain = .64 + .36 * sin(q.x * 89.0 + sin(q.y * 143.0) + v_phase);
    float eye = 1.0 - smoothstep(.027, .046, length(q - vec2(.48, -.071)));
    float belly = q.y - .13 + .10 * q.x * q.x;
    float underside = exp(-32.0 * belly * belly);
    vec3 light = v_color * (fill * (.13 + .27 * underside) + rim * (.19 + .48 * grain))
               + vec3(.52, .83, 1.0) * eye * .80;
    if (whale) {
        // Long throat pleats follow the arc of the belly and taper into the skin.
        float axis = q.y + .35 * (q.x - .13) * (q.x - .13) + .018 * sin(q.x * 7.0);
        float throat = smoothstep(-.36, -.12, q.x) * (1.0 - smoothstep(.51, .69, q.x))
                     * smoothstep(.008, .050, axis) * (1.0 - smoothstep(-.036, -.006, body));
        float ridge = .5 + .5 * cos(axis * 225.0);
        vec3 pleats = mix(vec3(.02, .07, .16), vec3(.52, 1.26, 1.85), ridge * ridge);
        light = mix(light, v_color * .14 + pleats, .90 * throat);
    }
    return light;
}
"""


PARTICLE_FS = """#version 330 core
uniform float u_time;
uniform float u_density_normalizer;
in vec3 v_color;
in float v_phase;
in float v_speed;
in float v_opening_gain;
in vec2 v_heading;
flat in int v_kind;
out vec4 frag;
""" + SEGMENT_DISTANCE_GLSL + FISH_EMISSION_GLSL + """
// Unit five-point star: outer radius 0.83, inner/outer ratio 0.46.
// p uses an upward-positive Y coordinate. There is one point at the top.
float star5_sdf(vec2 p) {
    const vec2 v[10] = vec2[10](
        vec2(0.0, 1.0),
        vec2(0.27038122, 0.37214782),
        vec2(0.95105652, 0.30901699),
        vec2(0.43748599, -0.14214782),
        vec2(0.58778525, -0.80901699),
        vec2(0.0, -0.46),
        vec2(-0.58778525, -0.80901699),
        vec2(-0.43748599, -0.14214782),
        vec2(-0.95105652, 0.30901699),
        vec2(-0.27038122, 0.37214782)
    );
    p /= 0.83;
    float d2 = 100.0;
    bool inside = false;
    for (int i = 0; i < 10; ++i) {
        vec2 a = v[i];
        vec2 b = v[(i+1)%10];
        vec2 e = b-a;
        vec2 w = p-a;
        vec2 nearest = w-e*clamp(dot(w,e)/dot(e,e),0.0,1.0);
        d2 = min(d2,dot(nearest,nearest));
        if ((a.y > p.y) != (b.y > p.y)) {
            float crossing_x = a.x+(p.y-a.y)*(b.x-a.x)/(b.y-a.y);
            if (p.x < crossing_x) inside = !inside;
        }
    }
    return 0.83*sqrt(d2)*(inside ? -1.0 : 1.0);
}

vec3 star5_emission(vec2 point_coord, float time) {
    // OpenGL's default point-coordinate origin is upper-left.
    vec2 p = vec2(point_coord.x,-point_coord.y)*1.6;
    float sd = star5_sdf(p);
    // Round the very sharp polygon corners by 0.006 sprite units.
    sd -= 0.006;
    float aa = max(fwidth(sd),0.006);
    float coverage = 1.0-smoothstep(-aa,aa,sd);
    float center = exp(-dot(p,p)*6.0);
    vec3 champagne = vec3(3.55,2.26,0.75);
    vec3 warm_white = vec3(9.5,8.6,6.8);
    vec3 body = mix(champagne,warm_white,center)*coverage;
    // Smooth outline haze, no random cloud and no extra four-ray cross.
    float halo = exp(-max(sd,0.0)*7.0)*(1.0-coverage)*0.32;
    vec3 glow = vec3(1.25,0.88,0.42)*halo;
    glow += vec3(1.0,.87,.55)*.12*exp(-dot(p,p)*3.0)*(1.0-coverage);
    glow *= 1.0-smoothstep(1.30,1.60,length(p));
    float pulse = 0.96+0.04*sin(time*1.7);
    return (body+glow)*pulse;
}

float snowflake_emission(vec2 p) {
    float angle = atan(p.y, p.x) + v_phase + u_time * v_speed * .30;
    float wedge = mod(angle + .523599, 1.047198) - .523599;
    vec2 q = length(p) * vec2(cos(wedge), abs(sin(wedge)));
    float shape = segment_distance(q, vec2(0.0), vec2(.80, 0.0));
    shape = min(shape, segment_distance(q, vec2(.33, 0.0), vec2(.51, .17)));
    shape = min(shape, segment_distance(q, vec2(.56, 0.0), vec2(.71, .16)));
    float aa = max(fwidth(shape), .032);
    return .96 * (1.0 - smoothstep(.025, .025 + aa, shape))
         + .13 * exp(-90.0 * shape * shape) * (1.0 - smoothstep(.73, 1.0, length(p)));
}

void main() {
    vec2 p = gl_PointCoord*2.0-1.0;
    float rr = dot(p,p);
    // Compute star derivatives over the full sprite before any circular cut.
    if (v_kind == 9) {
        frag = vec4(star5_emission(p,u_time) * v_opening_gain,1.0);
        return;
    }
    if (v_kind == 17) {
        float shimmer = .42 + .58 * pow(.5 + .5 * sin(v_phase + u_time * v_speed * 3.0), 2.0);
        frag = vec4(v_color * snowflake_emission(p) * shimmer * .50 * v_opening_gain, 1.0);
        return;
    }
    if (v_kind == 18) {
        frag = vec4(fish_emission(p, v_heading, false) * .76 * v_opening_gain, 1.0);
        return;
    }
    if (v_kind == 20 || v_kind == 21) {
        float flicker = .65 + .35 * sin(v_phase * 5.0 + u_time * 3.4);
        float core = .78 * exp(-rr * 17.0) + .22 * exp(-rr * 5.0);
        frag = vec4(v_color * core * flicker * v_opening_gain, 0.0);
        return;
    }
    if (rr > 1.0) discard;
    float glow = 0.0;
    if (v_kind == 16) {
        vec2 sliver = vec2(p.x + .45 * p.y, p.y);
        float facet = 1.0 - smoothstep(.26, .76, abs(sliver.x) + 1.42 * abs(sliver.y));
        glow = .47 * facet + .42 * exp(-rr * 8.0);
    } else if (v_kind == 0 || v_kind == 15) {
        glow = .68*exp(-rr*15.0)+.012*exp(-rr*3.0);
    } else if (v_kind == 1) {
        glow = .90*exp(-rr*14.0)+.035*exp(-rr*3.0);
    } else if (v_kind == 2) {
        glow = 1.10*exp(-rr*18.0)+.020*exp(-rr*3.0);
    } else if (v_kind == 3) {
        glow = .85*exp(-rr*13.0)+.020*exp(-rr*2.5);
    } else if (v_kind == 4) {
        glow = .90*exp(-rr*12.0)+.018*exp(-rr*3.0);
    } else if (v_kind == 5) {
        float a = v_phase*1.9;
        vec2 q = mat2(cos(a),-sin(a),sin(a),cos(a))*p;
        float diamond = 1.0-smoothstep(.32,.63,abs(q.x)+.80*abs(q.y));
        float shape = fract(v_phase*3.34)>.82 ? diamond : exp(-rr*9.0);
        glow = .60*exp(-rr*10.0)+.18*shape;
    } else if (v_kind == 6) {
        glow = .95*exp(-rr*7.0)+.025*exp(-rr*2.0);
    } else if (v_kind == 7) {
        float cross = exp(-abs(p.x)*24.0)*exp(-abs(p.y)*2.8)
                    + exp(-abs(p.y)*24.0)*exp(-abs(p.x)*2.8);
        glow = 1.15*exp(-rr*25.0)+.075*cross;
    } else if (v_kind == 8) {
        glow = .70*exp(-rr*12.0)+.045*exp(-rr*2.8);
    } else if (v_kind == 10) {
        float rays = exp(-abs(p.x)*30.0)*exp(-abs(p.y)*2.4)
                   + exp(-abs(p.y)*30.0)*exp(-abs(p.x)*2.4);
        glow = .90*exp(-rr*35.0)+.20*rays;
    } else if (v_kind == 11) {
        glow = .95*exp(-rr*9.0)+.07*exp(-rr*2.7);
    } else if (v_kind == 12) {
        glow = .25*(1.0-smoothstep(.55,1.0,sqrt(rr)))+.18*exp(-rr*3.0);
    } else if (v_kind == 13) {
        glow = .95*exp(-rr*12.0)+.012*exp(-rr*2.5);
    } else if (v_kind == 14) {
        glow = .90*exp(-rr*12.0)+.015*exp(-rr*3.0);
    }
    float pulse = .84+.16*sin(u_time*(1.5+v_speed)+v_phase*7.2);
    if (v_kind == 4) {
        pulse = .70+.30*pow(.5+.5*sin(u_time*2.3+v_phase*6.8),3.0);
    } else if (v_kind == 10) {
        pulse = .35+.65*pow(.5+.5*sin(u_time*(1.4+v_speed)+v_phase),5.0);
    } else if (v_kind == 11) {
        pulse = .80+.20*sin(u_time*(1.1+v_speed)+v_phase);
    } else if (v_kind == 6 || v_kind == 12) {
        pulse = .95+.05*sin(u_time*1.3+v_phase);
    }
    float gain = .46;
    if      (v_kind == 1) gain = .31;
    else if (v_kind == 15) gain = .80;
    else if (v_kind == 2) gain = .36;
    else if (v_kind == 3) gain = .40;
    else if (v_kind == 4) gain = 1.05;
    else if (v_kind == 5) gain = .58;
    else if (v_kind == 6) gain = .75;
    else if (v_kind == 7) gain = .85;
    else if (v_kind == 8) gain = .30;
    else if (v_kind == 10) gain = 1.10;
    else if (v_kind == 11) gain = .78;
    else if (v_kind == 12) gain = .45;
    else if (v_kind == 13) gain = .70;
    else if (v_kind == 14) gain = .75;
    vec3 emission = v_color*glow;
    if (v_kind == 11) {
        emission += vec3(1.0,.94,.95)*.50*exp(-rr*40.0);
    }
    float normalization = v_kind == 6 ? 1.0 : u_density_normalizer;
    frag = vec4(emission*pulse*gain*normalization*v_opening_gain,1.0);
}
"""


SPRITE_VS = """#version 330 core
in vec2 in_position;
uniform vec2 u_center;
uniform vec2 u_radius;
out vec2 v_uv;
void main() {
    v_uv = vec2(in_position.x, -in_position.y) * 1.10;
    gl_Position = vec4(u_center + in_position * u_radius, 0.0, 1.0);
}
"""

WHALE_FS = """#version 330 core
uniform float u_time;
uniform float u_opacity;
uniform float u_turn;
uniform float u_bank;
uniform vec3 v_color;
uniform float v_phase;
in vec2 v_uv;
out vec4 frag;
""" + SEGMENT_DISTANCE_GLSL + FISH_EMISSION_GLSL + """
void main() {
    vec2 p = mat2(cos(u_bank), -sin(u_bank), sin(u_bank), cos(u_bank)) * v_uv;
    p.x /= mix(.36, 1.0, smoothstep(0.0, .80, abs(u_turn)));
    float facing = u_turn < 0.0 ? -1.0 : 1.0;
    vec3 light = fish_emission(p, vec2(facing, 0.0), true);
    if (abs(u_turn) < .22) {
        vec3 reverse_light = fish_emission(p, vec2(-facing, 0.0), true);
        light = mix(reverse_light, light, .5 + .5 * smoothstep(0.0, .22, abs(u_turn)));
    }
    float luminance = dot(light, vec3(.2126, .7152, .0722));
    light = mix(light, luminance * vec3(.89, .97, 1.10), .16);
    frag = vec4(light * .65 * u_opacity, 0.0);
}
"""


def draw_whale(gl, program, quad, whale, mvp, width, height, elapsed, opening_time, zoom):
    opacity = smooth_progress(opening_time, 2.65, 9.9)
    if opacity <= 0:
        return
    crown = mvp @ (0.0, 0.0, 9.93, 1.0)
    base = mvp @ (0.0, 0.0, RIBBON_BOTTOM, 1.0)
    tree_height = abs(crown[1] / crown[3] - base[1] / base[3]) * height * .5
    program["u_time"].value = elapsed
    radius, angle, z, r, g, b, fraction, phase, _, speed = whale
    glide = elapsed * 1.05 + phase
    angle += elapsed * speed
    z += .22 * math.sin(glide)
    c, s = math.cos(angle), math.sin(angle)
    center = mvp @ (radius * c, radius * s, z, 1.0)
    direction = math.copysign(1.0, speed)
    ahead = center + direction * (mvp @ (-s, c, 0.0, 0.0))
    if min(center[3], ahead[3]) <= .1:
        return
    x, y = center[:2] / center[3]
    dx, dy = (ahead[:2] / ahead[3] - (x, y)) * (width, -height)
    travel = max(math.hypot(dx, dy), 1e-6)
    bank = .32 * dy / travel * dx / travel + .10 * math.sin(glide)
    # The lit silhouette spans about 82% of its quad from nose to tail.
    extent = tree_height * fraction / (.82 * zoom)
    # The far arc is dimmer so it reads as swimming behind the tree.
    distance_behind = (center[3] - base[3]) / radius
    depth_light = 1.0 - .43 * smooth_progress(distance_behind, -.22, .85)
    program["u_center"].value = (float(x), float(y))
    program["u_radius"].value = (extent * 1.10 / width, extent * 1.10 / height)
    program["u_opacity"].value = opacity * depth_light
    program["v_color"].value = (r, g, b)
    program["v_phase"].value = phase
    program["u_turn"].value = dx / travel
    program["u_bank"].value = bank
    quad.render(gl.TRIANGLE_STRIP)


RIBBON_VS = """#version 330 core
uniform mat4 u_mvp;
uniform float u_time;
in vec3 in_pos;
in vec3 in_color;
in float in_edge;
in float in_progress;
out vec3 v_color;
out float v_edge, v_progress;
void main() {
    vec3 p = in_pos;
    float a = u_time * 0.065;
    p.xy = mat2(cos(a), -sin(a), sin(a), cos(a)) * p.xy;
    vec4 clip = u_mvp * vec4(p, 1.0);
    gl_Position = clip;
    v_edge = in_edge;
    float axis_w = (u_mvp * vec4(0.0,0.0,p.z,1.0)).w;
    float facing = clamp((axis_w-clip.w)/max(length(p.xy),.05),-1.0,1.0);
    v_color = in_color*(.48+.52*smoothstep(-.65,.65,facing));
    v_progress = in_progress;
}
"""

RIBBON_FS = """#version 330 core
uniform float u_time;
uniform float u_opening;
uniform float u_reveal;
in vec3 v_color;
in float v_edge, v_progress;
out vec4 frag;
void main() {
    float center = pow(max(0.0, 1.0 - abs(v_edge)), .80);
    float shimmer = .84 + .16 * sin(v_progress * 200.0 - u_time * 1.6);
    float envelope = smoothstep(0.0, .018, v_progress) *
                     (1.0 - smoothstep(.97, 1.0, v_progress));
    float reveal = smoothstep(-.003, .017, u_reveal - v_progress);
    float intensity = .045 * center * shimmer * envelope * mix(1.0, reveal, u_opening);
    frag = vec4(v_color * intensity, intensity);
}
"""

QUAD_VS = """#version 330 core
in vec2 in_position;
out vec2 v_uv;
void main() {
    v_uv = in_position * 0.5 + 0.5;
    gl_Position = vec4(in_position, 0.0, 1.0);
}
"""

EXTRACT_FS = """#version 330 core
uniform sampler2D u_scene;
uniform float u_threshold;
in vec2 v_uv;
out vec4 frag;
void main() {
    vec3 c = texture(u_scene, v_uv).rgb;
    frag = vec4(max(c - vec3(u_threshold), vec3(0.0)), 1.0);
}
"""

BLUR_FS = """#version 330 core
uniform sampler2D u_tex;
uniform vec2 u_step;
in vec2 v_uv;
out vec4 frag;
void main() {
    vec3 c = texture(u_tex, v_uv).rgb * 0.2270270;
    c += texture(u_tex, v_uv + u_step * 1.3846154).rgb * 0.3162162;
    c += texture(u_tex, v_uv - u_step * 1.3846154).rgb * 0.3162162;
    c += texture(u_tex, v_uv + u_step * 3.2307692).rgb * 0.0702703;
    c += texture(u_tex, v_uv - u_step * 3.2307692).rgb * 0.0702703;
    frag = vec4(c, 1.0);
}
"""

PRESENT_FS = """#version 330 core
uniform sampler2D u_picture;
in vec2 v_uv;
out vec4 frag;
void main() {
    frag = texture(u_picture, v_uv);
}
"""


COMPOSITE_FS = """#version 330 core
uniform sampler2D u_scene;
uniform sampler2D u_bloom;
uniform float u_bloom_strength;
uniform float u_exposure;
uniform float u_aspect;
in vec2 v_uv;
out vec4 frag;
void main() {
    vec3 hdr = texture(u_scene, v_uv).rgb
             + texture(u_bloom, v_uv).rgb * u_bloom_strength;
    vec3 color = vec3(1.0) - exp(-max(hdr, vec3(0.0)) * u_exposure);
    color = pow(color, vec3(1.05));
    vec2 uv = (v_uv - 0.5) * vec2(u_aspect, 1.0);
    vec3 sky = vec3(0.006, 0.004, 0.006)
             + vec3(0.013, 0.007, 0.004) * exp(-dot(uv, uv) * 1.3);
    vec2 floor_cloud = uv - vec2(0.0, -0.34);
    float haze = exp(-((floor_cloud.x*floor_cloud.x)/.21 +
                       (floor_cloud.y*floor_cloud.y)/.045));
    sky += vec3(.028,.015,.007) * haze;
    float vig = 1.0 - 0.25 * smoothstep(0.28, 1.32, length(uv));
    frag = vec4((color + sky) * vig, 1.0);
}
"""

TEXT_VS = """#version 330 core
in vec2 in_screen;
in vec2 in_uv;
out vec2 v_uv;
void main() {
    v_uv = in_uv;
    gl_Position = vec4(in_screen, 0.0, 1.0);
}
"""

TEXT_FS = """#version 330 core
uniform sampler2D u_text;
uniform float u_time;
uniform float u_opacity;
in vec2 v_uv;
out vec4 frag;
void main() {
    vec2 px = 1.0 / vec2(textureSize(u_text, 0));
    vec4 ink = texture(u_text, v_uv);
    float a = ink.a;
    float halo = 0.0;
    for (int dx = -1; dx <= 1; ++dx) {
        for (int dy = -1; dy <= 1; ++dy) {
            halo = max(halo, texture(u_text, v_uv + vec2(dx,dy)*px*2.0).a);
        }
    }
    float shimmer = 0.97 + 0.03 * sin(u_time * .9 + v_uv.x * 7.0);
    vec3 pastel = mix(vec3(.98, .92, .99), vec3(1.0,.76,.91), v_uv.x);
    float alpha = clamp(a + 0.16 * halo * (1.0 - a), 0.0, 1.0);
    frag = vec4(mix(pastel, pastel * ink.rgb, a) * shimmer, alpha * u_opacity);
}
"""


SCHOOL_CAPTION_FS = """#version 330 core
uniform sampler2D u_text;
uniform float u_opacity;
uniform vec2 u_flow;
in vec2 v_uv;
out vec4 frag;
void main() {
    // The envelope keeps each end calm as the crest travels right to left.
    float envelope = sin(3.14159265 * v_uv.x);
    float wave = u_flow.x * envelope *
                 sin(6.2831853 * (v_uv.x + 1.15 * u_flow.y));
    float y = (v_uv.y - .5) * 1.65 + .5 + wave;
    if (y < 0.0 || y > 1.0) discard;
    frag = texture(u_text, vec2(v_uv.x, y));
    frag.a *= u_opacity;
}
"""


PHOTO_FS = """#version 330 core
uniform sampler2D u_photo;
uniform vec2 u_border;
uniform float u_opacity;
uniform bool u_shade;
uniform bool u_sprite;
uniform float u_sprite_radius;
in vec2 v_uv;
out vec4 frag;
void main() {
    if (u_shade) {
        frag = vec4(.025, .011, .021, u_opacity);
        return;
    }
    if (u_sprite) {
        vec4 sprite = texture(u_photo, v_uv);
        float coverage = 1.0;
        if (u_sprite_radius > 0.0) {
            vec2 size = vec2(textureSize(u_photo, 0));
            vec2 corner = max(abs(v_uv - .5) * size - size * .5 + u_sprite_radius, 0.0);
            coverage = 1.0 - smoothstep(u_sprite_radius - 1.0, u_sprite_radius, length(corner));
        }
        frag = vec4(sprite.rgb, sprite.a * u_opacity * coverage);
        return;
    }
    vec2 inset = (v_uv - u_border) / (1.0 - 2.0 * u_border);
    vec4 photo = texture(u_photo, clamp(inset, 0.0, 1.0));
    vec2 edge = min(v_uv, 1.0 - v_uv);
    float inside = min(edge.x / u_border.x, edge.y / u_border.y);
    float image_weight = smoothstep(.65, 1.25, inside);
    vec3 color = mix(vec3(.97, .85, .88), photo.rgb, photo.a * image_weight);
    frag = vec4(color, u_opacity);
}
"""


def _art_assets():
    if getattr(sys, "frozen", False) and sys.platform == "darwin":
        return Path(sys.executable).resolve().parents[1] / "Resources"
    return Path(__file__).resolve().parent


def _make_greeting_surfaces(pg, settings):
    title = _songti_font(pg, 54).render(settings["main_title"], True, (255, 255, 255)).convert_alpha()
    message = _make_control_surface(pg, settings["greeting"], "Merry Christmas!", size=42)
    emoji = pg.image.load(str(_art_assets() / "assets" / "christmas-tree.png")).convert_alpha()
    icon = pg.transform.smoothscale(emoji, (43, 43))
    return title, message, icon


@lru_cache(maxsize=1)
def _control_font_paths(pg):
    system_art = Path("/System/Library/AssetsV2")
    calligraphic_paths = sorted(system_art.glob("com_apple_MobileAsset_Font*/*/AssetData/Xingkai.ttc"))
    calligraphic_paths += sorted(system_art.glob("com_apple_MobileAsset_Font*/*/AssetData/Kaiti.ttc"))
    return (
        pg.font.match_font("Xingkai SC,STXingkai,Kaiti SC,KaiTi"),
        *calligraphic_paths,
        pg.font.match_font("PingFang SC,Heiti SC,Microsoft YaHei,Noto Sans CJK SC"),
        "/System/Library/Fonts/STHeiti Light.ttc",
        "/System/Library/Fonts/Supplemental/Songti.ttc",
    )


def _songti_font(pg, size):
    system_font = Path("/System/Library/Fonts/Supplemental/Songti.ttc")
    path = (str(system_font) if system_font.is_file()
            else pg.font.match_font("SimSun,Noto Serif CJK SC,Georgia,Times New Roman"))
    return pg.font.Font(path, size)


@lru_cache(maxsize=1)
def _handwriting_paths(pg):
    assets = Path("/System/Library/AssetsV2")
    locations = (assets, assets / "PreinstalledAssetsV2/InstallWithOs")
    return tuple(
        path
        for name in ("Hanzipen.ttc", "Hannotate.ttc")
        for location in locations
        for path in sorted(location.glob(f"com_apple_MobileAsset_Font*/*/AssetData/{name}"))
    ) + (pg.font.match_font("HanziPen SC,Hannotate SC"),)


def _handwriting_font(pg, size, text):
    for path in (*_handwriting_paths(pg), *_control_font_paths(pg)):
        if path and Path(path).is_file():
            try:
                font = pg.font.Font(str(path), size)
                if all(glyph is not None for glyph in font.metrics(text)):
                    return font
            except (OSError, pg.error):
                continue
    return None


def _make_control_surface(pg, label, fallback, size=32):
    font = _handwriting_font(pg, size, label)
    if font is None:
        label = fallback
        font = _handwriting_font(pg, size, label) or pg.font.Font(None, size)
    return font.render(label, True, (255, 255, 255)).convert_alpha()


def _make_school_caption(pg, text):
    ink = _make_control_surface(pg, text, "A Christmas tree for you...", 55)
    shadow = ink.copy()
    shadow.fill((0, 0, 0), special_flags=pg.BLEND_RGB_MULT)
    shadow.set_alpha(round(.70 * 255))
    ink.fill((255, 162, 210), special_flags=pg.BLEND_RGB_MULT)
    caption = pg.Surface((ink.get_width() + 8, ink.get_height() + 8), pg.SRCALPHA)
    caption.blit(shadow, (7, 8))
    caption.blit(ink, (4, 4))
    return caption


def _make_control_badge(pg, label, fallback, *, compact=False):
    text = _make_control_surface(pg, label, fallback, size=30)

    # Match the greeting shader's pink-white ramp while preserving glyph alpha.
    ramp = pg.Surface((text.get_width(), 1))
    for x in range(text.get_width()):
        t = x / max(1, text.get_width() - 1)
        ramp.set_at((x, 0), (round(250 + 5 * t), round(235 - 41 * t), round(252 - 20 * t)))
    text.blit(pg.transform.scale(ramp, text.get_size()), (0, 0), special_flags=pg.BLEND_RGB_MULT)
    ink_bounds = text.get_bounding_rect(min_alpha=16)
    minimum_width = 0 if compact else 200
    width, height = max(minimum_width, ink_bounds.width + 32), text.get_height() + 16
    badge = pg.Surface((width, height), pg.SRCALPHA)
    pg.draw.rect(badge, (23, 13, 26, 228), badge.get_rect(), border_radius=height // 2)
    pg.draw.rect(badge, (205, 157, 186, 194), badge.get_rect(), 2, border_radius=height // 2)
    # Different faces have different side bearings. Align the visible ink.
    badge.blit(text, text.get_rect(midleft=(16 - ink_bounds.left, height // 2)))
    return badge


def _media_panel(pg, size, fill=(21, 12, 30, 235)):
    panel = pg.Surface(size, pg.SRCALPHA)
    pg.draw.rect(panel, fill, panel.get_rect(), border_radius=18)
    pg.draw.rect(panel, (219, 162, 186, 210), panel.get_rect(), 1, border_radius=18)
    for x in (15, size[0] - 16):
        for y in (15, size[1] - 16):
            pg.draw.polygon(panel, (251, 219, 163, 220),
                            [(x - 3, y), (x, y - 4), (x + 3, y), (x, y + 4)])
    return panel


def _center_label(panel, text, y):
    panel.blit(text, (round((panel.get_width() - text.get_width()) / 2), y))


def _make_capture_option(pg, title, fallback, chosen):
    surface = pg.Surface((386, 46), pg.SRCALPHA)
    fill = (65, 32, 51, 255) if chosen else (36, 22, 47, 255)
    pg.draw.rect(surface, fill, surface.get_rect(), border_radius=10)
    pg.draw.rect(surface, (179, 128, 154), surface.get_rect(), 1, border_radius=10)
    text = _make_control_surface(pg, title, fallback, 26)
    surface.blit(text, (16, (46 - text.get_height()) // 2))
    pg.draw.rect(surface, (242, 188, 204) if chosen else (100, 71, 104),
                 (326, 11, 43, 24), border_radius=12)
    pg.draw.circle(surface, (78, 33, 65) if chosen else (239, 212, 230),
                   (357 if chosen else 338, 23), 8)
    return surface


class WindowMedia:
    camera_size = (384, 288)
    frame_interval = 1.0 / 48.0

    def __init__(self, library, project):
        self.native = ctypes.CDLL(str(library))
        self.directory = project / "Camera"
        self.path = None
        self.started = self.next_frame = 0.0
        self.camera_revision = -1
        self.camera_bytes = ctypes.create_string_buffer(math.prod(self.camera_size) * 4)
        signatures = {
            "camera_set": (None, (ctypes.c_int32,)),
            "camera_status": (ctypes.c_int32, ()),
            "camera_read": (ctypes.c_int32, (ctypes.c_void_p, ctypes.c_int32)),
            "record_start": (ctypes.c_int32, (ctypes.c_char_p, ctypes.c_int32, ctypes.c_int32)),
            "record_status": (ctypes.c_int32, ()),
            "record_frame": (None, (ctypes.c_void_p, ctypes.c_int32, ctypes.c_int32, ctypes.c_double)),
            "record_stop": (None, (ctypes.c_int32,)),
        }
        for name, (result, args) in signatures.items():
            function = getattr(self.native, "christmas_" + name)
            function.restype, function.argtypes = result, args
            setattr(self, "_" + name, function)
        self.butterfly_png = getattr(self.native, "christmas_butterfly_png", None)
        if self.butterfly_png is not None:
            self.butterfly_png.argtypes = (ctypes.c_char_p,)
            self.butterfly_png.restype = ctypes.c_int32
        self._camera_set_background = getattr(self.native, "christmas_camera_set_background", None)
        if self._camera_set_background is not None:
            self._camera_set_background.argtypes = (ctypes.c_int32,)
            self._camera_set_background.restype = None
        self._record_audio_status = getattr(self.native, "christmas_record_audio_status", None)
        if self._record_audio_status is not None:
            self._record_audio_status.argtypes = ()
            self._record_audio_status.restype = ctypes.c_int32
        video_signatures = {
            "video_open": (ctypes.c_void_p, (ctypes.c_char_p, ctypes.POINTER(ctypes.c_int32))),
            "video_play": (None, (ctypes.c_void_p,)),
            "video_audible": (None, (ctypes.c_void_p, ctypes.c_int32)),
            "video_finished": (ctypes.c_int32, (ctypes.c_void_p,)),
            "video_read": (ctypes.c_int32, (ctypes.c_void_p, ctypes.c_void_p)),
            "video_close": (None, (ctypes.c_void_p,)),
        }
        self.supports_video = all(hasattr(self.native, "christmas_" + name)
                                  for name in video_signatures)
        if self.supports_video:
            for name, (result, args) in video_signatures.items():
                function = getattr(self.native, "christmas_" + name)
                function.restype, function.argtypes = result, args
                setattr(self, name, function)
        self.photo_png = getattr(self.native, "christmas_photo_png", None)
        if self.photo_png is not None:
            self.photo_png.restype = ctypes.c_int32
            self.photo_png.argtypes = (ctypes.c_char_p, ctypes.c_char_p)

    def camera_status(self):
        return self._camera_status()

    def record_status(self):
        return self._record_status()

    def record_audio_status(self):
        return self._record_audio_status() if self._record_audio_status is not None else 0

    @property
    def supports_camera_background(self):
        return self._camera_set_background is not None

    def set_camera_background(self, enabled):
        self._camera_set_background(int(enabled))

    def set_camera(self, enabled):
        self.camera_revision = -1
        self._camera_set(enabled)

    def update_camera_texture(self, texture):
        revision = self._camera_read(self.camera_bytes, self.camera_revision)
        if revision != self.camera_revision:
            self.camera_revision = revision
            # Core Image delivers top-first rows. The OpenGL texture starts at the bottom.
            width, height = self.camera_size
            rows = np.frombuffer(self.camera_bytes, dtype=np.uint8).reshape(height, width * 4)
            texture.write(rows[::-1].tobytes())
        return self.camera_revision != -1

    def start_recording(self, size):
        try:
            self.directory.mkdir(parents=True, exist_ok=True)
            self.path = self.directory / datetime.now().strftime("ChristmasTree_%Y%m%d_%H%M%S_%f.mp4")
        except OSError as exc:
            print("无法创建录制目录：", exc)
            return False
        width, height = fit_recording_size(size)
        self.started = self.next_frame = time.monotonic()
        return self._record_start(str(self.path).encode("utf-8"), width, height) == 1

    def record_window(self, framebuffer, size):
        now = time.monotonic()
        if self.record_status() != 1 or now < self.next_frame:
            return
        self.next_frame = max(self.next_frame + self.frame_interval, now)
        pixels = framebuffer.read(viewport=(0, 0, *size), components=4, alignment=1)
        self._record_frame(pixels, *size, now - self.started)

    def stop_recording(self, wait=False):
        self._record_stop(wait)


class GiftVideo:
    def __init__(self, media, path, ctx, gl):
        self.media = media
        info = (ctypes.c_int32 * 3)()
        self.handle = media.video_open(str(path).encode("utf-8"), info)
        if not self.handle:
            raise ValueError("无法解码视频")
        self.width, self.height, self.has_audio = info
        self.started = False
        self.next_frame = 0.0
        self.texture = None
        try:
            self.pixels = ctypes.create_string_buffer(self.width * self.height * 4)
            self.texture = ctx.texture((self.width, self.height), 4)
            self.texture.filter = (gl.LINEAR, gl.LINEAR)
            self.texture.repeat_x = self.texture.repeat_y = False
            self._upload_frame()
        except BaseException:
            self.close()
            if self.texture is not None:
                self.texture.release()
            raise

    def _upload_frame(self):
        if self.media.video_read(self.handle, self.pixels):
            rows = np.frombuffer(self.pixels, dtype=np.uint8).reshape(self.height, self.width * 4)
            self.texture.write(rows[::-1].tobytes())

    def start(self):
        self.media.video_audible(self.handle, self.has_audio)
        self.media.video_play(self.handle)
        self.started = True

    @property
    def finished(self):
        return self.started and bool(self.media.video_finished(self.handle))

    def update(self, now):
        if now >= self.next_frame:
            self.next_frame = now + 1 / 24
            self._upload_frame()

    def close(self):
        if self.handle:
            self.media.video_close(self.handle)
            self.handle = None


def _project_directory():
    if getattr(sys, "frozen", False) and sys.platform == "darwin":
        return Path(sys.executable).resolve().parents[3]
    return Path(__file__).resolve().parents[1]


def _photo_surface(pg, path, media=None):
    if media is not None and media.photo_png is not None:
        with tempfile.TemporaryDirectory() as directory:
            converted = Path(directory) / "photo.png"
            if media.photo_png(os.fsencode(path), os.fsencode(converted)):
                return pg.image.load(str(converted)).convert_alpha()
    try:
        surface = pg.image.load(str(path))
    except pg.error:
        if sys.platform != "darwin":
            raise
        # macOS can decode formats from iPhone Photos that SDL_image cannot open.
        with tempfile.TemporaryDirectory() as directory:
            converted = Path(directory) / "photo.png"
            subprocess.run(
                ["/usr/bin/sips", "-s", "format", "png", "-Z", "1440", str(path),
                 "--out", str(converted)],
                check=True, capture_output=True, timeout=25,
            )
            surface = pg.image.load(str(converted))
    width, height = surface.get_size()
    scale = min(1.0, 1440 / max(width, height))
    if scale < 1.0:
        surface = pg.transform.smoothscale(surface, (max(1, round(width * scale)),
                                                     max(1, round(height * scale))))
    return surface.convert_alpha()


def _image_files(directory, include_video=False):
    if not directory.is_dir():
        return []
    suffixes = PHOTO_SUFFIXES | VIDEO_SUFFIXES if include_video else PHOTO_SUFFIXES
    return sorted((file for file in directory.iterdir()
                   if file.is_file() and file.suffix.lower() in suffixes),
                  key=lambda file: file.name.casefold())


def _music_file(directory, name):
    if directory.is_dir():
        for file in sorted(directory.iterdir()):
            if file.is_file() and file.stem.casefold() == name and file.suffix.lower() in MUSIC_SUFFIXES:
                return file
    return None


def _tree_music(gift_root, assets):
    return _music_file(gift_root, "tree-bgm") or _music_file(assets / "assets", "tree-bgm")


class SceneMusic:
    """Loop the background track and change its volume without pausing it."""

    def __init__(self, pygame):
        self.pg = pygame
        self.current = None
        self.gain = 0.0
        self.failed = set()

    def update(self, dt, requested, duck=False):
        if not self.pg.mixer.get_init():
            return
        music = self.pg.mixer.music
        if self.current != requested:
            self.gain = max(0.0, self.gain - dt / .48)
            if self.current is not None:
                music.set_volume(.55 * self.gain)
            if self.gain > 0:
                return
            if self.current is not None:
                music.stop()
                self.current = None
            if requested is not None and requested not in self.failed:
                try:
                    music.load(str(requested))
                    music.set_volume(0.0)
                    music.play(loops=-1)
                    self.current = requested
                except (self.pg.error, OSError) as exc:
                    self.failed.add(requested)
                    print("无法播放音乐：", requested.name, exc)
        elif self.current is not None:
            target = 0.0 if duck else 1.0
            change = target - self.gain
            self.gain += math.copysign(min(abs(change), dt / (.45 if duck else .65)), change)
            music.set_volume(.55 * self.gain)


def _make_click_sound(pg):
    mixer = pg.mixer.get_init()
    if not mixer or mixer[1] != -16:
        return None
    rate, _, channels = mixer
    t = np.arange(round(rate * .10)) / rate
    envelope = np.minimum(t / .004, 1.0) * np.exp(-t * 54)
    wave = (np.sin(math.tau * 820 * t) + .40 * np.sin(math.tau * 1240 * t)) * envelope
    pcm = np.repeat(np.rint(wave * 2800).astype(np.int16), channels)
    return pg.mixer.Sound(buffer=pcm.tobytes())


def _gift_contents(project):
    gift_root = _gift_directory(project)
    gifts = []
    if gift_root.is_dir():
        for folder in sorted(gift_root.iterdir(), key=lambda path: path.name.casefold()):
            if not folder.is_dir() or folder.name.startswith("."):
                continue
            cover = next((file for file in _image_files(folder)
                          if file.stem.casefold() == "cover"), None)
            legend_path = folder / "legend.txt"
            legend = (legend_path.read_text(encoding="utf-8-sig", errors="replace").strip()
                      if legend_path.is_file() else "")
            gifts.append((cover, _image_files(folder / "photos", include_video=True),
                          folder / "message.txt", legend))
    previous_photos = _image_files(project / "photos", include_video=True)
    if previous_photos:
        cover = next((path for path in previous_photos if path.suffix.lower() in PHOTO_SUFFIXES), None)
        gifts.append((cover, previous_photos, None, ""))
    return gifts


def _read_gift_note(path):
    if path is None:
        return ""
    try:
        return path.read_text(encoding="utf-8-sig", errors="replace").strip()
    except FileNotFoundError:
        return ""
    except OSError as exc:
        print("无法读取礼物留言：", exc)
        return ""


def _wrap_note_paragraph(font, paragraph, width):
    line = ""
    # Keep closing punctuation with the preceding word or character.
    closing = "、。，！？；：…）》」』】％"
    pattern = rf" +|(?:[!-~]+|.)[{closing}]*"
    for token in re.findall(pattern, paragraph.expandtabs(4)):
        if line and font.size(line + token)[0] > width:
            if line.strip():
                yield line.rstrip()
            line = ""
            if token.isspace():
                continue
        if font.size(token)[0] > width:
            for character in token:
                if line and font.size(line + character)[0] > width:
                    yield line
                    line = ""
                line += character
        else:
            line += token
    if line.strip():
        yield line.rstrip()


class GiftNote:
    def __init__(self, pg, note, width, height):
        self.pg = pg
        self.width = width
        self.scroll = 0
        self.padding = 4
        preferred_size = min(26, max(17, round(width / 18)))
        paragraphs = note.splitlines()
        for size in range(preferred_size, max(16, preferred_size - 4) - 1, -1):
            lines = []
            y = self.padding
            for paragraph in paragraphs:
                if not paragraph.strip():
                    y += round(size * .57)
                    continue
                font = (_handwriting_font(pg, size, paragraph)
                        or pg.font.Font(None, size))
                for line in _wrap_note_paragraph(font, paragraph, max(1, width - 2 * self.padding)):
                    lines.append((font, line, y))
                    y += max(font.get_height(), round(size * 1.29))
                y += round(size * .28)
            content_height = y + self.padding
            if content_height <= height:
                break
        self.lines = lines
        self.height = min(height, content_height)
        self.max_scroll = content_height - self.height
        self.ink_width = max((font.size(line)[0] for font, line, _ in lines), default=0)
        self.ink_width += 2 * self.padding

    def render(self):
        surface = self.pg.Surface((self.width, self.height), self.pg.SRCALPHA)
        for font, line, y in self.lines:
            y -= self.scroll
            if -font.get_height() < y < self.height:
                ink = font.render(line, True, (255, 255, 255))
                surface.blit(ink, (self.padding, y))
        return surface


def _make_ornament_surface(pg, index, opened=False):
    palettes = [
        ((205, 97, 135), (139, 48, 90), (253, 157, 180), (255, 219, 154)),
        ((209, 153, 87), (137, 76, 49), (250, 206, 141), (255, 230, 217)),
        ((109, 171, 157), (55, 105, 112), (170, 220, 200), (255, 214, 153)),
        ((151, 124, 193), (89, 64, 143), (202, 172, 235), (255, 227, 185)),
    ]
    face, side, highlight, ribbon = palettes[index % len(palettes)]
    surface = pg.Surface((144, 144), pg.SRCALPHA)
    draw = pg.draw
    if not opened:
        draw.line(surface, (*ribbon, 225), (64, 6), (64, 51), 3)
        draw.circle(surface, (*highlight, 245), (64, 11), 5, 2)
    ornament = index % 10
    if ornament == 1:
        # Iced gingerbread with softly toasted edges.
        edge, cookie, icing = (124, 58, 32), (207, 123, 65), (255, 239, 215)
        arms = [(31, 70), (49, 65), (54, 57), (75, 57), (89, 66), (100, 67),
                (104, 77), (99, 87), (85, 88), (79, 83), (83, 99), (94, 118),
                (90, 128), (80, 130), (70, 119), (62, 107), (54, 118), (45, 130),
                (34, 126), (33, 117), (44, 95), (45, 84), (32, 88), (22, 83), (22, 76)]
        draw.polygon(surface, cookie, arms)
        draw.lines(surface, edge, True, arms, 4)
        draw.circle(surface, edge, (63, 46), 25)
        draw.circle(surface, cookie, (63, 45), 22)
        draw.arc(surface, icing, (49, 41, 27, 19), 3.55, 5.81, 3)
        for spot in ((56, 43), (70, 43), (63, 76), (65, 89)):
            draw.circle(surface, icing, spot, 3)
        draw.lines(surface, icing, False, [(30, 75), (38, 73), (43, 78), (47, 74)], 3)
        draw.lines(surface, icing, False, [(37, 116), (45, 121), (50, 118)], 3)
        return surface
    if ornament == 2:
        # A cranberry velvet stocking with a fur cuff and stitched heel.
        sock = [(46, 37), (96, 38), (94, 74), (88, 94), (83, 117), (68, 129),
                (37, 129), (22, 123), (19, 111), (24, 102), (40, 96), (52, 96), (47, 71)]
        draw.polygon(surface, (176, 55, 90), sock)
        draw.lines(surface, (106, 33, 68), True, sock, 4)
        draw.polygon(surface, (218, 111, 132), [(42, 99), (43, 115), (36, 126),
                                               (25, 121), (22, 111), (30, 103)])
        draw.polygon(surface, (211, 100, 129), [(82, 96), (88, 89), (84, 114),
                                               (72, 125), (69, 113)])
        draw.rect(surface, (255, 234, 209), (41, 30, 61, 25), border_radius=7)
        draw.line(surface, (231, 181, 177), (47, 50), (94, 50), 2)
        for cx, cy in ((62, 70), (72, 61), (76, 80)):
            draw.circle(surface, (255, 211, 160), (cx, cy), 3)
        return surface
    if ornament == 3:
        # A glass bauble shaded from frosted lilac to mulberry.
        draw.rect(surface, ribbon, (53, 28, 23, 16), border_radius=4)
        draw.circle(surface, (72, 45, 110), (66, 82), 45)
        for radius in range(43, 5, -1):
            weight = (43 - radius) / 38
            tint = tuple(round(a + (b - a) * weight) for a, b in
                         zip((110, 81, 167), (227, 185, 225)))
            draw.circle(surface, tint, (65 - round(13 * weight), 80 - round(15 * weight)), radius)
        draw.arc(surface, (254, 233, 226), (29, 50, 70, 69), 1.68, 2.66, 3)
        draw.arc(surface, ribbon, (24, 55, 83, 48), 3.19, 6.06, 2)
        draw.circle(surface, (255, 239, 232), (40, 65), 4)
        return surface
    if ornament == 4:
        points = []
        for tip in range(10):
            angle = tip * math.pi / 5 - math.pi / 2
            radius = 50 if tip % 2 == 0 else 23
            points.append((64 + radius * math.cos(angle), 80 + radius * math.sin(angle)))
        draw.polygon(surface, (250, 207, 116), points)
        draw.lines(surface, (165, 105, 48), True, points, 4)
        draw.line(surface, (255, 244, 199), (64, 40), (64, 79), 4)
        draw.line(surface, (255, 244, 199), (64, 79), (29, 68), 4)
        return surface
    if ornament == 5:
        bell = [(26, 102), (34, 89), (39, 57), (48, 41), (64, 34),
                (80, 41), (89, 57), (94, 89), (102, 102)]
        draw.circle(surface, (239, 172, 63), (64, 111), 13)
        draw.polygon(surface, (246, 180, 72), bell)
        draw.lines(surface, (143, 87, 34), True, bell, 4)
        draw.arc(surface, (255, 226, 147), (46, 46, 37, 48), 1.20, 3.14, 4)
        draw.rect(surface, (255, 224, 153), (25, 99, 78, 12), border_radius=5)
        return surface
    if ornament == 6:
        hook = [(68 + round(23 * math.cos(angle)), 60 - round(23 * math.sin(angle)))
                for angle in (i * math.pi / 15 for i in range(16))]
        cane = [(91, 119), *hook]
        draw.lines(surface, (132, 56, 72), False, cane, 24)
        draw.lines(surface, (255, 231, 217), False, cane, 18)
        draw.circle(surface, (255, 231, 217), (45, 60), 9)
        draw.circle(surface, (255, 231, 217), (91, 119), 9)
        for start, end in (((49, 43), (57, 51)), ((66, 30), (69, 43)),
                           ((87, 42), (80, 48)), ((83, 69), (99, 77)),
                           ((83, 91), (99, 99)), ((83, 112), (99, 120))):
            draw.line(surface, (215, 77, 113), start, end, 6)
        return surface
    if ornament == 7:
        for branch in range(6):
            angle = -math.pi / 2 + branch * math.tau / 6
            direction = (math.cos(angle), math.sin(angle))
            for length, weight in ((44, 8), (43, 4)):
                color = (96, 160, 215) if weight == 8 else (213, 249, 255)
                tip = (64 + length * direction[0], 78 + length * direction[1])
                draw.line(surface, color, (64, 78), tip, weight)
            fork = (64 + 29 * direction[0], 78 + 29 * direction[1])
            for turn in (-.77, .77):
                tip = (fork[0] + 15 * math.cos(angle + turn), fork[1] + 15 * math.sin(angle + turn))
                draw.line(surface, (171, 228, 253), fork, tip, 5)
        draw.circle(surface, (235, 252, 255), (64, 78), 7)
        return surface
    if ornament == 8:
        shape = [(64 + 2.65 * 16 * math.sin(angle) ** 3,
                  77 - 2.65 * (13 * math.cos(angle) - 5 * math.cos(2 * angle)
                               - 2 * math.cos(3 * angle) - math.cos(4 * angle)))
                 for angle in (i * math.tau / 64 for i in range(64))]
        draw.polygon(surface, (225, 131, 172), shape)
        draw.lines(surface, (134, 62, 104), True, shape, 4)
        draw.arc(surface, (255, 213, 231), (27, 47, 32, 37), 1.65, 3.30, 4)
        return surface
    if ornament == 9:
        draw.circle(surface, (116, 116, 178), (65, 80), 45)
        draw.circle(surface, (200, 204, 244), (64, 78), 39)
        draw.circle(surface, (0, 0, 0, 0), (83, 62), 32)
        draw.circle(surface, (255, 226, 163), (94, 55), 5)
        draw.circle(surface, (255, 239, 201), (110, 72), 3)
        return surface
    draw.polygon(surface, (*side, 255), [(97, 71), (120, 60), (120, 108), (97, 123)])
    draw.polygon(surface, (*face, 255), [(26, 68), (97, 71), (97, 123), (26, 116)])
    draw.polygon(surface, (*ribbon, 255), [(54, 69), (66, 70), (66, 120), (54, 119)])
    draw.line(surface, (*highlight, 180), (27, 115), (95, 122), 2)
    draw.line(surface, (*ribbon, 188), (107, 68), (107, 116), 5)
    if opened:
        draw.polygon(surface, (*side, 255), [(26, 68), (50, 55), (119, 60), (97, 71)])
        draw.polygon(surface, (*highlight, 220), [(68, 40), (94, 22), (138, 15), (119, 33)])
        draw.polygon(surface, (*face, 255), [(68, 40), (119, 33), (122, 42), (72, 49)])
        return surface
    draw.polygon(surface, (*highlight, 255), [(20, 58), (49, 46), (124, 53), (99, 64)])
    draw.polygon(surface, (*face, 255), [(20, 58), (99, 64), (99, 75), (20, 69)])
    draw.polygon(surface, (*side, 255), [(99, 64), (124, 53), (124, 64), (99, 75)])
    draw.polygon(surface, (*ribbon, 255), [(51, 60), (76, 49), (88, 50), (65, 61), (65, 73), (51, 72)])
    draw.lines(surface, (*ribbon, 255), True, [(64, 53), (45, 48), (36, 35), (42, 31), (57, 38)], 4)
    draw.lines(surface, (*ribbon, 255), True, [(63, 53), (75, 33), (91, 28), (95, 34), (84, 45)], 4)
    draw.circle(surface, (*ribbon, 255), (64, 52), 5)
    return surface


def _make_cover_placeholder(pg):
    surface = pg.Surface((144, 119))
    surface.fill((57, 38, 58))
    draw = pg.draw
    draw.rect(surface, (104, 73, 95), (14, 14, 116, 91), 2, border_radius=8)
    draw.circle(surface, (210, 165, 185), (96, 43), 9)
    draw.lines(surface, (189, 142, 166), False, [(28, 89), (52, 60), (72, 82),
                                                (84, 69), (118, 89)], 3)
    return surface


def _targets(ctx, gl, w, h, bloom_on=True):
    """Set up HDR scene and two reduced-resolution bloom buffers."""
    results = {}
    try:
        scene = ctx.texture((w, h), 4, dtype="f2")
        scene.filter = (gl.LINEAR, gl.LINEAR)
        scene.repeat_x = scene.repeat_y = False
        scene_fbo = ctx.framebuffer(color_attachments=[scene])
    except Exception:
        # Half-float render targets are standard on macOS GL 3.3+, but there
        # is a simple compatible 8-bit fallback for older implementations.
        scene = ctx.texture((w, h), 4, dtype="f1")
        scene.filter = (gl.LINEAR, gl.LINEAR)
        scene.repeat_x = scene.repeat_y = False
        scene_fbo = ctx.framebuffer(color_attachments=[scene])
        bloom_on = False
    results.update(scene=scene, scene_fbo=scene_fbo, bloom_on=bloom_on)
    if bloom_on:
        try:
            bw, bh = max(1, w // 4), max(1, h // 4)
            a = ctx.texture((bw, bh), 4, dtype="f2")
            b = ctx.texture((bw, bh), 4, dtype="f2")
            for tex in (a, b):
                tex.filter = (gl.LINEAR, gl.LINEAR)
                tex.repeat_x = tex.repeat_y = False
            af = ctx.framebuffer(color_attachments=[a])
            bf = ctx.framebuffer(color_attachments=[b])
            results.update(a=a, b=b, af=af, bf=bf, bw=bw, bh=bh)
        except Exception:
            results["bloom_on"] = False
    return results


def _release_targets(targets):
    for key in ("scene_fbo", "af", "bf", "scene", "a", "b"):
        resource = targets.get(key)
        if resource is not None:
            resource.release()


def bind_target(ctx, framebuffer, size):
    """Bind each pass first, then restore its own pixel viewport.

    Bloom buffers are 1/4 the width/height of the main scene. Setting
    ctx.viewport *before* framebuffer.use() changes the previously bound
    framebuffer's cached viewport. That caused the main tree to render in
    the lower-left quarter of the screen on the next frame.
    """
    w, h = size
    if w <= 0 or h <= 0:
        raise ValueError("Render target dimensions must be positive")
    framebuffer.use()
    ctx.viewport = (0, 0, int(w), int(h))


def drawable_dimensions(window_size, scale):
    return tuple(max(1, round(size * ratio)) for size, ratio in zip(window_size, scale))


def fit_recording_size(size):
    w, h = size
    scale = min(1.0, 2560 / w, 1600 / h)
    return tuple(max(2, int(side * scale) // 2 * 2) for side in size)


def recording_render_size(window_size, drawable_scale):
    scale = tuple(max(2.0, ratio) for ratio in drawable_scale)
    return fit_recording_size(drawable_dimensions(window_size, scale))


def screen_drawable_scale(ctx, window_size):
    """Detect logical-window vs physical-drawable DPI scaling on launch.

    On macOS Retina the default OpenGL framebuffer is often 2x the SDL
    window size. Querying its initial size gives us the physical viewport.
    """
    w, h = window_size
    fw, fh = ctx.screen.size
    rx, ry = fw / max(w, 1), fh / max(h, 1)
    if not (0.9 <= rx <= 4.1 and 0.9 <= ry <= 4.1):
        return (1.0, 1.0)
    return (rx, ry)


def run(quality="medium", width=WINDOW_W, height=WINDOW_H, bloom=True, intro=True):
    try:
        import pygame as pg
        import moderngl as gl
    except ImportError as exc:
        raise SystemExit(
            "缺少图形依赖：请运行 python3 -m pip install numpy pygame moderngl\n"
            f"具体错误：{exc}"
        ) from exc

    recording_project = _project_directory()
    assets = _art_assets()
    project = assets if _gift_directory(assets).is_dir() else recording_project
    settings = _scene_settings(project)
    pg.init()
    ctx = None
    media = None
    gallery_videos = {}
    try:
        pg.display.gl_set_attribute(pg.GL_CONTEXT_MAJOR_VERSION, 3)
        pg.display.gl_set_attribute(pg.GL_CONTEXT_MINOR_VERSION, 3)
        pg.display.gl_set_attribute(pg.GL_CONTEXT_PROFILE_MASK, pg.GL_CONTEXT_PROFILE_CORE)
        pg.display.gl_set_attribute(pg.GL_DEPTH_SIZE, 24)
        # Apple requires a forward-compatible context for OpenGL core profile.
        if hasattr(pg, "GL_CONTEXT_FLAGS"):
            pg.display.gl_set_attribute(
                pg.GL_CONTEXT_FLAGS,
                getattr(pg, "GL_CONTEXT_FORWARD_COMPATIBLE_FLAG", 1)
            )
        flags = pg.OPENGL | pg.DOUBLEBUF | pg.RESIZABLE
        pg.display.set_mode((width, height), flags)
        pg.display.set_caption(f"Pink & Gold Galaxy | {settings['main_title']}")
        ctx = gl.create_context(require=330)
        ctx.enable(gl.PROGRAM_POINT_SIZE | gl.BLEND)
        ctx.disable(gl.DEPTH_TEST)
        ctx.blend_func = (gl.ONE, gl.ONE)
        try:
            pg.display.gl_set_swap_interval(1)
        except (AttributeError, pg.error):
            pass

        scene_data = build_scene(quality)
        whale_mask = scene_data[:, 8] == 19
        whale = scene_data[whale_mask][0].tolist()
        point_data = scene_data[~whale_mask]
        print(f"粉金星河圣诞树 SOFT HORIZON · {len(point_data):,} 个粒子 · 画质 {quality}")
        particle_program = ctx.program(vertex_shader=PARTICLE_VS, fragment_shader=PARTICLE_FS)
        particle_vbo = ctx.buffer(point_data.tobytes())
        del scene_data, point_data, whale_mask
        particles = ctx.vertex_array(particle_program, [(
            particle_vbo, "3f 3f 1f 1f 1f 1f",
            "in_pos", "in_color", "in_size", "in_phase", "in_kind", "in_speed",
        )])

        # Soft continuous translucent silk is a subtle underlay; the sparkling
        # points remain the foreground. Same MVP/orbit as the glitter.
        ribbon_data, ribbon_indices = build_silk_ribbon()
        ribbon_program = ctx.program(vertex_shader=RIBBON_VS, fragment_shader=RIBBON_FS)
        ribbon_vao = ctx.vertex_array(ribbon_program, [(
            ctx.buffer(ribbon_data.tobytes()), "3f 3f 1f 1f",
            "in_pos", "in_color", "in_edge", "in_progress",
        )], ctx.buffer(ribbon_indices.tobytes()))

        quad_vbo = ctx.buffer(np.array([-1., -1., 1., -1., -1., 1., 1., 1.], dtype="f4").tobytes())
        whale_program = ctx.program(vertex_shader=SPRITE_VS, fragment_shader=WHALE_FS)
        whale_quad = ctx.vertex_array(whale_program, [(quad_vbo, "2f", "in_position")])
        extract_program = ctx.program(vertex_shader=QUAD_VS, fragment_shader=EXTRACT_FS)
        blur_program = ctx.program(vertex_shader=QUAD_VS, fragment_shader=BLUR_FS)
        compose_program = ctx.program(vertex_shader=QUAD_VS, fragment_shader=COMPOSITE_FS)
        extract_quad = ctx.vertex_array(extract_program, [(quad_vbo, "2f", "in_position")])
        blur_quad = ctx.vertex_array(blur_program, [(quad_vbo, "2f", "in_position")])
        compose_quad = ctx.vertex_array(compose_program, [(quad_vbo, "2f", "in_position")])
        present_program = ctx.program(vertex_shader=QUAD_VS, fragment_shader=PRESENT_FS)
        present_program["u_picture"].value = 0
        present_quad = ctx.vertex_array(present_program, [(quad_vbo, "2f", "in_position")])
        extract_program["u_scene"].value = 0
        blur_program["u_tex"].value = 0
        compose_program["u_scene"].value = 0
        compose_program["u_bloom"].value = 1
        compose_program["u_exposure"].value = DEFAULT_EXPOSURE
        extract_program["u_threshold"].value = BLOOM_THRESHOLD
        particle_program["u_density_normalizer"].value = 1.0 / QUALITY_SCALE[quality]
        particle_program["u_school_motion"].value = (
            SCHOOL_SWEEP_START, SCHOOL_SWEEP_END, SCHOOL_SWEEP_PHASE, SCHOOL_SWEEP_RATE,
        )

        def upload_surface(surface):
            texture = ctx.texture(surface.get_size(), 4, pg.image.tostring(surface, "RGBA", True))
            texture.filter = (gl.LINEAR, gl.LINEAR)
            texture.repeat_x = texture.repeat_y = False
            return texture

        title, blessing, greeting_icon = _make_greeting_surfaces(pg, settings)
        text_tex = upload_surface(title)
        blessing_tex = upload_surface(blessing)
        greeting_icon_tex = upload_surface(greeting_icon)
        school_title_tex = upload_surface(_make_school_caption(pg, settings["fish_caption"]))
        replay_tex = upload_surface(_make_control_badge(pg, "按 Y 重播", "Press Y to replay", compact=True))
        camera_tips = tuple(upload_surface(_make_control_surface(pg, text, fallback, 30))
                            for text, fallback in (
                                ("建议全屏食用噢！", "Best enjoyed in full screen!"),
                                ("可以鼠标点击拖动圣诞树，", "Click and drag to turn the tree,"),
                                ("也可以点击礼物打开礼物盒，", "or click a gift to open it."),
                                ("想按照顺序的话就点击右边的一列标签", "To go in order, click the labels on the right."),
                                ("是按照日期排序滴～", "They're sorted by date!"),
                                ("打开礼物盒前可以先猜猜标题的意思～",
                                 "Before opening it, guess what the title means!"),
                                ("单击照片可以放大看！", "Click a photo to enlarge it!"),
                            ))
        legend_label_x, legend_right_pad = 103, 28
        legend_row_height = 44
        legend_max_width, legend_max_height = 320, 34
        legend_texture_width = min(ctx.info["GL_MAX_TEXTURE_SIZE"],
                                   legend_max_width * legend_row_height // legend_max_height)
        legend_label_limit = legend_texture_width - legend_label_x - legend_right_pad
        legend_font_size = 27
        legend_number_font = (_handwriting_font(pg, legend_font_size, "0123456789")
                              or pg.font.Font(None, legend_font_size))
        legend_numbers = {}
        empty_tex = upload_surface(_make_control_surface(
            pg, "这个礼物盒还没有照片或视频", "No photos or videos in this gift"))
        play_icon = pg.Surface((48, 48), pg.SRCALPHA)
        pg.draw.circle(play_icon, (35, 18, 36, 205), (24, 24), 22)
        pg.draw.circle(play_icon, (254, 195, 225, 235), (24, 24), 22, 2)
        pg.draw.polygon(play_icon, (255, 232, 245), ((19, 13), (19, 35), (34, 24)))
        play_tex = upload_surface(play_icon)
        note_scroll_ink = pg.Surface((1, 1), pg.SRCALPHA)
        note_scroll_ink.fill((226, 175, 200))
        note_scroll_tex = upload_surface(note_scroll_ink)
        text_program = ctx.program(vertex_shader=TEXT_VS, fragment_shader=TEXT_FS)
        text_program["u_text"].value = 0
        text_vbo = ctx.buffer(reserve=16 * 4)
        text_quad = ctx.vertex_array(text_program,
                                     [(text_vbo, "2f 2f", "in_screen", "in_uv")])
        caption_program = ctx.program(vertex_shader=TEXT_VS, fragment_shader=SCHOOL_CAPTION_FS)
        caption_program["u_text"].value = 0
        caption_quad = ctx.vertex_array(caption_program, [(text_vbo, "2f 2f", "in_screen", "in_uv")])
        photo_program = ctx.program(vertex_shader=TEXT_VS, fragment_shader=PHOTO_FS)
        photo_program["u_photo"].value = 0
        photo_quad = ctx.vertex_array(photo_program, [(text_vbo, "2f 2f", "in_screen", "in_uv")])
        if sys.platform == "darwin":
            native_library = (_art_assets().parent / "Frameworks" / "ChristmasMedia.dylib"
                              if getattr(sys, "frozen", False)
                              else assets / "ChristmasMedia.dylib")
            try:
                media = WindowMedia(native_library, recording_project)
            except (OSError, AttributeError) as exc:
                print("无法加载录制和摄像头：", exc)
        butterfly = None
        if media is not None and media.butterfly_png is not None:
            try:
                with tempfile.TemporaryDirectory() as temporary:
                    emoji_path = Path(temporary) / "butterfly.png"
                    if media.butterfly_png(os.fsencode(emoji_path)):
                        emoji = pg.image.load(str(emoji_path)).convert_alpha()
                        bounds = emoji.get_bounding_rect()
                        if bounds:
                            butterfly = emoji.subsurface(bounds)
            except (OSError, pg.error) as exc:
                print("无法加载系统蝴蝶表情：", exc)
        butterfly_path = assets / "assets" / "butterfly.png"
        if butterfly is None and butterfly_path.is_file():
            butterfly = pg.image.load(str(butterfly_path)).convert_alpha()
        butterfly_tex = upload_surface(butterfly) if butterfly is not None else None
        setup_open = media is not None
        setup_waiting = False
        camera_background = False
        capture_choices = {"record": settings["record_default"], "camera": settings["camera_default"]}
        media_status = None
        media_notice = None
        media_notice_until = 0.0
        if media is not None:
            setup_panel = _media_panel(pg, (456, 324))
            setup_tree = pg.transform.smoothscale(greeting_icon, (24, 24))
            setup_title = _make_control_surface(
                pg, settings["opening_title"], "A Christmas tree for you", 25)
            title_limit = setup_panel.get_width() - 32 - 6 - setup_tree.get_width()
            if setup_title.get_width() > title_limit:
                scale = title_limit / setup_title.get_width()
                setup_title = pg.transform.smoothscale(
                    setup_title, (title_limit, max(1, round(setup_title.get_height() * scale))))
            heading_height = max(setup_title.get_height(), setup_tree.get_height())
            setup_heading = pg.Surface((setup_title.get_width() + 6 + setup_tree.get_width(),
                                        heading_height), pg.SRCALPHA)
            setup_heading.blit(setup_title, (0, (heading_height - setup_title.get_height()) // 2))
            setup_heading.blit(setup_tree, (setup_title.get_width() + 6,
                                           (heading_height - setup_tree.get_height()) // 2))
            _center_label(setup_panel, setup_heading, 34)
            _center_label(setup_panel, _make_control_surface(
                pg, "Tips：建议开启下面两个按钮", "Tip: try turning on both options below.", 22), 74)
            _center_label(setup_panel, _make_control_surface(
                pg, "全屏食用效果更佳！", "Best enjoyed in full screen!", 25), 112)
            setup_tex = upload_surface(setup_panel)
            setup_options = {
                key: tuple(upload_surface(_make_capture_option(pg, label, fallback, enabled))
                           for enabled in (False, True))
                for key, label, fallback in (("record", "窗口录制", "Record this window"),
                                              ("camera", "打开摄像头记录此刻", "Turn on camera for this moment"))
            }
            start_options = []
            for caption, fallback in (("点击开启圣诞之旅吧～", "Start the Christmas journey"),
                                      ("跳过摄像头，开始播放", "Start without camera")):
                start_button = pg.Surface((386, 46), pg.SRCALPHA)
                pg.draw.rect(start_button, (108, 50, 78), start_button.get_rect(), border_radius=10)
                pg.draw.rect(start_button, (251, 206, 184), start_button.get_rect(), 1, border_radius=10)
                label = _make_control_surface(pg, caption, fallback, 27)
                _center_label(start_button, label, (46 - label.get_height()) // 2)
                start_options.append(upload_surface(start_button))
            media_badges = {
                key: upload_surface(_make_control_badge(pg, label, fallback))
                for key, label, fallback in (
                    ("record_idle", "点这里可以录制窗口视频！", "Click here to record the window!"),
                    ("record_live", "录制中 · 点击停止", "Recording · stop"),
                    ("record_save", "正在保存录像", "Saving recording"),
                    ("camera_idle", "点这里可以开启摄像头！", "Click here to turn on the camera!"),
                    ("camera_live", "摄像头开 · 点击关闭", "Camera on · turn off"),
                    ("portrait_background_on", "开启人像背景", "Show camera background"),
                    ("portrait_background_off", "关闭人像背景", "Hide camera background"),
                    ("camera_wait", "正在启动摄像头", "Starting camera"),
                    ("camera_blocked", "摄像头权限未开启", "Camera permission denied"),
                    ("camera_missing", "摄像头不可用", "Camera unavailable"),
                    ("record_saved", "已保存到 Camera", "Saved to Camera"),
                    ("record_silent", "已保存 · 无系统声音", "Saved without system audio"),
                    ("record_audio_unavailable", "录制中 · 系统声音不可用", "Recording · system audio unavailable"),
                    ("record_permission", "录制中 · 未授权系统录音", "Recording · system audio permission denied"),
                    ("record_saved_permission", "已保存 · 未授权系统录音", "Saved · system audio permission denied"),
                    ("record_failed", "录像未能保存", "Could not save recording"),
                )
            }
            camera_radius = 14
            camera_outline = pg.Surface(media.camera_size, pg.SRCALPHA)
            pg.draw.rect(camera_outline, (226, 175, 200, 242), camera_outline.get_rect(),
                         width=6, border_radius=camera_radius)
            camera_frame = upload_surface(camera_outline)
            camera_backdrop = pg.Surface(media.camera_size, pg.SRCALPHA)
            pg.draw.rect(camera_backdrop, (20, 13, 29, 255), camera_backdrop.get_rect(),
                         border_radius=camera_radius)
            camera_backdrop_tex = upload_surface(camera_backdrop)
            camera_tex = ctx.texture(media.camera_size, 4)
            camera_tex.filter = (gl.LINEAR, gl.LINEAR)
            camera_tex.repeat_x = camera_tex.repeat_y = False
        gift_root = _gift_directory(project)
        music = SceneMusic(pg)
        click_sound = _make_click_sound(pg)
        placeholder = upload_surface(_make_cover_placeholder(pg))

        def load_photo(path):
            try:
                return upload_surface(_photo_surface(pg, path, media))
            except (OSError, pg.error, subprocess.SubprocessError) as exc:
                print("无法读取照片：", path.name, exc)
                return None

        def load_gifts():
            result = []
            for index, (cover, paths, note_path, legend) in enumerate(_gift_contents(project)):
                label = " ".join(legend.split())
                legend_font = (_handwriting_font(pg, legend_font_size, label)
                               or pg.font.Font(None, legend_font_size))
                if legend_font.size(label)[0] > legend_label_limit:
                    while label and legend_font.size(label + "…")[0] > legend_label_limit:
                        label = label[:-1]
                    label += "…"
                result.append((
                    upload_surface(_make_ornament_surface(pg, index)),
                    upload_surface(_make_ornament_surface(pg, index, opened=True)),
                    load_photo(cover) if cover else None,
                    paths, note_path,
                    upload_surface(legend_font.render(label, True, (255, 241, 250))) if label else None,
                ))
            return result

        def make_legend_panels(gifts):
            longest = max((gift[5].width for gift in gifts if gift[5] is not None), default=0)
            size = (legend_label_x + longest + legend_right_pad, legend_row_height)
            return (upload_surface(_media_panel(pg, size, (24, 13, 32, 215))),
                    upload_surface(_media_panel(pg, size, (75, 37, 65, 246))))

        gifts = load_gifts()
        legend_row_tex, legend_hover_tex = make_legend_panels(gifts)
        tree_track = _tree_music(gift_root, assets)

        width, height = pg.display.get_window_size()
        drawable_scale = screen_drawable_scale(ctx, (width, height))
        print(f"显示器渲染比例：{drawable_scale[0]:.2f}x / {drawable_scale[1]:.2f}x")
        scene_size = (width, height)
        targets = _targets(ctx, gl, *scene_size, bloom)
        capture_fbo = capture_tex = None
        capture_size = None
        yaw, pitch, distance = -math.pi / 2, 0.43, 23.0
        auto = True
        dragging = False
        press_pos = None
        boxes, cards, controls, legend_hits = [], [], [], []
        camera_rect = None
        opened = None
        gallery_photos = []
        video_queue = deque()
        gallery_ducked = False
        note_tex = None
        note_layout = None
        note_rect = None
        note_view = None
        gift_note = ""
        gallery_time = 0.0
        gallery_closing = False
        gift_origin = (.50, .52)
        opened_rect = None
        selected = None
        photo_zoom = 0.0
        closing_photo = False
        clock = pg.time.Clock()
        elapsed = 0.0
        gift_rotation_time = 0.0
        opening_time = 0.0 if intro else INTRO_DURATION + 2.0
        opening_clock = opening_time
        butterfly_start = None
        greeting_time = 0.0
        school_ground_time = 0.0
        landing_yaw = None
        running = True
        snapshot_requested = False
        exposure = DEFAULT_EXPOSURE
        bloom_strength = DEFAULT_BLOOM

        def set_quad(w, h, x, y, pw, ph, angle=0.0):
            cx, cy = x + pw / 2, y + ph / 2
            c, s = math.cos(angle), math.sin(angle)
            quad = []
            for u, v in ((0, 0), (1, 0), (0, 1), (1, 1)):
                dx, dy = (u - .5) * pw, (.5 - v) * ph
                sx, sy = cx + dx * c - dy * s, cy + dx * s + dy * c
                quad.extend((2 * sx / w - 1, 1 - 2 * sy / h, u, v))
            quad = np.asarray(quad, dtype="f4")
            text_vbo.write(quad.tobytes())

        def draw_text(texture, w, h, x, y, scale, opacity):
            set_quad(w, h, x, y, texture.width * scale, texture.height * scale)
            ctx.enable(gl.BLEND)
            ctx.blend_func = (gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA)
            texture.use(location=0)
            text_program["u_time"].value = elapsed
            text_program["u_opacity"].value = opacity
            text_quad.render(gl.TRIANGLE_STRIP)
            ctx.blend_func = (gl.ONE, gl.ONE)

        def begin_gallery_close():
            nonlocal gallery_closing, gallery_time, gallery_ducked
            if gallery_closing:
                return
            gallery_closing = True
            # Skip the settled hold and reverse the same animation clock.
            gallery_time = min(gallery_time, 2.81)
            video_queue.clear()
            for video in gallery_videos.values():
                video.close()
            gallery_ducked = False

        def close_gallery():
            nonlocal opened, selected, photo_zoom, note_tex, note_layout, note_rect, note_view, gallery_ducked
            nonlocal gallery_closing
            gallery_closing = False
            opened = selected = None
            photo_zoom = 0.0
            for video in gallery_videos.values():
                video.close()
            gallery_videos.clear()
            video_queue.clear()
            gallery_ducked = False
            for texture in gallery_photos:
                texture.release()
            gallery_photos.clear()
            if note_tex is not None:
                note_tex.release()
                note_tex = None
            note_layout = note_rect = note_view = None

        def draw_photo(texture, rect, opacity, w, h, sprite=False, angle=0.0, corner_radius=0.0):
            set_quad(w, h, *rect, angle)
            photo_program["u_shade"].value = texture is None
            photo_program["u_sprite"].value = sprite
            photo_program["u_sprite_radius"].value = corner_radius
            photo_program["u_opacity"].value = opacity
            if texture is not None:
                texture.use(location=0)
                photo_program["u_border"].value = (min(.17, 1.35 / rect[2]),
                                                    min(.17, 1.35 / rect[3]))
            photo_quad.render(gl.TRIANGLE_STRIP)

        def draw_camera(rect, w, h):
            if opened is not None:
                draw_photo(camera_backdrop_tex, rect, 1, w, h, sprite=True)
            if media.update_camera_texture(camera_tex):
                draw_photo(camera_tex, rect, 1, w, h, sprite=True, corner_radius=camera_radius)
            draw_photo(camera_frame, rect, 1, w, h, sprite=True)

        def load_gallery(paths):
            for path in sorted(paths, key=lambda path: path.suffix.lower() not in VIDEO_SUFFIXES):
                if path.suffix.lower() in VIDEO_SUFFIXES:
                    if media is None or not media.supports_video:
                        print("此版本无法播放视频：", path.name)
                        continue
                    try:
                        video = GiftVideo(media, path, ctx, gl)
                    except (ValueError, OSError, gl.Error) as exc:
                        print("无法读取视频：", path.name, exc)
                        continue
                    gallery_videos[len(gallery_photos)] = video
                    video_queue.append(len(gallery_photos))
                    gallery_photos.append(video.texture)
                elif (texture := load_photo(path)) is not None:
                    gallery_photos.append(texture)

        def show_media_notice(key):
            nonlocal media_notice, media_notice_until
            media_notice, media_notice_until = key, time.monotonic() + 4.5

        def begin_opening():
            nonlocal setup_open, setup_waiting, media_status
            setup_open = setup_waiting = False
            if capture_choices["record"] and not media.start_recording(recording_render_size(pg.display.get_window_size(), drawable_scale)):
                show_media_notice("record_failed")
            media_status = media.record_status()
            clock.tick()

        def toggle_capture(key):
            nonlocal setup_waiting, camera_background
            if key == "start":
                if setup_waiting:
                    media.set_camera(False)
                    begin_opening()
                elif capture_choices["camera"]:
                    media.set_camera(True)
                    setup_waiting = True
                else:
                    begin_opening()
                return
            if setup_open:
                if not setup_waiting:
                    capture_choices[key] = not capture_choices[key]
            elif key == "camera":
                media.set_camera(media.camera_status() not in (1, 2))
            elif key == "portrait_background":
                camera_background = not camera_background
                media.set_camera_background(camera_background)
            elif media.record_status() == 1:
                media.stop_recording()
            elif media.record_status() != 2:
                if not media.start_recording(recording_render_size(pg.display.get_window_size(), drawable_scale)):
                    show_media_notice("record_failed")

        print("操作：拖动旋转 / 滚轮缩放 / 空格自动旋转 / -和+调整亮度 / [和]调整辉光 / S 截图 / R 重置 / Esc 退出")
        print("开场：Y 重播 / Enter 跳过或重播")
        print("礼物：点击开盒。Y 重新读取礼物设置并重播。")
        while running:
            frame_time = clock.tick(60) / 1000.0
            dt = min(frame_time, 0.08)
            if not setup_open:
                elapsed += dt
                if auto and opened is None:
                    gift_rotation_time += dt
                if opening_time < INTRO_DURATION + 2.0:
                    opening_clock += frame_time
                    opening_time = opening_scene_time(opening_clock)
                if opening_time >= INTRO_DURATION:
                    greeting_time = min(GREETING_FADE_SECONDS, greeting_time + dt)
                if opening_time >= SCHOOL_SWEEP_END:
                    school_ground_time += dt
                if opened is not None:
                    if gallery_closing:
                        gallery_time = max(0.0, gallery_time - dt * 1.65)
                        if gallery_time == 0.0:
                            close_gallery()
                    else:
                        gallery_time = min(4.0, gallery_time + dt)
            for event in pg.event.get():
                if event.type == pg.QUIT:
                    running = False
                elif event.type == pg.KEYDOWN:
                    if setup_open:
                        if event.key in (pg.K_RETURN, pg.K_KP_ENTER):
                            toggle_capture("start")
                        elif event.key in (pg.K_ESCAPE, pg.K_q):
                            running = False
                        continue
                    if event.key == pg.K_ESCAPE and selected is not None:
                        closing_photo = True
                    elif event.key == pg.K_ESCAPE and opened is not None:
                        begin_gallery_close()
                    elif event.key in (pg.K_ESCAPE, pg.K_q):
                        running = False
                    elif event.key == pg.K_SPACE:
                        auto = not auto
                    elif event.key in (pg.K_y, pg.K_RETURN, pg.K_KP_ENTER):
                        if event.key != pg.K_y and opening_time < INTRO_DURATION:
                            opening_time = opening_clock = INTRO_DURATION + 2.0
                            greeting_time = 0.0
                        else:
                            opening_time = opening_clock = 0.0
                            butterfly_start = None
                            greeting_time = 0.0
                            school_ground_time = 0.0
                            landing_yaw = None
                            close_gallery()
                            for closed_art, open_art, cover, _, _, legend in gifts:
                                closed_art.release()
                                open_art.release()
                                if cover is not None:
                                    cover.release()
                                if legend is not None:
                                    legend.release()
                            gifts = load_gifts()
                            legend_row_tex.release()
                            legend_hover_tex.release()
                            legend_row_tex, legend_hover_tex = make_legend_panels(gifts)
                            tree_track = _tree_music(gift_root, assets)
                            boxes.clear()
                            cards.clear()
                            legend_hits.clear()
                            clock.tick()
                            elapsed = 0.0
                            gift_rotation_time = 0.0
                            yaw, pitch, distance = -math.pi / 2, .43, 23.0
                    elif event.key == pg.K_r:
                        yaw, pitch, distance = -math.pi / 2, .43, 23.0
                    elif event.key == pg.K_s:
                        # Save after this frame is rendered below.
                        snapshot_requested = True
                    elif event.key in (pg.K_MINUS, pg.K_KP_MINUS):
                        exposure = max(.2, exposure - .08)
                        print(f"曝光: {exposure:.2f}")
                    elif event.key in (pg.K_EQUALS, pg.K_KP_PLUS):
                        exposure = min(1.5, exposure + .08)
                        print(f"曝光: {exposure:.2f}")
                    elif event.key == pg.K_LEFTBRACKET:
                        bloom_strength = max(0.0, bloom_strength - .06)
                        print(f"辉光: {bloom_strength:.2f}")
                    elif event.key == pg.K_RIGHTBRACKET:
                        bloom_strength = min(1.0, bloom_strength + .06)
                        print(f"辉光: {bloom_strength:.2f}")
                elif event.type == pg.MOUSEBUTTONDOWN and event.button == 1:
                    press_pos = event.pos
                    pg.mouse.get_rel()
                elif event.type == pg.MOUSEBUTTONUP and event.button == 1:
                    if press_pos is not None and not dragging and math.dist(press_pos, event.pos) <= 5:
                        if click_sound is not None:
                            click_sound.play()
                        if (control := next((key for key, rect in controls
                                               if contains(rect, event.pos)), None)) is not None:
                            if isinstance(control, str):
                                toggle_capture(control)
                            else:
                                pg.event.post(pg.event.Event(pg.KEYDOWN, key=control))
                        elif setup_open or gallery_closing:
                            pass
                        elif camera_rect is not None and contains(camera_rect, event.pos):
                            pass
                        elif selected is not None:
                            closing_photo = True
                        elif opened is not None:
                            index = next((index for index, rect, opacity in reversed(cards)
                                          if opacity > .26 and contains(rect, event.pos)), None)
                            if index is not None:
                                selected, closing_photo = index, False
                            elif gallery_time > .35:
                                begin_gallery_close()
                        else:
                            legend_hit = next(((index, rect) for index, rect in legend_hits
                                               if contains(rect, event.pos)), None)
                            hit = next(((index, rect) for index, rect, cover_rect, tilt, opacity in reversed(boxes)
                                        if opacity > .28 and
                                        (contains(rect, event.pos) or contains(cover_rect, event.pos, tilt))), None)
                            if legend_hit is not None:
                                index, rect = legend_hit
                                x, y, _, side = rect
                                origin = next((box[1] for box in boxes if box[0] == index),
                                              (x, y, side, side))
                                hit = index, origin
                            if hit is not None:
                                opened, opened_rect = hit
                                x, y, extent, _ = opened_rect
                                gift_origin = ((x + extent * .53) / w, (y + extent * .43) / h)
                                opened_rect = (x / w, y / h, extent / min(w, h))
                                gallery_time = 0.0
                                gift_note = _read_gift_note(gifts[opened][4])
                                load_gallery(gifts[opened][3])
                                clock.tick()
                    press_pos = None
                    dragging = False
                elif event.type == pg.MOUSEWHEEL and not setup_open:
                    if opened is None:
                        distance = float(np.clip(distance - event.y * 1.15, 13.0, 36.0))
                    elif note_rect is not None and contains(note_rect, pg.mouse.get_pos()):
                        scroll = max(0, min(note_layout.max_scroll, note_layout.scroll - event.y * 42))
                        if scroll != note_layout.scroll:
                            note_layout.scroll = scroll
                            note_tex.write(pg.image.tostring(note_layout.render(), "RGBA", True))

            if not running:
                break
            if setup_waiting and media.camera_status() != 1:
                begin_opening()
            dx, dy = pg.mouse.get_rel()
            if not setup_open and opened is None and press_pos is not None and pg.mouse.get_pressed()[0]:
                dragging = dragging or math.dist(pg.mouse.get_pos(), press_pos) > 5
            if dragging and pg.mouse.get_pressed()[0]:
                yaw -= dx * .006
                pitch = float(np.clip(pitch + dy * .0045, -.08, 1.12))
            elif auto and opened is None and not setup_open:
                yaw += dt * .065

            w, h = pg.display.get_window_size()
            if w < 16 or h < 16:
                continue
            screen_size = drawable_dimensions((w, h), drawable_scale)
            desired_capture = (recording_render_size((w, h), drawable_scale)
                               if media is not None and media.record_status() == 1 else None)
            if desired_capture != capture_size:
                if capture_fbo is not None:
                    capture_fbo.release()
                    capture_tex.release()
                    capture_fbo = capture_tex = None
                capture_size = desired_capture
                if capture_size is not None:
                    capture_tex = ctx.texture(capture_size, 4)
                    capture_tex.filter = (gl.LINEAR, gl.LINEAR)
                    capture_fbo = ctx.framebuffer(color_attachments=[capture_tex])
            desired_scene = capture_size or (w, h)
            if desired_scene != scene_size:
                _release_targets(targets)
                scene_size = desired_scene
                targets = _targets(ctx, gl, *scene_size, bloom)

            view_distance, view_yaw, view_pitch, view_target = opening_camera(
                opening_time, distance, yaw, pitch)
            mvp, _ = camera_matrices(w / h, view_distance, view_yaw, view_pitch, view_target)
            framing = 1.0 - .06 * smooth_progress(opening_time, INTRO_DURATION - 2.4, INTRO_DURATION)
            tree_mvp, tree_zoom = tree_projection(mvp, framing)
            butterfly_alpha = 0.0
            if butterfly_tex is not None and not setup_open and opened is None:
                butterfly_alpha = smooth_progress(opening_time, INTRO_DURATION - 2.40, INTRO_DURATION - .15)
                if butterfly_alpha:
                    if butterfly_start is None:
                        butterfly_start = (elapsed, view_yaw)
                    started_at, start_yaw = butterfly_start
                    butterfly_rect, butterfly_bank, butterfly_near = butterfly_pose(
                        w, h, tree_mvp, elapsed - started_at, start_yaw, view_yaw)
            pixel_scale = scene_size[1] * .5 / math.tan(math.radians(47) / 2)
            reveal, star_pos, star_gain, sky_gain, opening = opening_cue(opening_time)
            greeting_opacity = smooth_progress(greeting_time, 0.0, GREETING_FADE_SECONDS)
            ctx.enable(gl.BLEND)
            ctx.blend_func = (gl.ONE, gl.ONE)
            bind_target(ctx, targets["scene_fbo"], scene_size)
            ctx.clear(0.0, 0.0, 0.0, 1.0)
            if butterfly_alpha and butterfly_near < 1.0:
                ctx.blend_func = (gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA)
                draw_photo(butterfly_tex, butterfly_rect, butterfly_alpha * (1.0 - butterfly_near) * .88,
                           w, h, sprite=True, angle=butterfly_bank)
                ctx.blend_func = (gl.ONE, gl.ONE)
            particle_program["u_mvp"].write(mvp.T.astype("f4").tobytes())
            particle_program["u_tree_mvp"].write(tree_mvp.T.astype("f4").tobytes())
            particle_program["u_tree_zoom"].value = tree_zoom
            particle_program["u_time"].value = elapsed
            particle_program["u_pixel_scale"].value = pixel_scale
            particle_program["u_aspect"].value = w / h
            particle_program["u_opening"].value = opening
            particle_program["u_opening_time"].value = opening_time
            if landing_yaw is None and opening_time >= SCHOOL_LANDING_START:
                landing_yaw = yaw
            particle_program["u_school_orbit"].value = (
                yaw if landing_yaw is None else landing_yaw, school_ground_time, SCHOOL_LANDING_START,
            )
            particle_program["u_reveal"].value = reveal
            particle_program["u_background"].value = sky_gain
            particle_program["u_star_gain"].value = star_gain
            particle_program["u_star_pos"].value = star_pos
            particles.render(gl.POINTS)
            draw_whale(gl, whale_program, whale_quad, whale, tree_mvp, w, h, elapsed,
                       opening_time, tree_zoom)
            ribbon_program["u_mvp"].write(tree_mvp.T.astype("f4").tobytes())
            ribbon_program["u_time"].value = elapsed
            ribbon_program["u_opening"].value = opening
            ribbon_program["u_reveal"].value = reveal
            ribbon_vao.render(gl.TRIANGLES)

            ctx.disable(gl.BLEND)
            if targets["bloom_on"]:
                bind_target(ctx, targets["af"], (targets["bw"], targets["bh"]))
                ctx.clear(0, 0, 0, 1)
                targets["scene"].use(location=0)
                extract_quad.render(gl.TRIANGLE_STRIP)
                # Two Gaussian passes; repeat once for a more velvety glow.
                for _ in range(1):
                    bind_target(ctx, targets["bf"], (targets["bw"], targets["bh"]))
                    targets["a"].use(location=0)
                    blur_program["u_step"].value = (1 / targets["bw"], 0.0)
                    blur_quad.render(gl.TRIANGLE_STRIP)
                    bind_target(ctx, targets["af"], (targets["bw"], targets["bh"]))
                    targets["b"].use(location=0)
                    blur_program["u_step"].value = (0.0, 1 / targets["bh"])
                    blur_quad.render(gl.TRIANGLE_STRIP)

            # Compose at recording resolution before presenting the window preview.
            bind_target(ctx, capture_fbo if capture_fbo is not None else ctx.screen,
                        capture_size or screen_size)
            ctx.clear(0, 0, 0, 1)
            targets["scene"].use(location=0)
            (targets["a"] if targets["bloom_on"] else targets["scene"]).use(location=1)
            compose_program["u_bloom_strength"].value = bloom_strength if targets["bloom_on"] else 0.0
            compose_program["u_exposure"].value = exposure
            compose_program["u_aspect"].value = w / h
            compose_quad.render(gl.TRIANGLE_STRIP)
            ctx.enable(gl.BLEND)
            ctx.blend_func = (gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA)
            caption_scale = min(1.0, w * .26 / text_tex.width)
            caption_y = h * .062
            blessing_x = w * .042
            blessing_y = caption_y + text_tex.height * caption_scale + 7
            blessing_width = blessing_tex.width + 5 + greeting_icon_tex.width
            blessing_height = max(blessing_tex.height, greeting_icon_tex.height)
            blessing_scale = min(.69, caption_scale * .87, w * .24 / blessing_width)
            camera_y = blessing_y + blessing_height * blessing_scale + 15
            camera_state = media.camera_status() if media is not None and not setup_open else 0
            camera_rect = None
            source_width, source_height = WindowMedia.camera_size
            camera_scale = min(.65, w * .30 / source_width, h * .34 / source_height)
            camera_width = source_width * camera_scale
            if camera_state == 2:
                camera_rect = (blessing_x, min(camera_y, h * .38),
                               camera_width, source_height * camera_scale)
            margin = min(34.0, max(12.0, w * .025), w * .08, h * .08)
            hint_scale = min(.64, max(.39, h / 1250.0), w / 680.0, h / 350.0)
            badge_rows = []
            if not setup_open:
                badges = []
                if media is not None:
                    record_state = media.record_status()
                    audio_state = media.record_audio_status()
                    if record_state != media_status:
                        if record_state == 3:
                            saved_badge = {2: "record_saved", -2: "record_saved_permission"}.get(
                                audio_state, "record_silent")
                            show_media_notice(saved_badge)
                            print("录像已保存：", media.path)
                        elif record_state == -1:
                            show_media_notice("record_failed")
                        media_status = record_state
                    record_badge = {1: "record_live", 2: "record_save"}.get(record_state, "record_idle")
                    if record_state == 1:
                        record_badge = {-2: "record_permission", -1: "record_audio_unavailable"}.get(
                            audio_state, record_badge)
                    camera_badge = {1: "camera_wait", 2: "camera_live", -1: "camera_blocked",
                                    -2: "camera_missing"}.get(camera_state, "camera_idle")
                    badges.extend((("record", media_badges[record_badge]), ("camera", media_badges[camera_badge])))
                    if camera_state == 2 and media.supports_camera_background:
                        background_badge = "portrait_background_off" if camera_background else "portrait_background_on"
                        badges.append(("portrait_background", media_badges[background_badge]))
                if opened is None:
                    badges.append((pg.K_y, replay_tex))
                y = h - margin
                for key, badge in badges:
                    y -= badge.height * hint_scale
                    rect = (margin, y, badge.width * hint_scale, badge.height * hint_scale)
                    badge_rows.append((key, badge, rect))
                    y -= 7
                if media_notice is not None and time.monotonic() < media_notice_until:
                    badge = media_badges[media_notice]
                    notice_h = badge.height * hint_scale
                    rect = (margin, y - notice_h, badge.width * hint_scale, notice_h)
                    badge_rows.append((None, badge, rect))
            boxes = []
            if opened is None:
                arrival_time = opening_time - (INTRO_DURATION - 2.65)
                for index, rect, opacity, _ in gift_layout(
                    len(gifts), tree_mvp, w, h, gift_rotation_time, 1.0, arrival_time
                ):
                    closed, _, cover, *_ = gifts[index]
                    cover = cover or placeholder
                    x, y, extent, _ = rect
                    mount_x, mount_y, tilt = (
                        (.81, .69, .16), (.31, .73, -.23), (.79, .55, .19), (.80, .74, -.17)
                    )[index % 4]
                    tilt += .035 * math.sin(gift_rotation_time * 1.4 + index * 1.9)
                    cover_w, cover_h = fit_photo(cover.width / cover.height, extent * .61, extent * .55)
                    cover_rect = (x + extent * mount_x - cover_w / 2,
                                  y + extent * mount_y - cover_h / 2, cover_w, cover_h)
                    draw_photo(closed, rect, opacity, w, h, sprite=True)
                    draw_photo(cover, cover_rect, opacity, w, h, angle=tilt)
                    boxes.append((index, rect, cover_rect, tilt, opacity))
                cards = []
            else:
                origin = (gift_origin[0] * w, gift_origin[1] * h)
                if gift_note and w >= 100 and h >= 80:
                    top = round(h * .036)
                    note_width = round(w * .45)
                    note_x = w - round(margin) - note_width
                    note_size = (note_width, h - top - round(min(margin, h * .06)))
                    if note_view != note_size:
                        new_layout = GiftNote(pg, gift_note, *note_size)
                        if note_layout is not None and note_layout.max_scroll:
                            new_layout.scroll = round(new_layout.max_scroll *
                                                      note_layout.scroll / note_layout.max_scroll)
                        if note_tex is not None:
                            note_tex.release()
                        note_layout = new_layout
                        note_tex = upload_surface(note_layout.render())
                        note_view = note_size
                    used_width = note_width + 6 if note_layout.max_scroll else note_layout.ink_width
                    note_rect = (note_x, top, used_width, note_layout.height)
                else:
                    note_rect = None
                camera_column = None
                if camera_rect is not None:
                    cx, cy, cw, ch = camera_rect
                    camera_column = (0, 0, cx + cw, cy + ch)
                reserved = tuple(rect for rect in (camera_column, note_rect) if rect is not None)
                reserved += tuple(rect for _, _, rect in badge_rows)
                spaces = gallery_spaces(w, h, reserved)
                cards = gallery_layout([t.width / t.height for t in gallery_photos],
                                       w, h, gallery_time, origin, reserved=reserved)
                shade = smooth_progress(gallery_time, 0.05, 1.65)
                draw_photo(None, (0, 0, w, h), .69 * shade, w, h)
                box_light = 1.0 - smooth_progress(gallery_time, .40, 1.20)
                if box_light > 0.0:
                    box_x, box_y, box_size = opened_rect
                    size = box_size * min(w, h)
                    box_rect = (box_x * w, box_y * h, size, size)
                    lid = 1.0 - smooth_progress(gallery_time, 0.0, .24) if gallery_closing else 0.0
                    if lid < 1.0:
                        draw_photo(gifts[opened][1], box_rect, box_light * (1.0 - lid), w, h, sprite=True)
                    if lid > 0.0:
                        draw_photo(gifts[opened][0], box_rect, lid, w, h, sprite=True)
                if selected is not None:
                    zoom_step = dt / (.42 if closing_photo else .52)
                    photo_zoom = min(1.0, max(0.0, photo_zoom +
                                              (-zoom_step if closing_photo else zoom_step)))
                    if closing_photo and photo_zoom == 0.0:
                        selected = None
                if video_queue and gallery_videos[video_queue[0]].finished:
                    finished_index = video_queue.popleft()
                    if selected == finished_index and video_queue and not closing_photo:
                        selected = video_queue[0]
                if video_queue:
                    index = video_queue[0]
                    video = gallery_videos[index]
                    if not video.started and cards[index][2] > .26:
                        video.start()
                        gallery_ducked |= bool(video.has_audio)
                    if video.started:
                        video.update(time.monotonic())
                else:
                    gallery_ducked = False
                for index, rect, opacity in cards:
                    video = gallery_videos.get(index)
                    if index != selected:
                        draw_photo(gallery_photos[index], rect, opacity, w, h)
                        if video is not None:
                            x, y, card_w, card_h = rect
                            size = min(28.0, min(card_w, card_h) * .32)
                            inset = min(4, size * .35)
                            draw_photo(play_tex, (x + card_w - size - inset, y + inset, size, size),
                                       opacity, w, h, sprite=True)
                if selected is not None:
                    _, focus_rect, focus_opacity = cards[selected]
                    texture = gallery_photos[selected]
                    progress = smooth_progress(photo_zoom, 0, 1)
                    floating = math.sin(elapsed * 1.65) * 4.0
                    target = gallery_focus(texture.width / texture.height, spaces, floating)
                    rect = tuple(a + (b - a) * progress for a, b in zip(focus_rect, target))
                    rect = _place_gallery_rect(rect, spaces)
                    draw_photo(None, (0, 0, w, h), .57 * progress, w, h)
                    draw_photo(texture, rect, focus_opacity + (1.0 - focus_opacity) * progress, w, h)
            ctx.blend_func = (gl.ONE, gl.ONE)
            if opened is None:
                if butterfly_alpha and butterfly_near > 0.0:
                    ctx.blend_func = (gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA)
                    draw_photo(butterfly_tex, butterfly_rect, butterfly_alpha * butterfly_near,
                               w, h, sprite=True, angle=butterfly_bank)
                    ctx.blend_func = (gl.ONE, gl.ONE)
                school_caption = school_caption_layout(opening_time, w, h, school_title_tex.size)
                if school_caption is not None:
                    x, center_y, scale, opacity, amplitude, phase = school_caption
                    caption_h = school_title_tex.height * scale * 1.65
                    set_quad(w, h, x, center_y - caption_h / 2, school_title_tex.width * scale, caption_h)
                    ctx.blend_func = (gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA)
                    school_title_tex.use(location=0)
                    caption_program["u_opacity"].value = opacity
                    caption_program["u_flow"].value = (amplitude, phase)
                    caption_quad.render(gl.TRIANGLE_STRIP)
            if opened is None and greeting_opacity > 0.0:
                draw_text(text_tex, w, h, w * .035, caption_y, caption_scale, greeting_opacity)
                draw_text(blessing_tex, w, h, blessing_x,
                          blessing_y + (blessing_height - blessing_tex.height) * blessing_scale / 2,
                          blessing_scale, greeting_opacity)
                ctx.blend_func = (gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA)
                icon_rect = (blessing_x + (blessing_tex.width + 5) * blessing_scale,
                             blessing_y + (blessing_height - greeting_icon_tex.height) * blessing_scale / 2,
                             greeting_icon_tex.width * blessing_scale,
                             greeting_icon_tex.height * blessing_scale)
                draw_photo(greeting_icon_tex, icon_rect, greeting_opacity, w, h, sprite=True)
            elif opened is not None:
                if note_rect is not None:
                    note_opacity = smooth_progress(gallery_time, 1.23, 2.62)
                    draw_text(note_tex, w, h, *note_rect[:2], 1.0, note_opacity)
                    if note_layout.max_scroll and note_opacity:
                        x, y, _, nh = note_rect
                        nw = note_tex.width
                        thumb = max(8, round(nh * nh / (nh + note_layout.max_scroll)))
                        offset = (nh - thumb) * note_layout.scroll / note_layout.max_scroll
                        ctx.blend_func = (gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA)
                        draw_photo(None, (x + nw + 4, y, 2, nh), .40 * note_opacity, w, h)
                        draw_photo(note_scroll_tex, (x + nw + 4, y + offset, 2, thumb),
                                   .68 * note_opacity, w, h, sprite=True)
                        ctx.blend_func = (gl.ONE, gl.ONE)
                if not gallery_photos:
                    scale = min(.82, w * .66 / empty_tex.width)
                    ew, eh = empty_tex.width * scale, empty_tex.height * scale
                    x, y, width, _ = _place_gallery_rect(((w - ew) / 2, h * .46, ew, eh), spaces)
                    draw_text(empty_tex, w, h, x, y, width / empty_tex.width,
                              smooth_progress(gallery_time, .75, 1.2))

            controls = []
            legend_hits = []
            ctx.enable(gl.BLEND)
            ctx.blend_func = (gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA)
            if setup_open:
                draw_photo(None, (0, 0, w, h), .61, w, h)
                scale = min(1.0, w * .90 / setup_tex.width, h * .84 / setup_tex.height)
                panel_w, panel_h = setup_tex.width * scale, setup_tex.height * scale
                panel_x, panel_y = (w - panel_w) / 2, (h - panel_h) / 2
                draw_photo(setup_tex, (panel_x, panel_y, panel_w, panel_h), 1, w, h, sprite=True)
                for key, offset in (("record", 150), ("camera", 202), ("start", 262)):
                    badge = start_options[setup_waiting] if key == "start" else setup_options[key][capture_choices[key]]
                    rect = (panel_x + 35 * scale, panel_y + offset * scale,
                            badge.width * scale, badge.height * scale)
                    draw_photo(badge, rect, 1, w, h, sprite=True)
                    controls.append((key, rect))
            else:
                if opened is None and gifts:
                    legend_opacity = greeting_opacity
                    if legend_opacity > 0:
                        row_w, row_h = legend_row_tex.size
                        available_h = h - 2 * margin
                        gap = min(6, available_h / len(gifts) * .12)
                        row_budget = (available_h - (len(gifts) - 1) * gap) / len(gifts)
                        scale = min(legend_max_height / row_h, row_budget / row_h,
                                    legend_max_width / row_w, w * .28 / row_w)
                        height = row_h * scale
                        stride = height + gap
                        top = h - margin - (len(gifts) * stride - gap)
                        panel_w = row_w * scale
                        x = w - margin - panel_w
                        icon_size = 39 * scale
                        mouse = pg.mouse.get_pos()
                        for index in range(len(gifts)):
                            y = top + index * stride
                            rect = (x, y, panel_w, height)
                            if legend_opacity > .28:
                                legend_hits.append((index, rect))
                            panel = legend_hover_tex if contains(rect, mouse) else legend_row_tex
                            draw_photo(panel, rect, legend_opacity, w, h, sprite=True)
                            if index not in legend_numbers:
                                legend_numbers[index] = upload_surface(
                                    legend_number_font.render(f"{index + 1:02d}", True, (255, 221, 172)))
                            number = legend_numbers[index]
                            draw_photo(number, (x + 24 * scale, y + (height - number.height * scale) / 2,
                                       number.width * scale, number.height * scale),
                                       legend_opacity, w, h, sprite=True)
                            draw_photo(gifts[index][0], (x + 60 * scale, y + (height - icon_size) / 2,
                                       icon_size, icon_size), legend_opacity, w, h, sprite=True)
                            label = gifts[index][5]
                            if label is not None:
                                tw, th = label.width * scale, label.height * scale
                                draw_photo(label, (x + legend_label_x * scale, y + (height - th) / 2, tw, th),
                                           legend_opacity, w, h, sprite=True)
                if camera_rect is not None:
                    draw_camera(camera_rect, w, h)
                if opened is None and greeting_opacity > 0:
                    tip_x, tip_y = blessing_x, camera_y
                    if camera_rect is not None:
                        tip_y = camera_rect[1] + camera_rect[3] + min(13, .018 * h)
                    tip_bottom = min((rect[1] for _, _, rect in badge_rows), default=h - margin)
                    tip_width = min(w * .285, camera_width * 1.33)
                    tip_scale = min(.88, tip_width / max(tip.width for tip in camera_tips),
                                    (tip_bottom - tip_y - 8) / sum(tip.height + 5 for tip in camera_tips))
                    if tip_scale > 0:
                        for tip in camera_tips:
                            draw_text(tip, w, h, tip_x, tip_y, tip_scale, greeting_opacity)
                            tip_y += (tip.height + 5) * tip_scale
                        ctx.blend_func = (gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA)
                for key, badge, rect in badge_rows:
                    draw_photo(badge, rect, .92 if key is not None else 1, w, h, sprite=True)
                    if key is not None:
                        controls.append((key, rect))

            if not setup_open:
                music.update(dt, tree_track, duck=gallery_ducked)
            if capture_fbo is not None:
                try:
                    media.record_window(capture_fbo, capture_size)
                except (gl.Error, ValueError) as exc:
                    print("读取录像画面失败：", exc)
                    media.stop_recording()
                ctx.disable(gl.BLEND)
                bind_target(ctx, ctx.screen, screen_size)
                capture_tex.use(location=0)
                present_quad.render(gl.TRIANGLE_STRIP)
            if snapshot_requested:
                try:
                    filename = "ChristmasTree_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".png"
                    raw = ctx.screen.read(viewport=(0, 0, *screen_size),
                                          components=3, alignment=1)
                    shot = pg.image.fromstring(raw, screen_size, "RGB", True)
                    pg.image.save(shot, filename)
                    print("截图已保存：", filename)
                except Exception as exc:
                    print("保存截图失败：", exc)
                snapshot_requested = False
            pg.display.flip()

        _release_targets(targets)
    finally:
        for video in gallery_videos.values():
            video.close()
        if media is not None:
            media.stop_recording(wait=True)
            media.set_camera(False)
        if ctx is not None:
            ctx.release()
        pg.quit()


def self_test():
    """CPU-only sanity check; works without any OpenGL or pygame installation."""
    for quality in ("low", "medium"):
        scene = build_scene(quality, seed=100)
        assert scene.shape[1] == 10
        assert len(scene) > 50_000
        assert np.isfinite(scene).all()
        assert (scene[:,6] > 0).all()
        assert set(range(22)).issubset(set(scene[:, 8].astype(int)))
        fish_speeds = [-.28, .23, -.22, .18, -.16, .13]
        for kind in (18, 20):
            speeds = np.unique(scene[scene[:, 8] == kind, 9])
            assert np.allclose(speeds, sorted(fish_speeds))
        ground = scene[scene[:, 8] == 15]
        assert set(ground[:, 9]) == {0, 1, 2, 3}
        ground_brightness = []
        for orbit in range(4):
            ring = ground[ground[:, 9] == orbit]
            assert np.std(np.linalg.norm(ring[:, :2], axis=1)) < .08
            assert np.std(ring[:, 2]) < .02
            ground_brightness.append(float(ring[:, 3:6].mean()))
        assert all(a > b for a, b in zip(ground_brightness, ground_brightness[1:]))
        frost = scene[scene[:, 8] == 16]
        assert np.std(frost[:, 2]) < .035
        assert frost[frost[:, 9] < 4, 3:6].mean() > 3 * frost[frost[:, 9] > 9, 3:6].mean()
        whales = scene[scene[:, 8] == 19]
        assert len(whales) == 1 and whales[0, 2] < 0
        assert np.allclose(whales[0, [0, 6, 9]], (7.5, 2.0 / 3.0, -.28))
        print(f"{quality:6s}: {len(scene):,} particles, all finite")
    ribbon, indices = build_silk_ribbon()
    assert np.isfinite(ribbon).all()
    assert indices.min() >= 0 and indices.max() < len(ribbon)
    half = len(ribbon)//2
    assert np.allclose(ribbon[half-2:half,:3], [0.,0.,RIBBON_TOP])
    assert np.allclose(ribbon[-2:,:3], [0.,0.,RIBBON_TOP])
    print("Silk ribbons: valid mesh, both ends meet at the tapered tip")
    for yaw in (-3, 0, 2.1):
        mvp, view = camera_matrices(WINDOW_W/WINDOW_H, 22.5, yaw, .3)
        assert np.isfinite(mvp).all() and abs(np.linalg.det(view)) > 0.95
    assert opening_cue(0)[1] == (0.0, 0.0, .39)
    assert opening_cue(.79)[1][2] > opening_cue(1.22)[1][2] + .5
    assert np.allclose(opening_cue(INTRO_DURATION)[1], (0, 0, 9.93))
    assert opening_camera(INTRO_DURATION, 23, -1.5, .43) == (23, -1.5, .43, 4.1)
    mvp, _ = camera_matrices(1280 / 780, 23, -math.pi / 2, .43)
    assert not gallery_layout([], 1280, 780, 2.8, (640, 300))
    mounted = gift_layout(4, mvp, 1280, 780, 12, 1)
    arriving = gift_layout(4, mvp, 1280, 780, 12, 1, 1.4)
    assert len(mounted) == len(arriving) == 4
    assert all(a[1][2] > b[1][2] for a, b in zip(arriving, mounted))
    assert gift_layout(4, mvp, 1280, 780, 12, 1, 4.65) == mounted
    assert contains((10, 20, 60, 20), (40, 52), math.pi / 2)
    assert not contains((10, 20, 60, 20), (66, 30), math.pi / 2)
    for count in (1, 5, 41):
        aspects = [.65 if i % 2 else 1.65 for i in range(count)]
        floor = gallery_layout(aspects, 1280, 780, 1.09, (640, 300))
        settled = gallery_layout(aspects, 1280, 780, 3.0, (640, 300))
        assert {card[0] for card in settled} == set(range(count))
        assert floor[0][1][1] > settled[0][1][1]
        assert all(abs(rect[2] / rect[3] - aspects[index]) < .001 for index, rect, _ in settled)
        assert all(0 < x < x + width < 1280 and 0 < y < y + height < 780
                   for _, (x, y, width, height), _ in settled)
    overlays = ((0, 0, 302, 325), (670, 29, 320, 43), (30, 655, 220, 95))
    aspects = [2.17] * 6 + [.75]
    for seconds in (.2, .9, 1.5, 2.2, 3.0):
        cards = gallery_layout(aspects, 1280, 780, seconds, (640, 300), reserved=overlays)
        assert len(cards) == len(aspects)
        assert all(x + pw <= ox or x >= ox + ow or y + ph <= oy or y >= oy + oh
                   for _, (x, y, pw, ph), _ in cards for ox, oy, ow, oh in overlays)
    assert any(x + pw > 1150 and y > 72 for _, (x, y, pw, _), _ in cards)
    print("CPU 检查通过。GPU 图形渲染还需要在本机运行检查。")


def main():
    parser = argparse.ArgumentParser(description="粉金星河圣诞树 (ModernGL)")
    parser.add_argument("--quality", choices=tuple(QUALITY_SCALE), default="medium")
    parser.add_argument("--width", type=int, default=WINDOW_W)
    parser.add_argument("--height", type=int, default=WINDOW_H)
    parser.add_argument("--no-bloom", action="store_true", help="禁用辉光，提高帧率")
    parser.add_argument("--no-intro", action="store_true", help="直接显示完整圣诞树")
    parser.add_argument("--self-test", action="store_true", help="只检查粒子数据，不打开图形窗口")
    args = parser.parse_args()
    if args.self_test:
        self_test()
        return
    run(args.quality, max(args.width, 480), max(args.height, 320),
        not args.no_bloom, not args.no_intro)


if __name__ == "__main__":
    main()
