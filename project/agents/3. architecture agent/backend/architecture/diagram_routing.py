"""Deterministic orthogonal routing for measured AWS diagram geometry."""

from dataclasses import dataclass
from heapq import heappop, heappush
from itertools import combinations, count, pairwise

GRID = 16
CLEARANCE = 7
STEP = ((-GRID, 0), (GRID, 0), (0, -GRID), (0, GRID))
BLOCKED = 3

Point = tuple[int, int]
Box = tuple[int, int, int, int]
Segment = tuple[Point, Point]


@dataclass(frozen=True)
class Port:
    anchor: Point
    outside: Point
    direction: int
    offset: int


@dataclass(frozen=True)
class Route:
    link: dict
    points: tuple[Point, ...]


class RoutingError(ValueError):
    pass


def _inflate(box, by):
    x1, y1, x2, y2 = box
    return x1 - by, y1 - by, x2 + by, y2 + by


def _axis(direction):
    return 1 if direction < 2 else 2


def _length(a, b):
    return abs(a[0] - b[0]) + abs(a[1] - b[1])


def _overlaps(a, b):
    return max(min(a), min(b)) <= min(max(a), max(b))


def _hits(segment, box):
    (ax, ay), (bx, by) = segment
    x1, y1, x2, y2 = box
    return _overlaps((ax, bx), (x1, x2)) and _overlaps((ay, by), (y1, y2))


