# -*- coding: utf-8 -*-
"""可复用的同心弧控件：细弧、弧栈、突触光带（含像素浪潮）。

设计原则：本模块不预设任何语义。圆心、朝向、每一层的半径/张角/厚度/颜色/标签/
绑定数据全部由调用方传入；"A/B/C""CPU/VRAM/TOPS""PREV/MAIN" 都只是调用方贴的
标签，模块不认识它们。

三层入口：
    draw_idle_arc(...)   单条悬停前的细弧
    draw_stack(...)      多层同心弧栈（arc / gauge / progress 三种内建画法 + 自定义）
    draw_synapse(...)    两点之间的光带，可挂像素浪潮

所有尺寸参数单位都是「设备无关像素」，函数内部统一乘 dpi。
"""

import math
import random

from PIL import Image, ImageDraw


# ---------------- 规格 ----------------


class IdleArcSpec(object):
    """未展开时浮在控件旁的一条细弧。"""

    def __init__(self, span_deg=110.0, thickness=1.2, color=(126, 220, 255, 152),
                 radius_offset=2.2):
        self.span_deg = span_deg
        self.thickness = thickness
        self.color = color
        self.radius_offset = radius_offset


class SynapseSpec(object):
    """两点之间的光带；wave=True 时沿轴线铺像素立方体。"""

    def __init__(self, color=(255, 206, 96), glow_alpha=44, glow_width=7.0,
                 strands=((0.0, 2.4, 232), (2.2, 1.1, 120), (-2.2, 1.1, 100)),
                 min_length=26.0, pad_start=2.0, pad_end=0.0,
                 wave=True, wave_spacing=4.0, wave_count=(8, 28),
                 wave_amplitude=(1.5, 4.0, 0.06), wave_freq=1.8, wave_cube=1.35):
        self.color = color
        self.glow_alpha = glow_alpha
        self.glow_width = glow_width
        self.strands = strands
        self.min_length = min_length
        self.pad_start = pad_start
        self.pad_end = pad_end
        self.wave = wave
        self.wave_spacing = wave_spacing
        self.wave_count = wave_count
        self.wave_amplitude = wave_amplitude
        self.wave_freq = wave_freq
        self.wave_cube = wave_cube


class ArcLayer(object):
    """弧栈里的一层。

    kind: "arc" 整段 | "gauge" 按比例填充 | "progress" 轨道+进度+节点+箭头 |
          "custom" 交给 draw(draw, ctx) 自己画
    radius: 该层半径（设备无关像素，绝对半径，由调用方算好）
    value: kind=gauge/progress 时的取值函数 value(data, clock) -> 0..1
    data:  绑定数据，模块原样透传，不解释
    draw:  kind="custom" 时的画法 (ImageDraw, ctx) -> None
    """

    def __init__(self, radius, thickness=2.0, color=(255, 255, 255, 200),
                 kind="arc", span_deg=None, label=None, label_angle=None,
                 label_offset=0.0, label_size=8.0, label_anchor="mm",
                 data=None, value=None, draw=None):
        self.radius = radius
        self.thickness = thickness
        self.color = color
        self.kind = kind
        self.span_deg = span_deg
        self.label = label
        self.label_angle = label_angle
        self.label_offset = label_offset
        self.label_size = label_size
        self.label_anchor = label_anchor
        self.data = data or {}
        self.value = value
        self.draw = draw


# ---------------- 基础 ----------------


def polar(cx, cy, radius, degrees):
    rad = math.radians(degrees)
    return cx + math.cos(rad) * radius, cy + math.sin(rad) * radius


def _arc(draw, cx, cy, radius, start, end, color, thickness):
    if thickness <= 0:
        return
    draw.arc([cx - radius, cy - radius, cx + radius, cy + radius],
             start, end, fill=color, width=max(1, int(round(thickness))))


