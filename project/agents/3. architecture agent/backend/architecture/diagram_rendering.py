"""Measure awsdac resource positions and draw only validated connections."""

from copy import deepcopy
from io import BytesIO
from itertools import pairwise
from struct import iter_unpack

import yaml
from PIL import Image, ImageColor, ImageDraw, ImageFont

from app.architecture.diagram_layout import CLOUD
from app.architecture.diagram_routing import RoutingError, crossing_point, route_links
from app.core.config import BACKEND_DIR

LINE_WIDTH = 3
CROSSING_GAP = 5
LABEL_FONT = BACKEND_DIR / "app/integrations/insumos_assets/fonts/Lato-Regular.ttf"


def _marked_document(diagram, endpoints, directory):
    colors = {}
    for index, (name, resource) in enumerate(diagram["Resources"].items(), start=1):
        if resource.get("Preset") == "Empty":
            continue
        if resource.get("Title"):
            color = (17, 211, index)
            resource["TitleFillColor"] = f"rgba(17,211,{index},255)"
            colors[color] = (name, "title")
        if resource.get("Children"):
            if name in endpoints:
                color = (29, 173, index)
                resource["BorderColor"] = f"rgba(29,173,{index},255)"
                colors[color] = (name, "group")
        if name == CLOUD or not resource.get("Children"):
            color = (23, 193, index)
            icon = directory / f"resource-{index}.png"
            Image.new("RGB", (64, 64), color).save(icon)
            resource["Icon"] = str(icon)
            colors[color] = (name, "icon")
    return colors


def _measure(image, colors):
    width, height = image.size
    bounds = {color: [width, height, 0, 0] for color in colors}
    for index, color in enumerate(iter_unpack("BBB", image.tobytes())):
        box = bounds.get(color)
        if box is not None:
            x, y = index % width, index // width
            box[0], box[1] = min(box[0], x), min(box[1], y)
            box[2], box[3] = max(box[2], x + 1), max(box[3], y + 1)
    return {
        colors[color]: tuple(box)
        for color, box in bounds.items()
        if box[2] > box[0] and box[3] > box[1]
    }


def _geometry(measured, endpoints):
    boxes, icons = {}, {}
    for (name, kind), box in measured.items():
        if kind == "title":
            continue
        if kind == "group":
            boxes[name] = icons[name] = box
            continue
        icons[name] = box
        title = measured.get((name, "title"), box)
        boxes[name] = (
            min(box[0], title[0]),
            min(box[1], title[1]),
            max(box[2], title[2]),
            max(box[3], title[3]),
        )
    for (name, kind), box in measured.items():
        if kind == "title" and name not in boxes:
            boxes[name] = box
    # Group endpoints subsume their contents. Keep other headings as obstacles.
    groups = [box for (name, kind), box in measured.items() if kind == "group"]
    for name, box in tuple(boxes.items()):
        if name not in endpoints and any(
            group[0] <= box[0]
            and group[1] <= box[1]
            and box[2] <= group[2]
            and box[3] <= group[3]
            for group in groups
        ):
            del boxes[name]
    if endpoints - icons.keys():
        raise ValueError("No se pudo medir un recurso conectado en el diagrama AWS.")
    return boxes, {name: icons[name] for name in endpoints}


def _draw_segment(draw, segment, breaks, color, dashed):
    start, end = segment
    axis = 1 if start[0] == end[0] else 0
    position = sorted((start[axis], end[axis]))
    gaps = sorted(point[axis] for point in breaks)
    intervals = zip(
        [position[0], *(gap + CROSSING_GAP for gap in gaps)],
        [*(gap - CROSSING_GAP for gap in gaps), position[1]],
    )
    for left, right in intervals:
        spans = (
            ((point, min(point + 7, right)) for point in range(left, right, 12))
            if dashed
            else [(left, right)]
        )
        for first, last in spans:
            if last < first:
                continue
            points = (
                ((start[0], first), (start[0], last))
                if axis
                else ((first, start[1]), (last, start[1]))
            )
            draw.line(points, fill=color, width=LINE_WIDTH)