def _grid(low, high):
    return range(-(-low // GRID) * GRID, high + 1, GRID)


def _ports(box, icon):
    x1, y1, x2, y2 = icon
    left, top, right, bottom = _inflate(box, CLEARANCE)
    cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
    spread = GRID * 3 if max(x2 - x1, y2 - y1) > 64 else GRID
    for y in _grid(max(y1 + 10, cy - spread), min(y2 - 10, cy + spread)):
        yield Port((x1, y), (((left - 1) // GRID) * GRID, y), 0, abs(y - cy))
        yield Port((x2, y), (((right // GRID) + 1) * GRID, y), 1, abs(y - cy))
    for x in _grid(max(x1 + 10, cx - spread), min(x2 - 10, cx + spread)):
        yield Port((x, y1), (x, ((top - 1) // GRID) * GRID), 2, abs(x - cx))
        # A south-facing connection leaves below the title to preserve legibility.
        yield Port((x, box[3]), (x, ((bottom // GRID) + 1) * GRID), 3, abs(x - cx))


def _segments(points):
    return tuple(pairwise(points))


def _compact(points):
    result = []
    for point in points:
        if len(result) > 1 and any(
            result[-2][axis] == result[-1][axis] == point[axis] for axis in (0, 1)
        ):
            result[-1] = point
        else:
            result.append(point)
    return tuple(result)


def _path(starts, targets, walls, occupied, size):
    goals = {port.outside: port for port in targets}
    best, parents, origins = {}, {}, {}
    queue = []
    order = count()

    def enqueue(state, distance, prior):
        if distance >= best.get(state, float("inf")):
            return
        best[state], parents[state] = distance, prior
        remaining = min(_length(state[0], point) for point in goals)
        heappush(queue, (distance + remaining, distance, next(order), state))

    for port in starts:
        state = port.outside, port.direction
        origins[state] = port
        enqueue(state, _length(port.outside, port.anchor) + port.offset, None)

    while queue:
        _, distance, _, state = heappop(queue)
        if distance != best[state]:
            continue
        point, direction = state
        target = goals.get(point)
        if target and direction == target.direction ^ 1:
            points = [target.anchor, point]
            while parents[state] is not None:
                state = parents[state]
                points.append(state[0])
            points.append(origins[state].anchor)
            return tuple(reversed(points))
        for next_dir, (dx, dy) in enumerate(STEP):
            if next_dir == direction ^ 1 or (
                point in occupied and next_dir != direction
            ):
                continue
            neighbor = point[0] + dx, point[1] + dy
            if not all(
                GRID <= value < extent - GRID for value, extent in zip(neighbor, size)
            ):
                continue
            usage = occupied.get(neighbor, 0)
            axis = _axis(next_dir)
            if walls.get(min(point, neighbor), 0) & axis or usage & axis:
                continue
            turn = 28 if next_dir != direction else 0
            crossing = 112 if usage else 0
            enqueue((neighbor, next_dir), distance + GRID + turn + crossing, state)
    return None


def _reserve(points, occupied):
    interior = points[1:-1]
    for first, point, last in zip(points, interior, points[2:]):
        if first[0] == point[0] == last[0]:
            axis = 2
        elif first[1] == point[1] == last[1]:
            axis = 1
        else:
            axis = BLOCKED
        if point in (interior[0], interior[-1]):
            axis = BLOCKED
        occupied[point] = occupied.get(point, 0) | axis


def crossing_point(first, second):
    (ax, ay), (bx, by) = first
    (cx, cy), (dx, dy) = second
    if (
        ax == bx
        and cy == dy
        and min(cx, dx) <= ax <= max(cx, dx)
        and min(ay, by) <= cy <= max(ay, by)
    ):
        return ax, cy
    if (
        ay == by
        and cx == dx
        and min(ax, bx) <= cx <= max(ax, bx)
        and min(cy, dy) <= ay <= max(cy, dy)
    ):
        return cx, ay
    return None


def validate_routes(routes, boxes):
    for route in routes:
        segments = _segments(route.points)
        for index, segment in enumerate(segments):
            for name, box in boxes.items():
                endpoint = (index == 0 and name == route.link["Source"]) or (
                    index == len(segments) - 1 and name == route.link["Target"]
                )
                if not endpoint and _hits(segment, _inflate(box, CLEARANCE)):
                    raise RoutingError("Una línea pasa por un recurso o su etiqueta.")
    for first, second in combinations(routes, 2):
        for a in _segments(first.points):
            for b in _segments(second.points):
                for axis in (0, 1):
                    if a[0][axis] == a[1][axis] and b[0][axis] == b[1][axis]:
                        if abs(a[0][axis] - b[0][axis]) < GRID and _overlaps(
                            (a[0][1 - axis], a[1][1 - axis]),
                            (b[0][1 - axis], b[1][1 - axis]),
                        ):
                            raise RoutingError(
                                "Dos líneas no tienen separación suficiente."
                            )
                cross = crossing_point(a, b)
                if cross and min(_length(cross, end) for end in (*a, *b)) < CLEARANCE:
                    raise RoutingError(
                        "Dos líneas se cruzan demasiado cerca de una esquina."
                    )


def route_links(links, boxes, icons, size):
    walls = {}
    for box in boxes.values():
        x1, y1, x2, y2 = _inflate(box, CLEARANCE)
        for x in _grid(x1 - GRID, x2):
            for y in _grid(y1, y2):
                walls[x, y] = walls.get((x, y), 0) | 1
        for x in _grid(x1, x2):
            for y in _grid(y1 - GRID, y2):
                walls[x, y] = walls.get((x, y), 0) | 2
    available = {
        node: [
            port
            for port in _ports(boxes[node], icon)
            if not any(
                _hits((port.outside, port.outside), _inflate(box, CLEARANCE))
                for box in boxes.values()
            )
            and all(
                GRID <= value < extent - GRID
                for value, extent in zip(port.outside, size)
            )
            and not any(
                _hits((port.anchor, port.outside), _inflate(box, CLEARANCE))
                for name, box in boxes.items()
                if name != node
            )
        ]
        for node, icon in icons.items()
    }

    def draw_in_order(ordered):
        occupied, routes = {}, []
        for link in ordered:
            starts, targets = (
                [port for port in available[link[end]] if port.outside not in occupied]
                for end in ("Source", "Target")
            )
            points = (
                _path(starts, targets, walls, occupied, size)
                if starts and targets
                else None
            )
            if points is None:
                raise RoutingError(
                    f"No hay una ruta despejada de {link['Source']} a {link['Target']}."
                )
            _reserve(points, occupied)
            routes.append(Route(link, _compact(points)))
        validate_routes(routes, boxes)
        return routes

    ordered = sorted(
        links,
        key=lambda link: (
            _length(icons[link["Source"]][:2], icons[link["Target"]][:2]),
            link["Source"],
            link["Target"],
        ),
    )
    try:
        return draw_in_order(ordered)
    except RoutingError:
        return draw_in_order(reversed(ordered))