def _eval(layer, clock, default=1.0):
    if layer.value is not None:
        try:
            return max(0.0, min(1.0, float(layer.value(layer.data, clock))))
        except Exception:
            return default
    try:
        return max(0.0, min(1.0, float(layer.data.get("value", default))))
    except (TypeError, ValueError):
        return default


# ---------------- 细弧 ----------------


def draw_idle_arc(canvas, cx, cy, outward_deg, radius, spec, dpi):
    """在 (cx, cy) 外侧画一条细弧；radius 是控件自身半径（设备无关像素）。"""
    r = radius + spec.radius_offset * dpi
    half = spec.span_deg / 2.0
    draw = ImageDraw.Draw(canvas, "RGBA")
    _arc(draw, cx, cy, r, outward_deg - half, outward_deg + half,
         spec.color, spec.thickness * dpi)


# ---------------- 突触 + 像素浪潮 ----------------


def wave_phases(count, seed=None):
    """生成一组固定相位；调用方缓存它，避免逐帧重随机。"""
    rng = random.Random(seed)
    return [rng.uniform(0.0, math.tau) for _ in range(count)]


def draw_synapse(canvas, start, end, spec, dpi, clock, phases=None,
                 length_override=None):
    """start/end 为设备像素坐标；返回本次绘制的脏区矩形，未画返回 None。"""
    ax, ay = start
    bx, by = end
    dx, dy = bx - ax, by - ay
    length = math.hypot(dx, dy)
    if length_override is not None:
        length = max(length, length_override)
    if length < 6 * dpi:
        return None
    ux, uy = dx / length, dy / length
    vx, vy = -uy, ux

    ax += ux * spec.pad_start * dpi
    ay += uy * spec.pad_start * dpi
    bx -= ux * spec.pad_end * dpi
    by -= uy * spec.pad_end * dpi
    span = math.hypot(bx - ax, by - ay)
    if span < 4 * dpi:
        return None

    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")
    draw.line([(ax, ay), (bx, by)], fill=spec.color + (spec.glow_alpha,),
              width=max(2, int(round(spec.glow_width * dpi))))
    for offset, thickness, alpha in spec.strands:
        ox, oy = vx * offset * dpi, vy * offset * dpi
        draw.line([(ax + ox, ay + oy), (bx + ox, by + oy)],
                  fill=spec.color + (alpha,), width=max(1, int(round(thickness * dpi))))

    amplitude = 0.0
    if spec.wave:
        low, high = spec.wave_count
        count = int(max(low, min(high, round(span / (spec.wave_spacing * dpi)))))
        if phases is None or len(phases) != count:
            # 同一位置每次激活相位一致，避免掉帧时整条浪变成噪声
            phases = wave_phases(count, seed=int(abs(ax) * 31 + abs(ay) * 17) + count)
        amp_min, amp_max, amp_ratio = spec.wave_amplitude
        amplitude = max(amp_min, min(amp_max, span * amp_ratio)) * dpi
        cube = max(1.2, spec.wave_cube * dpi)
        for i in range(count):
            t = (i + 0.5) / count
            fade = min(1.0, t / 0.15, (1.0 - t) / 0.15)
            if fade <= 0.02:
                continue
            offset = amplitude * math.sin(clock * math.tau * spec.wave_freq + phases[i])
            px = ax + (bx - ax) * t + vx * offset
            py = ay + (by - ay) * t + vy * offset
            draw.polygon([
                (px + ux * cube + vx * cube, py + uy * cube + vy * cube),
                (px + ux * cube - vx * cube, py + uy * cube - vy * cube),
                (px - ux * cube - vx * cube, py - uy * cube - vy * cube),
                (px - ux * cube + vx * cube, py - uy * cube + vy * cube),
            ], fill=spec.color + (int(255 * fade),))

    canvas.alpha_composite(layer)
    pad = amplitude + 8 * dpi
    return (int(min(ax, bx) - pad), int(min(ay, by) - pad),
            int(max(ax, bx) + pad), int(max(ay, by) + pad))