def _draw_arrow(draw, tip, previous, color):
    dx, dy = previous[0] - tip[0], previous[1] - tip[1]
    length = abs(dx) + abs(dy)
    if not length:
        return
    x, y = dx // length, dy // length
    left = tip[0] + 10 * x - 5 * y, tip[1] + 10 * y + 5 * x
    right = tip[0] + 10 * x + 5 * y, tip[1] + 10 * y - 5 * x
    draw.line((left, tip, right), fill=color, width=LINE_WIDTH, joint="curve")


def _draw_labels(draw, routes, obstacles):
    font = ImageFont.truetype(str(LABEL_FONT), size=19)
    line_boxes = [
        (
            min(a[0], b[0]) - 4,
            min(a[1], b[1]) - 4,
            max(a[0], b[0]) + 4,
            max(a[1], b[1]) + 4,
        )
        for route in routes
        for a, b in pairwise(route.points)
    ]
    blocked = [*obstacles, *line_boxes]
    for route in routes:
        title = route.link.get("Labels", {}).get("AutoRight", {}).get("Title")
        if not title:
            continue
        horizontal = sorted(
            ((a, b) for a, b in pairwise(route.points) if a[1] == b[1]),
            key=lambda segment: -abs(segment[0][0] - segment[1][0]),
        )
        for a, b in horizontal:
            x, y = (a[0] + b[0]) // 2, a[1] - 8
            box = draw.textbbox((x, y), title, font=font, anchor="mb")
            if abs(a[0] - b[0]) < box[2] - box[0] + 20:
                continue
            if any(
                box[0] <= bx2 and bx1 <= box[2] and box[1] <= by2 and by1 <= box[3]
                for bx1, by1, bx2, by2 in blocked
            ):
                continue
            draw.text((x, y), title, fill="#344b61", font=font, anchor="mb")
            blocked.append(box)
            break


def _add_routing_space(diagram):
    resources = diagram["Resources"]
    cloud = resources[CLOUD]
    for name in [*cloud["Children"], CLOUD]:
        children = resources[name]["Children"]
        spaced = children[:1]
        for index, child in enumerate(children[1:], start=1):
            spacer = f"{name}RoutingSpace{index}"
            resources[spacer] = {"Type": "AWS::Diagram::Resource", "Preset": "Empty"}
            spaced.extend((spacer, child))
        resources[name]["Children"] = spaced


def render_routed_diagram(renderer, diagram, root):
    try:
        return _render_layout(renderer, deepcopy(diagram), root)
    except RoutingError:
        _add_routing_space(diagram)
        return _render_layout(renderer, diagram, root)


def _render_layout(renderer, diagram, root):
    links = diagram["Links"]
    endpoints = {link[role] for link in links for role in ("Source", "Target")}
    diagram["Links"] = []

    def rasterize(name):
        source = root / f"{name}.yaml"
        output = root / f"{name}.png"
        source.write_text(
            yaml.safe_dump({"Diagram": diagram}, sort_keys=False, allow_unicode=True),
            encoding="utf-8",
        )
        renderer.render(source, output)
        with Image.open(output) as image:
            return image.convert("RGB")

    base = rasterize("resources")
    colors = _marked_document(diagram, endpoints, root)
    marked = rasterize("geometry")
    if base.size != marked.size:
        raise ValueError(
            "La medición de AWS Diagram as Code no coincide con el lienzo."
        )
    measured = _measure(marked, colors)
    if set(colors.values()) - measured.keys():
        raise ValueError(
            "No se pudieron medir todos los iconos y títulos del diagrama."
        )
    boxes, icons = _geometry(measured, endpoints)
    routes = route_links(links, boxes, icons, base.size)
    draw = ImageDraw.Draw(base)
    drawn_segments = []
    for route in routes:
        color = ImageColor.getrgb(route.link["LineColor"])[:3]
        segments = tuple(pairwise(route.points))
        for segment in segments:
            breaks = {
                point
                for old in drawn_segments
                if (point := crossing_point(old, segment)) is not None
            }
            _draw_segment(
                draw, segment, breaks, color, route.link.get("LineStyle") == "dashed"
            )
        _draw_arrow(draw, route.points[-1], route.points[-2], color)
        if "SourceArrowHead" in route.link:
            _draw_arrow(draw, route.points[0], route.points[1], color)
        drawn_segments.extend(segments)
    _draw_labels(
        draw, routes, (box for (_, kind), box in measured.items() if kind != "group")
    )
    out = BytesIO()
    base.save(out, format="PNG")
    return out.getvalue()
