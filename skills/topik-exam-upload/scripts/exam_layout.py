"""The TOPIK format: which numbers each part has, and the runs of numbers
that are one question type ("dạng câu"), with the points of each question.
Copied from topik-api src/config/topik.ts (TOPIK_SECTIONS, TOPIK_PATTERNS):
change one, change the other. Standard library only."""

from __future__ import annotations

AREA = {"listening": "듣기", "writing": "쓰기", "reading": "읽기"}
SKILL = {v: k for k, v in AREA.items()}

# skill: (first number, last number), in the order of the exam.
SECTIONS = {
    "topik_1": {"listening": (1, 30), "reading": (31, 70)},
    "topik_2": {"listening": (1, 50), "writing": (51, 54), "reading": (1, 50)},
}
SECTION_POINTS = 100


def _runs(*rows: tuple) -> list[tuple[int, int, list[int]]]:
    return [(a, b, p if isinstance(p, list) else [p] * (b - a + 1)) for a, b, p in rows]


def _pairs(first: int, last: int) -> list[tuple[int, int, int]]:
    return [(n, n + 1, 2) for n in range(first, last, 2)]


# (from, to, points of each question)
PATTERNS = {
    "topik_1": {
        "listening": _runs((1, 4, [4, 4, 3, 3]), (5, 6, [4, 3]), (7, 10, [3, 3, 3, 4]),
                           (11, 14, [3, 3, 4, 3]), (15, 16, 4), (17, 21, 3), (22, 24, 3),
                           (25, 26, [3, 4]), (27, 28, [3, 4]), (29, 30, [3, 4])),
        "reading": _runs((31, 33, 2), (34, 39, [2, 2, 2, 3, 3, 2]), (40, 42, 3),
                         (43, 45, [3, 2, 3]), (46, 48, [3, 3, 2]), (49, 50, 2), (51, 52, [3, 2]),
                         (53, 54, [2, 3]), (55, 56, [2, 3]), (57, 58, [3, 2]), (59, 60, [2, 3]),
                         (61, 62, 2), (63, 64, [2, 3]), (65, 66, [2, 3]), (67, 68, 3), (69, 70, 3)),
    },
    "topik_2": {
        "listening": _runs((1, 3, 2), (4, 8, 2), (9, 12, 2), (13, 16, 2), (17, 20, 2),
                           *_pairs(21, 50)),
        "writing": _runs((51, 51, 10), (52, 52, 10), (53, 53, 30), (54, 54, 50)),
        "reading": _runs((1, 2, 2), (3, 4, 2), (5, 8, 2), (9, 12, 2), (13, 15, 2), (16, 18, 2),
                         *_pairs(19, 24), (25, 27, 2), (28, 31, 2), (32, 34, 2), (35, 38, 2),
                         (39, 41, 2), *_pairs(42, 47), (48, 50, 2)),
    },
}


def numbers(exam_type: str, skill: str) -> range:
    first, last = SECTIONS[exam_type][skill]
    return range(first, last + 1)


def default_points(exam_type: str, skill: str, number: int) -> int:
    return next(points[number - a] for a, b, points in PATTERNS[exam_type][skill]
                if a <= number <= b)


def pattern_key(exam_type: str, skill: str, first: int, last: int) -> str:
    """As the server names a type: counted from 1 inside its part."""
    start = SECTIONS[exam_type][skill][0] - 1
    return f"{exam_type}.{skill}.{first - start}-{last - start}"


def key_numbers(key: str) -> tuple[str, set[int]]:
    """(skill, official numbers) of a pattern key of the server."""
    exam_type, skill, run = key.split(".")
    first, last = (int(n) for n in run.split("-"))
    start = SECTIONS[exam_type][skill][0] - 1
    return skill, set(range(first + start, last + start + 1))


def spans(found: list[int]) -> str:
    """"1-3, 7" for [1, 2, 3, 7]."""
    runs: list[list[int]] = []
    for n in sorted(set(found)):
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    return ", ".join(f"{a}-{b}" if a != b else str(a) for a, b in runs)