# ---------------- 弧栈 ----------------


def draw_stack(canvas, cx, cy, outward_deg, layers, dpi, clock, font=None,
               span_deg=96.0, base_radius=0.0, reveal=1.0):
    """按顺序画多层同心弧；reveal(0..1) 控制由内向外铺开。

    layers: ArcLayer 列表，半径由调用方给出（绝对半径，设备无关像素）。
    font:   (size) -> ImageFont，用于标签；None 时不画文字。
    """
    if not layers:
        return None
    ordered = sorted(layers, key=lambda item: item.radius)
    top = ordered[-1].radius
    span_h = max(1.0, top - base_radius)
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer, "RGBA")

    for item in ordered:
        if (item.radius - base_radius) > span_h * reveal + 1e-6:
            continue
        half = (item.span_deg if item.span_deg is not None else span_deg) / 2.0
        start = outward_deg - half
        end = outward_deg + half
        if item.kind == "arc":
            _arc(draw, cx, cy, item.radius, start, end, item.color, item.thickness * dpi)
        elif item.kind == "gauge":
            _arc(draw, cx, cy, item.radius, start, start + (end - start) * _eval(item, clock),
                 item.color, item.thickness * dpi)
        elif item.kind == "progress":
            track = item.data.get("track", (255, 255, 255, 40))
            _arc(draw, cx, cy, item.radius, start, end, track,
                 item.data.get("track_thickness", item.thickness) * dpi)
            ratio = _eval(item, clock)
            fill_end = start + (end - start) * ratio
            _arc(draw, cx, cy, item.radius, start, fill_end, item.color,
                 item.thickness * dpi)
            for node_ratio, node_label in item.data.get("nodes", ()):
                node_angle = start + (end - start) * node_ratio
                nx, ny = polar(cx, cy, item.radius, node_angle)
                dot = item.data.get("node_radius", 2.6) * dpi
                draw.ellipse([nx - dot, ny - dot, nx + dot, ny + dot],
                             fill=item.data.get("node_color", (255, 255, 255, 232)))
                if node_label and font is not None:
                    node_size = item.data.get("node_label_size", 6.5) * dpi
                    draw.text((nx, ny + 9 * dpi), node_label,
                              font=font(node_size),
                              fill=item.data.get("node_label_color", (226, 234, 255, 226)),
                              anchor="mm")
            if item.data.get("arrow", False):
                hx, hy = polar(cx, cy, item.radius, fill_end)
                tangent = math.radians(fill_end + 90.0)
                size = item.data.get("arrow_size", 4.2) * dpi
                draw.polygon([
                    (hx + math.cos(tangent) * size, hy + math.sin(tangent) * size),
                    (hx + math.cos(tangent + 2.4) * size * 0.9,
                     hy + math.sin(tangent + 2.4) * size * 0.9),
                    (hx + math.cos(tangent - 2.4) * size * 0.9,
                     hy + math.sin(tangent - 2.4) * size * 0.9),
                ], fill=item.color)
        elif item.kind == "custom" and item.draw is not None:
            item.draw(draw, {
                "cx": cx, "cy": cy, "radius": item.radius,
                "start": start, "end": end, "half": half,
                "outward": outward_deg, "dpi": dpi, "clock": clock,
                "layer": item, "polar": polar,
            })

        if item.label and font is not None:
            label_angle = (item.label_angle if item.label_angle is not None
                           else outward_deg + half + 6.0)
            lx, ly = polar(cx, cy, item.radius + item.label_offset * dpi, label_angle)
            draw.text((lx, ly), item.label, font=font(item.label_size * dpi),
                      fill=item.color, anchor=item.label_anchor)

    canvas.alpha_composite(layer)
    pad = span_h + 18 * dpi
    return (int(cx - pad), int(cy - pad), int(cx + pad), int(cy + pad))
