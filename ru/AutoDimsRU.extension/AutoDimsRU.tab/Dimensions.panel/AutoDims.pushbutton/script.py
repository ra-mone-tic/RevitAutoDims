# -*- coding: utf-8 -*-
# Основа: DimensionAuto, Aleksandr Iamkovoi (MIT) - https://github.com/aiamkovoi/DimensionAuto
__title__ = u"Размеры\nГОСТ"
__doc__ = u"""Автоматическая простановка размеров на плане по ГОСТ 2.307-2011 (строительные правила).

Размеры строятся ЦЕПОЧКАМИ, как их ставит человек:
  * на каждую сторону всего выбранного — одна сквозная цепочка: грани всех элементов, до которых с этой стороны нет
    препятствий, и оси, проходящие сквозь короткие элементы;
  * спрятанные за соседями элементы и стены с проёмами получают локальные цепочки (в том числе сквозные — по телу стен);
  * здания (группы близких стен) — цепочки по контуру группы, если их ещё нет в сквозных;
  * цепочка осей идёт под пузырьками; вспомогательные оси без пузырька в размерах не участвуют;
  * отступы считаются в мм бумаги (контур -> 1-й ряд не менее 10 мм, между рядами не менее 7 мм) и умножаются на масштаб вида;
  * числа малых размеров выносятся на выноски в шахматном порядке и не налезают на соседние числа, линии, оси и элементы.

Тип размера настраивается в Revit (скрипт его только проверяет): засечка 45° вместо стрелки, выпуск размерной линии
за выносные 1-3 мм, выпуск выносных 1-5 мм, высота цифр 2,5-3,5 мм, число над линией, единицы — мм без обозначения.

Как пользоваться:
1. Откройте ПЛАН и выберите ТИП РАЗМЕРА с засечками 45° (см. DIM_TYPE_NAME ниже).
2. Выделите заранее (или рамкой после запуска) оси, стены и колонны/пилоны. Enter.
   Откроется окно параметров: тип размера, что строить, расстояния. Значения по умолчанию подходят для большинства планов.
3. Весь результат — один шаг отмены (Ctrl+Z). При повторном запуске точно такие же размеры не дублируются,
   стоящие на виде размеры считаются препятствиями.
"""

import math

try:
    import clr
    IN_REVIT = True
except ImportError:          # запуск вне Revit (автотесты планировщика)
    IN_REVIT = False

FT_MM = 304.8                # футов -> мм

# =====================================================================
#  НАСТРОЙКИ  (можно менять)
# =====================================================================

# Тип линейного размера. Он ДОЛЖЕН быть настроен под ГОСТ: засечка 45 градусов, выпуск размерной линии
# за выносные 1-3 мм, выпуск выносных 1-5 мм, высота текста 3,5 мм, текст над линией.
# Пусто = тип размера по умолчанию в проекте.
DIM_TYPE_NAME = u""

# Расстояния в ММ БУМАГИ (в модели умножаются на масштаб вида). Минимумы ГОСТ 2.307 п.3.6 зашиты в коде.
FIRST_ROW_MM = 10.0          # контур -> первая размерная линия (ГОСТ: не менее 10)
ROW_STEP_MM = 8.0            # между параллельными размерными линиями (ГОСТ: не менее 7)

# Группировка (в ММ МОДЕЛИ, если не сказано «бумаги»)
CLUSTER_GAP_MM = 2000.0      # элементы ближе этого зазора — одна группа (здание): у неё свои цепочки по контуру
EXPOSE_MAX_MM = 4000.0       # сквозная цепочка стороны берёт элемент, если до цепочки нет препятствий и выносная линия не длиннее
MERGE_GAP_MM = 2500.0        # локальные цепочки соседних групп на ОДНОЙ линии склеиваются, если разрыв не больше
MERGE_LINE_TOL_MM = 2.0      # «на одной линии»: допуск по расстоянию от контура, мм БУМАГИ
SNAP_TOL_MM = 6.0            # выравнивать соседние цепочки на одной стороне, если линии ближе (мм БУМАГИ)
FACADE_TOL_MM = 400.0        # элемент «выходит на сторону» группы, если отстоит от её границы не более
BINDING_MAX_MM = 1500.0      # привязка к ближайшей оси СНАРУЖИ диапазона: не дальше
BINDING_FALLBACK_MM = 10000.0  # если рядом осей нет: привязаться к ближайшей, не дальше
COINCIDE_TOL_MM = 3.0        # координаты ближе этого считаются одной (ось приоритетнее грани)
AXIS_SPLIT_MAX_MM = 2500.0   # ось, проходящая сквозь элемент короче этого (пилон, уголок), включается в цепочку: Э-О-Э
AXIS_NEAR_MM = 300.0         # ось рядом с гранью (не сквозь элемент) тоже включается: «20», «50» и т.п.

# Что строить
GLOBAL_CHAINS = True         # сквозные цепочки по сторонам всего выбранного (как делает человек); False — только по группам
GRID_BUBBLE_ONLY = True      # в размерах участвуют только оси с видимым пузырьком на этом виде (вспомогательные — нет)
GRID_CHAIN = True            # цепочка «ось-ось» самым внешним рядом
GRID_OVERALL = True          # общий габарит между крайними осями (если осей >= 3)
GRID_SIDE_U = u"top"         # где цепочка вертикальных осей, если по пузырькам не определить: top | bottom
GRID_SIDE_V = u"left"        # где цепочка горизонтальных осей, если по пузырькам не определить: left | right
GROUP_OVERALL = False        # общий габарит по цепочке элементов (ГОСТ допускает; по умолчанию — минимум размеров)
DIM_INTERIOR = True          # элементы, чьи грани не попали ни в одну цепочку, — отдельные локальные размеры
ALIGN_CHAINS = True          # выравнивать соседние цепочки на одной стороне по одной линии
BOTH_SIDES = False           # True — цепочку ставить на обе противоположные стороны, даже если они одинаковые
FORCE_BLOCKED = False        # True — если места нет, всё равно ставить цепочку (поверх элементов); False — пропустить и сообщить

# Что брать из модели
INCLUDE_CATEGORIES = [u"OST_Walls", u"OST_StructuralColumns", u"OST_Columns"]   # можно добавить u"OST_StructuralFoundation", u"OST_GenericModel"
GRID_EXCLUDE_REGEX = u""     # имена осей, которые не учитывать (регулярное выражение), напр. u"/" — оси вида «4/1»; пусто — не использовать
INTERMEDIATE_FACES = True    # у семейств (пилоны, уголки) брать и промежуточные грани — внутренний угол Г-образного элемента и т.п.
WALL_INTER_FACES = True      # у стен с проёмами брать и торцы проёмов (внутренние грани), размеры идут по проёмам
INTER_MIN_MM = 50.0          # промежуточная грань не ближе этого к крайним
INTER_MAX_PER_AXIS = 3       # не больше столько промежуточных граней на ось (иначе сложные семейства дают шум)
MIN_ELEMENT_MM = 50.0        # элементы тоньше этого пропускаются (мусор)
RECOVER_FACE_TOL_MM = 150.0  # недостающую торцевую грань стены (срезана соединением) берём у соседа, если его грань не дальше
BUBBLE_END0_IS_P0 = False    # конец оси DatumEnds.End0 совпадает с GetEndPoint(0)? В реальных видах бывает наоборот
                             # (проверено на ваших планах): если цепочка осей оказывается НЕ там, где пузырьки, — переключите

# Тексты (если не удалось прочитать из типа размера)
TEXT_HEIGHT_MM = 3.5         # высота цифр на бумаге
DIGIT_WIDTH_RATIO = 0.58     # ширина цифры / высота цифры при коэффициенте ширины 1,0 (шрифт ГОСТ тип А)
SHIFT_MAX_MM = 16.0         # максимальный сдвиг числа вдоль линии на выноске, мм бумаги
CAND_MAX = 300
CORRIDOR_MIN_MM = 1700.0      # локальной цепочке нужен свободный проход наружу не меньше этого (два этажа выносок), иначе пробуем другую сторону
THROUGH_THIN_MM = 600.0     # сквозная цепочка идёт через элементы не толще этого (стены поперёк линии)
GROUP_NEAR_MM = 600.0       # не поместившиеся элементы ближе этого расстояния ставятся одной общей цепочкой
LEADER_LEVELS_MAX = 3        # максимум «этажей» выносок для малых размеров

# Служебное
AVOID_GRID_TEXT = True       # числа размеров не должны лежать на линиях осей (раскладка сдвигает их или выносит на выноску)
GRID_CLEAR_MM = 0.5          # мм бумаги: зазор между числом и линией оси




# =====================================================================
#  ПАРАМЕТРЫ В ОКНЕ ЗАПУСКА (какие настройки показываются и в каких пределах; значения по умолчанию — из настроек выше)
# =====================================================================

# (имя настройки, заголовок, пометка «на что влияет»)
UI_CHECKS = [
    ("GLOBAL_CHAINS", u"Сквозные цепочки по сторонам",
     u"Одна общая цепочка размеров на каждую сторону всего выбранного. Выключите, если нужны только цепочки по отдельным зданиям."),
    ("GRID_CHAIN", u"Цепочка между осями",
     u"Размеры между соседними осями — самый внешний ряд, под пузырьками."),
    ("GRID_OVERALL", u"Общий габарит между крайними осями",
     u"Один размер от первой до последней оси (если осей три и больше)."),
    ("GRID_BUBBLE_ONLY", u"Только оси с пузырьком на этом виде",
     u"Вспомогательные линии без пузырька в размерах не участвуют."),
    ("DIM_INTERIOR", u"Локальные размеры у скрытых элементов",
     u"Колонны, стены и пилоны, которых нет в общих цепочках, получают свои короткие цепочки (в том числе по телу стен)."),
    ("WALL_INTER_FACES", u"Размеры по проёмам в стенах",
     u"Ширина проёмов и простенков (по торцам проёмов). Выключите, если проёмы размечать не нужно."),
    ("AVOID_GRID_TEXT", u"Числа не ложатся на линии осей",
     u"Мелкие числа сдвигаются или выносятся, чтобы не пересекать оси. Выключение даёт меньше выносок, но числа могут лежать на осях."),
    ("GROUP_OVERALL", u"Общий габарит над каждой цепочкой элементов",
     u"Добавляет суммарный размер над цепочкой. По умолчанию выключено — ради минимума размеров."),
    ("BOTH_SIDES", u"Дублировать одинаковые цепочки на противоположной стороне",
     u"Если цепочки с двух сторон одинаковые, ставятся обе. По умолчанию — только одна."),
]

# (имя настройки, заголовок, пометка, минимум, максимум, единица, целое число?)
UI_NUMBERS = [
    ("FIRST_ROW_MM", u"Отступ от контура до первой линии",
     u"Расстояние от здания до первой размерной линии. Рекомендуется 10-15; меньше 10 нельзя (ГОСТ). "
     u"Больше - свободнее вокруг плана, но размеры дальше от него.",
     10, 30, u"мм на бумаге", False),
    ("ROW_STEP_MM", u"Шаг между размерными линиями",
     u"Расстояние между параллельными размерными линиями. Рекомендуется 8-12; меньше 7 нельзя (ГОСТ). "
     u"Больше - просторнее, но выше полоса размеров.",
     7, 20, u"мм на бумаге", False),
    ("LEADER_LEVELS_MAX", u"Ярусы выносок для мелких чисел",
     u"Сколько ярусов выносок можно использовать для малых размеров. Рекомендуется 2-4. "
     u"Больше - меньше наложений, но шире полоса вокруг размера.",
     1, 6, u"шт.", True),
    ("CLUSTER_GAP_MM", u"Зазор, в пределах которого стены считаются одним зданием",
     u"Рекомендуется 1000-4000. Меньше - больше отдельных групп и цепочек; больше - крупные общие цепочки.",
     200, 10000, u"мм модели", False),
    ("EXPOSE_MAX_MM", u"Предельная длина выносных линий до дальних элементов",
     u"Рекомендуется 3000-6000. Больше - в сквозную цепочку попадает больше граней, но выносные линии длиннее; "
     u"меньше - дальние элементы получают локальные цепочки.",
     1000, 15000, u"мм модели", False),
]


def apply_ui_settings(values):
    """values: {имя настройки: значение} -> модульные настройки (до построения Params). Неизвестные и недопустимые
    значения игнорируются."""
    g = globals()
    checks = set(item[0] for item in UI_CHECKS)
    numbers = dict((item[0], item) for item in UI_NUMBERS)
    for name, val in values.items():
        if name in checks:
            g[name] = bool(val)
        elif name in numbers:
            (_n, _t, _h, lo, hi, _u, is_int) = numbers[name]
            try:
                v = float(val)
            except (TypeError, ValueError):
                continue
            if lo <= v <= hi:
                g[name] = int(round(v)) if is_int else v


# =====================================================================
#  ПЛАНИРОВЩИК  (чистый Python — не использует Revit API)
#  Все координаты — в локальной системе (u, v), мм модели.
#  u — вправо, v — вверх; система повёрнута по основному направлению осей.
# =====================================================================

SIDE_OUT = {'top': 1, 'right': 1, 'bottom': -1, 'left': -1}      # направление «наружу» по перпендикуляру
SIDE_AXIS = {'top': 'u', 'bottom': 'u', 'right': 'v', 'left': 'v'}  # вдоль какой оси измеряется цепочка
SIDE_RU = {'top': u"верх", 'bottom': u"низ", 'right': u"право", 'left': u"лево"}
AXES = (('u', ('top', 'bottom')), ('v', ('right', 'left')))
T0 = 0.8                     # мм бумаги: зазор между размерной линией и числом (уровень 0)


class Params(object):
    """Параметры планировщика. *_paper — мм на бумаге, остальное — мм модели."""

    def __init__(self, scale=100.0):
        self.scale = float(scale) if scale and scale > 0 else 100.0
        self.text_h_paper = float(TEXT_HEIGHT_MM)
        self.digit_ratio = float(DIGIT_WIDTH_RATIO)
        self.width_factor = 1.0
        self.first_row_paper = max(float(FIRST_ROW_MM), 10.0)   # ГОСТ 2.307 п.3.6
        self.row_step_paper = max(float(ROW_STEP_MM), 7.0)      # ГОСТ 2.307 п.3.6
        self.merge_line_paper = float(MERGE_LINE_TOL_MM)
        self.snap_paper = float(SNAP_TOL_MM)
        self.cluster_gap = float(CLUSTER_GAP_MM)
        self.expose_max = float(EXPOSE_MAX_MM)
        self.merge_gap = float(MERGE_GAP_MM)
        self.facade_tol = float(FACADE_TOL_MM)
        self.binding_max = float(BINDING_MAX_MM)
        self.binding_fallback = float(BINDING_FALLBACK_MM)
        self.coincide_tol = float(COINCIDE_TOL_MM)
        self.axis_split_max = float(AXIS_SPLIT_MAX_MM)
        self.axis_near = float(AXIS_NEAR_MM)
        self.max_levels = max(1, int(LEADER_LEVELS_MAX))
        self.global_chains = GLOBAL_CHAINS
        self.grid_bubble_only = GRID_BUBBLE_ONLY
        self.grid_out_u = -1 if GRID_SIDE_U == u"bottom" else 1
        self.grid_out_v = 1 if GRID_SIDE_V == u"right" else -1
        self.force_blocked = FORCE_BLOCKED
        self.grid_chain = GRID_CHAIN
        self.grid_overall = GRID_OVERALL
        self.group_overall = GROUP_OVERALL
        self.dim_interior = DIM_INTERIOR
        self.align = ALIGN_CHAINS
        self.both_sides = BOTH_SIDES

    def mm(self, paper):
        """мм бумаги -> мм модели."""
        return paper * self.scale

    def digit_w(self):
        """Ширина одной цифры, мм бумаги."""
        return self.text_h_paper * self.digit_ratio * self.width_factor


class RefItem(object):
    """Одна ссылка цепочки: координата вдоль оси измерения + объект ссылки Revit."""

    def __init__(self, pos, ref, kind, label=u"", anchor=None, srcs=None):
        self.pos = pos          # координата вдоль цепочки, мм
        self.ref = ref          # Reference (для планировщика — непрозрачный объект)
        self.kind = kind        # 'face' | 'grid'
        self.label = label
        self.anchor = anchor    # откуда начинается выносная линия (перпендикулярная координата)
        self.srcs = list(srcs) if srcs else []   # элементы, чьи грани лежат в этой позиции (для учёта «покрытия»)


class ElemInfo(object):
    """Элемент (стена/колонна) в локальной системе."""

    def __init__(self, key, label, kind, u0, u1, v0, v1, faces_u=None, faces_v=None, element=None):
        self.key = key
        self.label = label
        self.kind = kind
        self.u0, self.u1, self.v0, self.v1 = u0, u1, v0, v1
        self.faces_u = faces_u or []     # [(pos, ref), (pos, ref)] крайние грани, нормаль || u
        self.faces_v = faces_v or []     # крайние грани, нормаль || v
        self.element = element
        self.cid = None
        self.all_u = []                  # ВСЕ плоские грани с нормалью || u: [(pos, ref)] — для восстановления торцов у соседей
        self.all_v = []
        self.inter_u = []                # промежуточные грани стены (проёмы и т.п.): [(pos, ref, площадь)] — пока только выгружаются
        self.inter_v = []

    def box(self):
        return (self.u0, self.v0, self.u1, self.v1)

    def edge(self, side):
        """Граница элемента со стороны side (откуда идут выносные линии)."""
        if side == 'top':
            return self.v1
        if side == 'bottom':
            return self.v0
        if side == 'right':
            return self.u1
        return self.u0


class GridInfo(object):
    """Ось в локальной системе."""

    def __init__(self, key, name, axis, pos, ref, lo, hi, bubble_side=0, element=None, has_bubble=None):
        self.has_bubble = has_bubble     # True/False — есть ли видимый пузырёк на этом виде; None — неизвестно
        self.key = key
        self.name = name
        self.axis = axis            # 'u' — ось измеряется вдоль u (линия идёт вдоль v), pos — координата u
        self.pos = pos
        self.ref = ref
        self.lo = lo                # протяжённость линии оси по перпендикулярной координате
        self.hi = hi
        self.bubble_side = bubble_side   # +1/-1 — на каком конце пузырёк (по перпендикулярной оси), 0 — неизвестно
        self.element = element


class Cluster(object):
    """Группа близких элементов."""
    _counter = [0]

    def __init__(self, elems):
        Cluster._counter[0] += 1
        self.cid = Cluster._counter[0]
        self.elems = list(elems)
        for e in self.elems:
            e.cid = self.cid
        self.facade = {'top': [], 'right': [], 'bottom': [], 'left': []}
        self.interior = []
        self.u0 = min(e.u0 for e in elems)
        self.u1 = max(e.u1 for e in elems)
        self.v0 = min(e.v0 for e in elems)
        self.v1 = max(e.v1 for e in elems)

    def area(self):
        return (self.u1 - self.u0) * (self.v1 - self.v0)

    def center(self):
        return ((self.u0 + self.u1) / 2.0, (self.v0 + self.v1) / 2.0)

    def boundary(self, side):
        if side == 'top':
            return self.v1
        if side == 'bottom':
            return self.v0
        if side == 'right':
            return self.u1
        return self.u0

    def classify(self, tol):
        """Какие элементы выходят на каждую сторону контура группы; остальные — внутренние."""
        f = {'top': [], 'right': [], 'bottom': [], 'left': []}
        for e in self.elems:
            if e.v1 >= self.v1 - tol:
                f['top'].append(e)
            if e.v0 <= self.v0 + tol:
                f['bottom'].append(e)
            if e.u1 >= self.u1 - tol:
                f['right'].append(e)
            if e.u0 <= self.u0 + tol:
                f['left'].append(e)
        self.facade = f
        used = set()
        for lst in f.values():
            for e in lst:
                used.add(id(e))
        self.interior = [e for e in self.elems if id(e) not in used]


class ChainPlan(object):
    """Одна размерная цепочка (одна размерная линия)."""

    def __init__(self, kind, side, items, own=None, gids=None, inner=0.0):
        self.kind = kind                # 'elements' | 'satellite' | 'overall' | 'grids' | 'grids_overall'
        self.side = side
        self.axis = SIDE_AXIS[side]
        self.out = SIDE_OUT[side]
        self.items = items
        self.own = set(own) if own else set()      # id() элементов, которые цепочка «обслуживает»
        self.gids = set(gids) if gids else set()   # id групп (для основных цепочек)
        self.inner = inner              # граница контура (откуда идут выносные линии)
        self.inner_lo = inner           # разброс границ склеенных цепочек (чтобы склейка не «дрейфовала»)
        self.inner_hi = inner
        self.line = 0.0                 # координата размерной линии по перпендикуляру, мм
        self.band = 0.0                 # полоса от линии наружу под тексты/выноски, мм
        self.zone = None                # «ядро»: от контура до размерной линии (u0, v0, u1, v1)
        self.full_zone = None           # ядро + полоса чисел/выносок + числа за концами цепочки
        self.texts = []                 # на каждый сегмент: (уровень, сдвиг вдоль линии мм)
        self.max_level = 0
        self.extent = None
        self.warn = []
        self.alt = None                 # запасной вариант (противоположная сторона)
        self.weight = 0.0               # порядок размещения: крупные группы первыми
        self.dim = None                 # созданный размер Revit (заполняет исполнитель)
        self._obs = None                # кэш: размерная линия и числа (прямоугольники)
        self._wit = None                # кэш: выносные линии (прямоугольники)
        self.is_global = False          # сквозная цепочка стороны всего выбранного

    def l0_out(self):
        """Число уровня 0 по умолчанию лежит с наружной стороны линии (над горизонтальной / слева от вертикальной)."""
        return self.side in ('top', 'left')

    def rng(self):
        return (self.items[0].pos, self.items[-1].pos)


class Plan(object):
    def __init__(self):
        self.chains = []
        self.clusters = []
        self.skipped = []               # (метка, причина)
        self.notes = []


# ---------------------------------------------------------------------
#  Геометрические утилиты
# ---------------------------------------------------------------------

def box_intersects(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def inflate(b, m):
    return (b[0] - m, b[1] - m, b[2] + m, b[3] + m)


def elem_gap(a, b):
    gu = max(a.u0 - b.u1, b.u0 - a.u1, 0.0)
    gv = max(a.v0 - b.v1, b.v0 - a.v1, 0.0)
    return math.hypot(gu, gv)


def seg_rect_hit(px, py, qx, qy, rx0, ry0, rx1, ry1):
    """Пересекает ли отрезок PQ прямоугольник (Лианга-Барски)."""
    dx = qx - px
    dy = qy - py
    t0, t1 = 0.0, 1.0
    for (p, q) in ((-dx, px - rx0), (dx, rx1 - px), (-dy, py - ry0), (dy, ry1 - py)):
        if p == 0:
            if q < 0:
                return False
        else:
            r = q / float(p)
            if p < 0:
                if r > t1:
                    return False
                if r > t0:
                    t0 = r
            else:
                if r < t0:
                    return False
                if r < t1:
                    t1 = r
    return True


def _orient(ax, ay, bx, by, cx, cy):
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def segs_cross(ax, ay, bx, by, cx, cy, dx, dy):
    """Собственное пересечение отрезков AB и CD."""
    o1 = _orient(ax, ay, bx, by, cx, cy)
    o2 = _orient(ax, ay, bx, by, dx, dy)
    o3 = _orient(cx, cy, dx, dy, ax, ay)
    o4 = _orient(cx, cy, dx, dy, bx, by)
    return (o1 * o2 < 0) and (o3 * o4 < 0)


def build_clusters(elems, gap):
    """Связные компоненты элементов по зазору <= gap. Крупные группы первыми."""
    n = len(elems)
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(n):
        for j in range(i + 1, n):
            if elem_gap(elems[i], elems[j]) <= gap:
                ri = find(i)
                rj = find(j)
                if ri != rj:
                    parent[rj] = ri
    groups = {}
    order = []
    for i in range(n):
        r = find(i)
        if r not in groups:
            groups[r] = []
            order.append(r)
        groups[r].append(elems[i])
    clusters = [Cluster(groups[r]) for r in order]
    clusters.sort(key=lambda c: -c.area())
    return clusters


# ---------------------------------------------------------------------
#  Занятые зоны (чтобы цепочки разных групп не пересекались)
# ---------------------------------------------------------------------

class Layout(object):
    def __init__(self, prm):
        self.prm = prm
        self.boxes = []      # (id элемента, bbox)
        self.zones = []      # цепочки с размещённой зоной
        self.fixed = []      # прямоугольники уже существующих на виде размеров (не наших): их нельзя пересекать

    def add_elems(self, elems):
        for e in elems:
            self.boxes.append((id(e), e.box()))

    def add_chain(self, ch):
        if ch not in self.zones:
            self.zones.append(ch)

    def remove_chain(self, ch):
        if ch in self.zones:
            self.zones.remove(ch)

    def blocking(self, ch):
        """Сколько помех у цепочки: чужие элементы в её зоне и пересечения с реальными линиями/числами других цепочек."""
        prm = self.prm
        m = prm.mm(1.0)
        n = 0
        zone = ch.zone
        for (eid, b) in self.boxes:
            if eid in ch.own:
                continue
            if box_intersects(zone, inflate(b, m)):
                n += 1
        my_dim = dimline_rect(ch, prm)
        my_wit = witness_rects(ch, prm)
        for r in self.fixed:
            if box_intersects(my_dim, r):
                n += 1
                continue
            for w in my_wit:
                if box_intersects(w, r):
                    n += 1
                    break
        if not self.zones:
            return n
        near = prm.mm(7.0)
        for o in self.zones:
            if o is ch:
                continue
            if ch.gids and o.gids and (ch.gids & o.gids):
                continue        # цепочки одной группы у углов контура не мешают друг другу
            o_dim = dimline_rect(o, prm)
            hit = False
            if box_intersects(my_dim, o_dim):
                hit = True
            if not hit:
                for w in witness_rects(o, prm):
                    if box_intersects(my_dim, w):
                        hit = True
                        break
            if not hit:
                for w in my_wit:
                    if box_intersects(w, o_dim):
                        hit = True
                        break
            if not hit:
                for r in chain_text_rects(o, prm):
                    if box_intersects(my_dim, r):
                        hit = True
                        break
            if not hit and o.axis == ch.axis:
                a0, a1 = ch.rng()
                b0, b1 = o.rng()
                if a0 < b1 and b0 < a1 and abs(o.line - ch.line) < near:
                    hit = True       # параллельные размерные линии ближе 7 мм (ГОСТ 2.307 п.3.6)
            if hit:
                n += 1
        return n

    def edge(self, side, with_elems=True, with_zones=True):
        """Самая внешняя координата на стороне side среди элементов/зон (None, если пусто)."""
        best = None
        pool = []
        if with_elems:
            pool += [b for (i, b) in self.boxes]
        if with_zones:
            pool += [c.full_zone or c.zone for c in self.zones if c.zone is not None]
        for b in pool:
            if side == 'top':
                val = b[3]
                if best is None or val > best:
                    best = val
            elif side == 'right':
                val = b[2]
                if best is None or val > best:
                    best = val
            elif side == 'bottom':
                val = b[1]
                if best is None or val < best:
                    best = val
            else:
                val = b[0]
                if best is None or val < best:
                    best = val
        return best


# ---------------------------------------------------------------------
#  Цепочка: ссылки
# ---------------------------------------------------------------------

def merge_items(items, tol):
    """Сортировка по координате + схлопывание совпадающих (ось приоритетнее грани); источники объединяются."""
    items = sorted(items, key=lambda i: (i.pos, 0 if i.kind == 'grid' else 1))
    out = []
    for it in items:
        if out and abs(it.pos - out[-1].pos) <= tol:
            last = out[-1]
            if it.kind == 'grid' and last.kind != 'grid':
                it.srcs = list(last.srcs) + list(it.srcs)
                out[-1] = it
            else:
                last.srcs = list(last.srcs) + list(it.srcs)
            continue
        out.append(it)
    return out


def face_exposed(e, pos, side, elems, tol):
    """Грань (позиция pos вдоль цепочки) видна со стороны side: выносная линия не упирается в чужой элемент."""
    axis = SIDE_AXIS[side]
    edge = e.edge(side)
    for o in elems:
        if o is e:
            continue
        if side == 'top':
            if not o.v1 > edge + tol:
                continue
        elif side == 'bottom':
            if not o.v0 < edge - tol:
                continue
        elif side == 'right':
            if not o.u1 > edge + tol:
                continue
        else:
            if not o.u0 < edge - tol:
                continue
        lo, hi = (o.u0, o.u1) if axis == 'u' else (o.v0, o.v1)
        if lo + tol < pos < hi - tol:
            return False
    return True


def attach_grids(items, axis, grids, prm, single):
    """Добавить к граням оси: сквозные по диапазону + привязка к ближайшим снаружи (для одиночного элемента — к ОДНОЙ)."""
    tol = prm.coincide_tol
    lo = min(i.pos for i in items)
    hi = max(i.pos for i in items)
    cand = [g for g in grids if g.axis == axis]
    # какие оси внутри диапазона нужны: сквозь короткий элемент (Э-О-Э), в просвете между элементами,
    # либо рядом с гранью; ось внутри длинной стены вдали от граней цепочку не разбивает
    spans = []
    seen = set()
    for it in items:
        for e in it.srcs:
            if id(e) in seen:
                continue
            seen.add(id(e))
            a0, a1 = (e.u0, e.u1) if axis == 'u' else (e.v0, e.v1)
            spans.append((a0, a1))
    face_pos = [it.pos for it in items]

    def wanted(g):
        inside_any = False
        for (a0, a1) in spans:
            if a0 - tol <= g.pos <= a1 + tol:
                inside_any = True
                if a1 - a0 <= prm.axis_split_max:
                    return True                      # сквозь короткий элемент
        if not inside_any:
            return True                              # в просвете между элементами
        for (a0, a1) in spans:                       # рядом с гранью элемента, но не сквозь него
            if a0 - tol <= g.pos <= a1 + tol:
                continue
            for p in face_pos:
                if abs(g.pos - p) <= prm.axis_near:
                    return True
        return False

    chosen = [g for g in cand if lo - tol <= g.pos <= hi + tol and wanted(g)]
    below = [g for g in cand if g.pos < lo - tol]
    above = [g for g in cand if g.pos > hi + tol]
    nb = max(below, key=lambda x: x.pos) if below else None
    na = min(above, key=lambda x: x.pos) if above else None
    db = (lo - nb.pos) if nb is not None else None
    da = (na.pos - hi) if na is not None else None
    if single:
        # одиночный элемент: если ось проходит сквозь него — Э-О-Э; иначе привязка к ОДНОЙ ближайшей оси
        if not chosen:
            opts = []
            if db is not None and db <= prm.binding_max:
                opts.append((db, nb))
            if da is not None and da <= prm.binding_max:
                opts.append((da, na))
            if opts:
                opts.sort(key=lambda x: x[0])
                chosen.append(opts[0][1])
    else:
        # здание/группа: привязка к ближайшим осям с обеих сторон
        if nb is not None and db <= prm.binding_max:
            chosen.append(nb)
        if na is not None and da <= prm.binding_max:
            chosen.append(na)
    inside_cnt = len([g for g in cand if lo - tol <= g.pos <= hi + tol])
    if not chosen and cand and inside_cnt == 0:
        # осей рядом нет: привязываемся к ближайшей, пока она не слишком далеко
        def dist(g):
            if g.pos < lo:
                return lo - g.pos
            if g.pos > hi:
                return g.pos - hi
            return 0.0
        g = min(cand, key=dist)
        if dist(g) <= prm.binding_fallback:
            chosen.append(g)
    out = list(items)
    for g in chosen:
        out.append(RefItem(g.pos, g.ref, 'grid', g.name, None))
    return merge_items(out, tol)


def side_items(cl, side, grids, prm):
    """Ссылки цепочки на стороне side группы cl: видимые грани фасадных элементов + оси + привязка."""
    axis = SIDE_AXIS[side]
    tol = prm.coincide_tol
    items = []
    for e in cl.facade[side]:
        faces = e.faces_u if axis == 'u' else e.faces_v
        for (pos, ref) in faces:
            if face_exposed(e, pos, side, cl.elems, tol):
                items.append(RefItem(pos, ref, 'face', e.label, e.edge(side), [e]))
    if len(items) < 1:
        return []
    return attach_grids(items, axis, grids, prm, len(cl.elems) == 1)


GLOBAL_GAP_MAX = 12000.0     # мм: сквозная цепочка рвётся, если между соседними ссылками разрыв больше
GLOBAL_BOTH_MIN_ELEMS = 3    # сквозные цепочки на обеих сторонах оси ставим всегда, если в каждой не меньше стольких элементов


def global_side_items(elems, side, grids, prm):
    """Сквозная цепочка стороны всего выбранного: грани ВСЕХ элементов, до которых с этой стороны нет препятствий
    и выносная линия которых не длиннее EXPOSE_MAX. Возвращает (список_цепочек_ссылок, граница)."""
    axis = SIDE_AXIS[side]
    out = SIDE_OUT[side]
    tol = prm.coincide_tol
    if side == 'top':
        B = max(e.v1 for e in elems)
    elif side == 'bottom':
        B = min(e.v0 for e in elems)
    elif side == 'right':
        B = max(e.u1 for e in elems)
    else:
        B = min(e.u0 for e in elems)
    maxd = prm.expose_max - prm.mm(prm.first_row_paper)
    items = []
    for e in elems:
        dist = (B - e.edge(side)) * out
        if dist > maxd + 1e-6:
            continue
        faces = e.faces_u if axis == 'u' else e.faces_v
        if not faces:
            continue
        ok = True
        for (pos, ref) in faces:
            if not face_exposed(e, pos, side, elems, tol):
                ok = False
                break
        if not ok:
            continue
        for (pos, ref) in faces:
            items.append(RefItem(pos, ref, 'face', e.label, e.edge(side), [e]))
    if len(items) < 2:
        return [], B
    items = merge_items(items, tol)
    # режем на участки по большим разрывам (разные здания далеко друг от друга — разные цепочки)
    runs = [[items[0]]]
    for it in items[1:]:
        if it.pos - runs[-1][-1].pos > GLOBAL_GAP_MAX:
            runs.append([it])
        else:
            runs[-1].append(it)
    res = []
    for r in runs:
        if len(r) < 2:
            continue
        res.append(attach_grids(r, axis, grids, prm, False))
    return res, B


def covers(a_items, b_items, tol):
    """Все позиции b присутствуют в a."""
    for it in b_items:
        found = False
        for jt in a_items:
            if abs(it.pos - jt.pos) <= tol:
                found = True
                break
        if not found:
            return False
    return True


# ---------------------------------------------------------------------
#  Тексты: что влезает — по центру, остальное — наружу/на выноски в шахматном порядке
# ---------------------------------------------------------------------

def level_d(prm, level):
    """Нижний край числа на выноске данного уровня, мм бумаги от размерной линии (наружу)."""
    h = prm.text_h_paper
    return (T0 + h + 1.8) + (level - 1) * (h + 1.6)


def band_paper(prm, max_level, l0_out):
    h = prm.text_h_paper
    if max_level <= 0:
        return (T0 + h + 0.8) if l0_out else 2.0
    return level_d(prm, max_level) + h + 0.8


def to_world(axis, along, perp):
    """(вдоль цепочки, поперёк) -> (u, v)."""
    if axis == 'u':
        return (along, perp)
    return (perp, along)


def text_world_rect(ch, prm, level, a0, a1):
    """Прямоугольник числа в мм модели. a0, a1 — границы вдоль цепочки (мм модели)."""
    sc = prm.scale
    h = prm.text_h_paper
    if level == 0:
        # положение по умолчанию в Revit: над горизонтальной линией / слева от вертикальной
        if ch.axis == 'u':
            return (a0, ch.line + T0 * sc, a1, ch.line + (T0 + h) * sc)
        return (ch.line - (T0 + h) * sc, a0, ch.line - T0 * sc, a1)
    d = level_d(prm, level)
    if ch.axis == 'u':
        if ch.out > 0:
            return (a0, ch.line + d * sc, a1, ch.line + (d + h) * sc)
        return (a0, ch.line - (d + h) * sc, a1, ch.line - d * sc)
    if ch.out > 0:
        return (ch.line + d * sc, a0, ch.line + (d + h) * sc, a1)
    return (ch.line - (d + h) * sc, a0, ch.line - d * sc, a1)


def leader_world(ch, prm, mid, x, level):
    """Выноска: от размерной линии (середина сегмента) до полки числа. Возвращает ((u,v),(u,v)) в мм модели."""
    sc = prm.scale
    d = level_d(prm, level)
    p = to_world(ch.axis, mid * sc, ch.line)
    q = to_world(ch.axis, x * sc, ch.line + ch.out * (d - 0.3) * sc)
    return p, q


def _plan_texts(items, prm, l0_out, blocked, leader_blocked, LV):
    """Для каждого сегмента цепочки выбрать положение числа.

    Возвращает (texts, max_level, extent_мм_модели, число_неразрешённых):
      texts[i] = (уровень, сдвиг_вдоль_линии_мм_модели)
        уровень 0, сдвиг 0    — число на своём месте (по центру сегмента);
        уровень 0, сдвиг != 0 — число вынесено наружу за конец цепочки (на продолжение линии);
        уровень >= 1          — число на выноске, поднятой наружу на «этаж» (шахматный порядок).
    blocked(level, x0, x1)         — True, если число (мм бумаги вдоль цепочки) попадает на чужой объект;
    leader_blocked(mid, x, level)  — то же для выноски.
    """
    n = len(items) - 1
    if n <= 0:
        return [], 0, None, 0
    sc = prm.scale
    h = prm.text_h_paper
    dw = prm.digit_w()
    pad = 0.8
    gap = 0.8
    xs = [it.pos / sc for it in items]
    ws = []
    for i in range(n):
        val = int(round(items[i + 1].pos - items[i].pos))
        ws.append(len(str(abs(val))) * dw)

    texts = [None] * n
    boxes = {}
    leaders = []        # (mid, x, y_конца) — мм бумаги

    def put(level, x0, x1):
        boxes.setdefault(level, []).append((x0, x1))

    def unput(level):
        boxes[level].pop()

    def free(level, x0, x1):
        for (p0, p1) in boxes.get(level, []):
            if x0 < p1 + gap and p0 < x1 + gap:
                return False
        if level >= 1:
            d = level_d(prm, level)
            for (m2, x2, qy2) in leaders:
                if seg_rect_hit(m2, 0.0, x2, qy2, x0 - 0.3, d, x1 + 0.3, d + h):
                    return False
        if blocked is not None and blocked(level, x0, x1):
            return False
        return True

    def leader_ok(m, x, level):
        qy = level_d(prm, level) - 0.3
        if l0_out:
            for (b0, b1) in boxes.get(0, []):
                if seg_rect_hit(m, 0.0, x, qy, b0 - 0.3, T0 - 0.2, b1 + 0.3, T0 + h + 0.3):
                    return False
        for lv in range(1, level):
            d = level_d(prm, lv)
            for (b0, b1) in boxes.get(lv, []):
                if seg_rect_hit(m, 0.0, x, qy, b0 - 0.3, d, b1 + 0.3, d + h):
                    return False
        for (m2, x2, qy2) in leaders:
            if segs_cross(m, 0.0, x, qy, m2, 0.0, x2, qy2):
                return False
        if leader_blocked is not None and leader_blocked(m, x, level):
            return False
        return True

    small = []
    for i in range(n):
        seglen = xs[i + 1] - xs[i]
        mid = (xs[i] + xs[i + 1]) / 2.0
        x0, x1 = mid - ws[i] / 2.0, mid + ws[i] / 2.0
        if seglen >= ws[i] + 2 * pad:
            if not (blocked is not None and blocked(0, x0, x1)):
                texts[i] = (0, 0.0)
                put(0, x0, x1)
                continue
            # центр занят чужим объектом: двигаем число ВДОЛЬ сегмента (остаётся внутри него)
            slack = (seglen - ws[i] - 2 * pad) / 2.0
            k = 1
            moved = False
            while k * 0.5 <= slack + 1e-9 and not moved:
                for sgn in (1.0, -1.0):
                    s = sgn * k * 0.5
                    if free(0, x0 + s, x1 + s):
                        texts[i] = (0, s * sc)
                        put(0, x0 + s, x1 + s)
                        moved = True
                        break
                k += 1
            if moved:
                continue
        small.append(i)

    # 1) малые КОНЦЕВЫЕ сегменты: число выносим наружу вдоль линии (ГОСТ 2.307 п.4.5)
    ends = [0] if n == 1 else [0, n - 1]
    for i in ends:
        if i not in small:
            continue
        mid = (xs[i] + xs[i + 1]) / 2.0
        if n == 1:
            opts = [(xs[1] + pad, xs[1] + pad + ws[i]), (xs[0] - pad - ws[i], xs[0] - pad)]
        elif i == 0:
            opts = [(xs[0] - pad - ws[i], xs[0] - pad)]
        else:
            opts = [(xs[n] + pad, xs[n] + pad + ws[i])]
        for (x0, x1) in opts:
            if free(0, x0, x1):
                texts[i] = (0, ((x0 + x1) / 2.0 - mid) * sc)
                put(0, x0, x1)
                small.remove(i)
                break

    # 2) остальные малые — выноски. Перебор с возвратом: сначала пробуем уложиться в 1 этаж, потом в 2, 3
    centre = (xs[0] + xs[-1]) / 2.0
    step = 0.5
    order = sorted(small)
    overflow = 0
    budget = [2500]            # общий бюджет перебора на цепочку (иначе на плотных цепочках — взрыв времени)
    if order:
        solved = False
        for lmax in range(1, LV + 1):
            if budget[0] <= 0:
                break
            cand_lists = []
            for i in order:
                mid = (xs[i] + xs[i + 1]) / 2.0
                w = ws[i]
                smax = max(SHIFT_MAX_MM, 2.2 * w)
                toward = -1.0 if mid > centre else 1.0
                cl = []
                for level in range(1, lmax + 1):
                    k = 0
                    while k * step <= smax + 1e-9:
                        for sgn in ((0.0,) if k == 0 else (toward, -toward)):
                            s = sgn * k * step
                            cl.append((level * 6.0 + abs(s), level, s))
                        k += 1
                cl.sort(key=lambda c: c[0])
                cand_lists.append(cl[:CAND_MAX])
            assign = [None] * len(order)

            def rec(k):
                if k == len(order):
                    return True
                budget[0] -= 1
                if budget[0] <= 0:
                    return False
                i = order[k]
                mid = (xs[i] + xs[i + 1]) / 2.0
                w = ws[i]
                for (cost, level, s) in cand_lists[k]:
                    x = mid + s
                    x0, x1 = x - w / 2.0, x + w / 2.0
                    if not free(level, x0, x1):
                        continue
                    if not leader_ok(mid, x, level):
                        continue
                    put(level, x0, x1)
                    leaders.append((mid, x, level_d(prm, level) - 0.3))
                    assign[k] = (level, s)
                    if rec(k + 1):
                        return True
                    leaders.pop()
                    unput(level)
                    assign[k] = None
                return False

            if rec(0):
                solved = True
                break
        if solved:
            for k, i in enumerate(order):
                texts[i] = (assign[k][0], assign[k][1] * sc)
        else:
            # не удалось развести за бюджет: жадно, по одному; что не поместилось — на верхний этаж (предупредим)
            for k in range(len(order)):
                texts[order[k]] = None
            boxes_backup = dict((lv, list(v)) for lv, v in boxes.items())
            for lv in list(boxes.keys()):
                if lv >= 1:
                    boxes[lv] = []
            del leaders[:]
            for i in order:
                mid = (xs[i] + xs[i + 1]) / 2.0
                w = ws[i]
                smax = max(SHIFT_MAX_MM, 2.2 * w)
                toward = -1.0 if mid > centre else 1.0
                cl = []
                for level in range(1, LV + 1):
                    k = 0
                    while k * step <= smax + 1e-9:
                        for sgn in ((0.0,) if k == 0 else (toward, -toward)):
                            s = sgn * k * step
                            cl.append((level * 6.0 + abs(s), level, s))
                        k += 1
                cl.sort(key=lambda c: c[0])
                placed_i = False
                for (cost, level, s) in cl[:CAND_MAX + 30]:
                    x = mid + s
                    if free(level, x - w / 2.0, x + w / 2.0) and leader_ok(mid, x, level):
                        texts[i] = (level, s * sc)
                        put(level, x - w / 2.0, x + w / 2.0)
                        leaders.append((mid, x, level_d(prm, level) - 0.3))
                        placed_i = True
                        break
                if not placed_i:
                    lv = LV
                    texts[i] = (lv, 0.0)
                    put(lv, mid - w / 2.0, mid + w / 2.0)
                    leaders.append((mid, mid, level_d(prm, lv) - 0.3))
                    overflow += 1

    max_level = 0
    for t in texts:
        if t[0] > max_level:
            max_level = t[0]
    xs_all = []
    for i in range(n):
        mid = (xs[i] + xs[i + 1]) / 2.0
        lvl, sh = texts[i]
        c = mid + sh / sc
        xs_all.append(c - ws[i] / 2.0)
        xs_all.append(c + ws[i] / 2.0)
    extent = (min(xs_all) * sc, max(xs_all) * sc) if xs_all else None
    return texts, max_level, extent, overflow


def plan_texts(items, prm, l0_out, blocked=None, leader_blocked=None):
    """Положение чисел цепочки (см. _plan_texts). На плотных цепочках, если числа не удалось развести
    в заданное число «этажей», пробуем ещё два этажа (до 5): выше полоса, зато без наложений."""
    res = _plan_texts(items, prm, l0_out, blocked, leader_blocked, prm.max_levels)
    if res[3] and prm.max_levels < 5:
        res2 = _plan_texts(items, prm, l0_out, blocked, leader_blocked, min(5, prm.max_levels + 2))
        if res2[3] < res[3]:
            return res2
    return res


def apply_texts(ch, prm, res):
    ch.texts, ch.max_level, ch.extent, ovf = res
    ch.band = prm.mm(band_paper(prm, ch.max_level, ch.l0_out()))
    ch.warn = [w for w in ch.warn if not w.startswith(u"числа")]
    if ovf:
        ch.warn.append(u"числа (%d шт.) не удалось развести без наложений — подвиньте вручную" % ovf)


def finalize_texts(ch, prm):
    apply_texts(ch, prm, plan_texts(ch.items, prm, ch.l0_out()))


def chain_zone(ch, prm, full=False):
    """Прямоугольник, который занимает цепочка.

    «Ядро» (full=False) — от контура до размерной линии (+выпуск засечек): им проверяем пересечения при размещении.
    Полная зона (full=True) — плюс полоса чисел/выносок и числа за концами цепочки: по ней ставим внешние ряды.
    """
    m0 = ch.items[0].pos
    m1 = ch.items[-1].pos
    if full and ch.extent:
        m0 = min(m0, ch.extent[0])
        m1 = max(m1, ch.extent[1])
    e = prm.mm(2.0)
    m0 -= e
    m1 += e
    reach = ch.band if full else prm.mm(2.0)
    if ch.out > 0:
        p0, p1 = ch.inner, ch.line + reach
    else:
        p0, p1 = ch.line - reach, ch.inner
    if ch.axis == 'u':
        return (m0, p0, m1, p1)
    return (p0, m0, p1, m1)


def set_line(ch, line, prm):
    ch.line = line
    ch.zone = chain_zone(ch, prm)
    ch.full_zone = chain_zone(ch, prm, True)


def place_chain(ch, prm, layout, push_max=8, accept=None):
    """Первый ряд (>= 10 мм бумаги от контура), затем отодвигаем шагом ряда, пока есть пересечения.
    Если и так не выходит — пробуем чуть прижать (9, 8, 7 мм: между линиями ГОСТ допускает 7 мм)."""
    base = ch.inner + ch.out * prm.mm(prm.first_row_paper)
    for k in range(push_max + 1):
        set_line(ch, base + ch.out * k * prm.mm(prm.row_step_paper), prm)
        if layout.blocking(ch) == 0 and (accept is None or accept(ch)):
            return True
    for fr in (9.0, 8.0, 7.0):
        if fr >= prm.first_row_paper:
            continue
        set_line(ch, ch.inner + ch.out * prm.mm(fr), prm)
        if layout.blocking(ch) == 0 and (accept is None or accept(ch)):
            ch.warn.append(u"отступ от контура сжат до %.0f мм" % fr)
            return True
    set_line(ch, base, prm)
    return False


# ---------------------------------------------------------------------
#  Глобальная разводка чисел: после размещения всех цепочек числа не должны налезать
#  на чужие числа, размерные линии и элементы (ГОСТ 2.307 п.4.6)
# ---------------------------------------------------------------------

def dimline_rect(ch, prm):
    pts = [it.pos for it in ch.items]
    ext = prm.mm(1.5)
    a0, a1 = min(pts) - ext, max(pts) + ext
    t = prm.mm(0.25)
    if ch.axis == 'u':
        return (a0, ch.line - t, a1, ch.line + t)
    return (ch.line - t, a0, ch.line + t, a1)


def witness_rects(ch, prm):
    """Выносные линии цепочки как тонкие прямоугольники (для проверки, что числа их не пересекают)."""
    out = []
    t = prm.mm(0.1)
    for it in ch.items:
        st = it.anchor if it.anchor is not None else ch.line - ch.out * prm.mm(6.0)
        en = ch.line + ch.out * prm.mm(2.0)
        lo, hi = (st, en) if st < en else (en, st)
        if ch.axis == 'u':
            out.append((it.pos - t, lo, it.pos + t, hi))
        else:
            out.append((lo, it.pos - t, hi, it.pos + t))
    return out


def chain_text_rects(ch, prm):
    out = []
    for i in range(len(ch.items) - 1):
        a = ch.items[i].pos
        b = ch.items[i + 1].pos
        mid = (a + b) / 2.0
        w = len(str(abs(int(round(b - a))))) * prm.digit_w() * prm.scale
        lvl, sh = ch.texts[i]
        out.append(text_world_rect(ch, prm, lvl, mid + sh - w / 2.0, mid + sh + w / 2.0))
    return out


def _cache_obstacles(ch, prm):
    ch._obs = [dimline_rect(ch, prm)] + chain_text_rects(ch, prm)
    ch._wit = witness_rects(ch, prm)


def grid_boxes(grids, prm):
    """Оси как тонкие прямоугольники-препятствия для чисел (мм модели)."""
    w = prm.mm(GRID_CLEAR_MM + 0.15)
    out = []
    for g in grids or []:
        if g.axis == 'u':
            out.append((g.pos - w, g.lo, g.pos + w, g.hi))
        else:
            out.append((g.lo, g.pos - w, g.hi, g.pos + w))
    return out


def _has_conflict(ch, obs, wit, prm, gobs=(), lobs=None):
    """Налезает ли текущее положение чисел/выносок цепочки на чужие объекты (оси — только для чисел)."""
    sc = prm.scale
    rects = chain_text_rects(ch, prm)
    for i, r in enumerate(rects):
        for b in gobs:
            if box_intersects(r, b):
                return True
        for b in obs:
            if box_intersects(r, b):
                return True
        for b in wit:
            if box_intersects(r, b):
                return True
        lvl, sh = ch.texts[i]
        if lvl >= 1:
            mid = (ch.items[i].pos + ch.items[i + 1].pos) / 2.0
            p, q = leader_world(ch, prm, mid / sc, (mid + sh) / sc, lvl)
            for b in (obs if lobs is None else lobs):
                if seg_rect_hit(p[0], p[1], q[0], q[1], b[0], b[1], b[2], b[3]):
                    return True
    return False


def refine_texts(chains, elems, prm, grids=None):
    """Перепланировать числа цепочек, у которых они налезают на чужие числа, размерные линии, выносные линии
    и элементы (ГОСТ 2.307 п.4.6). Остальные цепочки не трогаем (быстро)."""
    sc = prm.scale
    m_el = prm.mm(0.5)
    el_boxes = [inflate(e.box(), m_el) for e in elems]
    el_ids = [id(e) for e in elems]
    g_boxes = grid_boxes(grids, prm) if AVOID_GRID_TEXT else []
    for ch in chains:
        _cache_obstacles(ch, prm)
    ex_al = prm.mm(25.0)
    ex_pp = prm.mm(30.0)
    for rnd in range(2):
        changed = False
        order = list(chains) if rnd == 0 else list(reversed(chains))
        for ch in order:
            z = ch.full_zone or chain_zone(ch, prm, True)
            if ch.axis == 'u':
                reg = (z[0] - ex_al, z[1] - ex_pp, z[2] + ex_al, z[3] + ex_pp)
            else:
                reg = (z[0] - ex_pp, z[1] - ex_al, z[2] + ex_pp, z[3] + ex_al)
            obs = [b for b in el_boxes if box_intersects(reg, b)]
            wit = []
            for o in chains:
                if o is ch:
                    continue
                oz = o.full_zone or o.zone
                if oz is None or not box_intersects(reg, oz):
                    continue
                obs += [b for b in o._obs if box_intersects(reg, b)]
                wit += [b for b in o._wit if box_intersects(reg, b)]
            gobs = [b for b in g_boxes if box_intersects(reg, b)]
            lobs = None
            if getattr(ch, 'through', False):
                # сквозная цепочка идёт по телу своих стен: выноска чисел может пересекать эти стены (числа — нет)
                own_boxes = [el_boxes[k] for k in range(len(el_boxes)) if el_ids[k] in ch.own]
                lobs = [b for b in obs if b not in own_boxes]
            if not _has_conflict(ch, obs, wit, prm, gobs, lobs):
                continue

            def blocked(level, x0, x1, ch=ch, obs=obs, wit=wit, gobs=gobs):
                r = text_world_rect(ch, prm, level, x0 * sc, x1 * sc)
                for b in gobs:
                    if box_intersects(r, b):
                        return True
                for b in obs:
                    if box_intersects(r, b):
                        return True
                for b in wit:
                    if box_intersects(r, b):
                        return True
                return False

            def leader_blocked(mid, x, level, ch=ch, obs=(obs if lobs is None else lobs)):
                p, q = leader_world(ch, prm, mid, x, level)
                for b in obs:
                    if seg_rect_hit(p[0], p[1], q[0], q[1], b[0], b[1], b[2], b[3]):
                        return True
                return False

            old = list(ch.texts)
            res = plan_texts(ch.items, prm, ch.l0_out(), blocked, leader_blocked)
            if res[3] and (not old or ch.max_level >= res[1]):
                continue          # с препятствиями не вышло лучше — оставляем прежний вариант
            apply_texts(ch, prm, res)
            ch.full_zone = chain_zone(ch, prm, True)
            _cache_obstacles(ch, prm)
            if old != ch.texts:
                changed = True
        if not changed:
            break


# ---------------------------------------------------------------------
#  Кандидаты цепочек -> выбор -> склейка -> размещение
# ---------------------------------------------------------------------

def new_chain(kind, side, items, cl, prm):
    ch = ChainPlan(kind, side, items, own=[id(e) for e in cl.elems], gids=[cl.cid], inner=cl.boundary(side))
    ch.weight = cl.area()
    finalize_texts(ch, prm)
    return ch


def neighbors(ch, pool, prm):
    """Сколько цепочек ДРУГИХ групп лежит на той же линии рядом (с ними цепочка склеится)."""
    tol = prm.mm(prm.merge_line_paper)
    n = 0
    for o in pool:
        if o is ch or (o.gids & ch.gids):
            continue
        if o.side != ch.side or abs(o.inner - ch.inner) > tol:
            continue
        a0, a1 = ch.rng()
        b0, b1 = o.rng()
        if max(b0 - a1, a0 - b1, 0.0) <= prm.merge_gap:
            n += 1
    return n


def build_served(chains):
    """Какие грани каких элементов уже стоят в цепочках: {(id элемента, ось): [позиции]}."""
    d = {}
    for ch in chains:
        for it in ch.items:
            for e in it.srcs:
                d.setdefault((id(e), ch.axis), []).append(it.pos)
    return d


def item_served(it, axis, served, tol):
    if not it.srcs:
        return True
    for e in it.srcs:
        ps = served.get((id(e), axis))
        if not ps:
            return False
        ok = False
        for p in ps:
            if abs(p - it.pos) <= tol:
                ok = True
                break
        if not ok:
            return False
    return True


def needs_chain(ch, served, tol):
    """Цепочка нужна, если в ней есть хотя бы одна грань, которой нет в уже построенных цепочках."""
    for it in ch.items:
        if it.kind == 'face' and not item_served(it, ch.axis, served, tol):
            return True
    return False


def collect_candidates(clusters, grids, prm, served=None, gbound=None):
    """На каждую группу и ось: цепочки на обеих сторонах (если есть что мерить и это ещё не размечено).
    gbound — границы сторон, где уже стоит сквозная цепочка: группа, лежащая на этой границе, отдельной цепочки не получает."""
    groups = []
    for cl in clusters:
        for axis, sides in AXES:
            c = []
            for s in sides:
                if gbound and s in gbound and abs(cl.boundary(s) - gbound[s]) <= prm.facade_tol:
                    continue
                if cl.facade[s]:
                    it = side_items(cl, s, grids, prm)
                    if len(it) >= 2:
                        ch = new_chain('elements', s, it, cl, prm)
                        if served is not None and not needs_chain(ch, served, prm.coincide_tol):
                            continue
                        c.append(ch)
            if c:
                groups.append((cl.center(), axis, c))
    return groups


def select_candidates(groups, prm, sel_centre):
    """Оставить минимум цепочек: подмножество не дублируем (ГОСТ 2.307 п.2.2), одинаковые — одна сторона."""
    pool = []
    for (ctr, axis, c) in groups:
        pool += c
    tol = prm.coincide_tol
    chosen = []
    for (ctr, axis, c) in groups:
        if len(c) == 1:
            chosen.append(c[0])
            continue
        a, b = c
        ab = covers(a.items, b.items, tol)      # b целиком внутри a
        ba = covers(b.items, a.items, tol)
        if ab and ba and prm.both_sides:
            chosen.append(a)
            chosen.append(b)
        elif ab and ba:
            if axis == 'u':
                pref = 'top' if ctr[1] >= sel_centre[1] else 'bottom'
            else:
                pref = 'right' if ctr[0] >= sel_centre[0] else 'left'
            sa = (neighbors(a, pool, prm), 1 if a.side == pref else 0)
            sb = (neighbors(b, pool, prm), 1 if b.side == pref else 0)
            if sa >= sb:
                a.alt = b
                chosen.append(a)
            else:
                b.alt = a
                chosen.append(b)
        elif ab:
            chosen.append(a)
        elif ba:
            chosen.append(b)
        else:
            chosen.append(a)
            chosen.append(b)
    return chosen


def merge_chains(chains, prm):
    """Цепочки соседних групп на одной линии (и с малым разрывом) склеиваем в одну непрерывную."""
    tol_line = prm.mm(prm.merge_line_paper)
    tol = prm.coincide_tol
    chains = list(chains)
    changed = True
    while changed:
        changed = False
        for i in range(len(chains)):
            for j in range(i + 1, len(chains)):
                a, b = chains[i], chains[j]
                if a.side != b.side or a.kind != 'elements' or b.kind != 'elements':
                    continue
                if a.is_global or b.is_global:
                    continue
                if max(a.inner, b.inner, a.inner_hi) - min(a.inner, b.inner, a.inner_lo) > tol_line and \
                   max(a.inner, b.inner, b.inner_hi) - min(a.inner, b.inner, b.inner_lo) > tol_line:
                    continue
                if max(a.inner_hi, b.inner_hi) - min(a.inner_lo, b.inner_lo) > tol_line:
                    continue          # против «дрейфа»: вся склеиваемая группа должна лежать в пределах допуска
                a0, a1 = a.rng()
                b0, b1 = b.rng()
                if max(b0 - a1, a0 - b1, 0.0) > prm.merge_gap:
                    continue
                items = merge_items(a.items + b.items, tol)
                inner = max(a.inner, b.inner) if a.out > 0 else min(a.inner, b.inner)
                m = ChainPlan('elements', a.side, items, own=a.own | b.own, gids=a.gids | b.gids, inner=inner)
                m.weight = max(a.weight, b.weight)
                m.inner_lo = min(a.inner_lo, b.inner_lo)
                m.inner_hi = max(a.inner_hi, b.inner_hi)
                m.warn = list(a.warn) + list(b.warn)
                finalize_texts(m, prm)
                chains[i] = m
                del chains[j]
                changed = True
                break
            if changed:
                break
    return chains


def add_overall(ch, prm):
    """Общий габарит над цепочкой (если включён GROUP_OVERALL)."""
    ov = ChainPlan('overall', ch.side, [ch.items[0], ch.items[-1]], own=ch.own, gids=ch.gids,
                   inner=ch.line + ch.out * ch.band)
    finalize_texts(ov, prm)
    set_line(ov, ch.line + ch.out * max(prm.mm(prm.row_step_paper), ch.band + prm.mm(2.0)), prm)
    return ov


# ---------------------------------------------------------------------
#  Покрытие: элементы, чьи грани не попали ни в одну цепочку (внутренние, закрытые другими)
# ---------------------------------------------------------------------

def covered_positions(e, axis, chains):
    """Позиции граней элемента e по оси axis, которые уже стоят в цепочках (с e в качестве источника)."""
    pos = []
    for ch in chains:
        if ch.axis != axis or ch.kind not in ('elements', 'satellite'):
            continue
        for it in ch.items:
            for s in it.srcs:
                if s is e:
                    pos.append(it.pos)
                    break
    return pos


def missing_axes(e, axis, chains, tol):
    """Нужна ли элементу локальная цепочка по оси axis.

    Колонна/пилон: если в цепочки не попали ВСЕ её грани именно от неё (спрятанный за соседом пилон нельзя
    «прочитать» по совпадающим координатам чужих граней — выносные линии к нему не дойдут).
    Стена: если её грани по этой оси не лежат (обе) в какой-либо одной цепочке — тогда размер читается по позициям.
    """
    faces = e.faces_u if axis == 'u' else e.faces_v
    if not faces:
        return False
    if e.kind == 'Column':
        have = covered_positions(e, axis, chains)
        for (p, ref) in faces:
            ok = False
            for q in have:
                if abs(p - q) <= tol:
                    ok = True
                    break
            if not ok:
                return True
        return False
    ext = [faces[0][0], faces[-1][0]]
    ext = [min(p for (p, r) in faces), max(p for (p, r) in faces)]
    for ch in chains:
        if ch.axis != axis or ch.kind not in ('elements', 'satellite'):
            continue
        pos = [it.pos for it in ch.items]
        if all(any(abs(x - q) <= tol for q in pos) for x in ext):
            return False
    return True


def group_pending(pending, prm):
    """Сгруппировать не поместившиеся элементы по оси и близости (габариты, раздутые на GROUP_NEAR_MM, пересекаются).
    Возвращает [(кластер, ось, [элементы])]."""
    res = []
    for axis in ('u', 'v'):
        items = [(cl, e) for (cl, e, a) in pending if a == axis]
        used = [False] * len(items)
        for i in range(len(items)):
            if used[i]:
                continue
            used[i] = True
            grp = [i]
            k = 0
            while k < len(grp):
                bi = inflate(items[grp[k]][1].box(), GROUP_NEAR_MM)
                for j in range(len(items)):
                    if not used[j] and box_intersects(bi, items[j][1].box()):
                        used[j] = True
                        grp.append(j)
                k += 1
            res.append((items[i][0], axis, [items[j][1] for j in grp]))
    return res


def corridor(e, side, all_el):
    """Свободное расстояние (мм) от грани элемента e наружу до ближайшего чужого элемента, перекрывающего его по ширине."""
    best = 1e9
    for o in all_el:
        if o is e:
            continue
        if side in ('left', 'right'):
            if o.v1 <= e.v0 + 1.0 or o.v0 >= e.v1 - 1.0:
                continue
            d = (e.u0 - o.u1) if side == 'left' else (o.u0 - e.u1)
        else:
            if o.u1 <= e.u0 + 1.0 or o.u0 >= e.u1 - 1.0:
                continue
            d = (e.v0 - o.v1) if side == 'bottom' else (o.v0 - e.v1)
        if d >= -1.0 and d < best:
            best = d
    return best


def through_chain(els, axis, side0, all_el, grids, prm, layout):
    """Сквозная цепочка ЧЕРЕЗ группу тонких элементов (стены, секущие линию): размерная линия идёт по телу группы,
    выносные нулевой длины. Так ставят размеры толщин стен и внутренних ячеек, когда снаружи места нет.
    Линия выбирается так, чтобы числа на самой линии (уровень 0) не попадали на чужие элементы."""
    tol = prm.coincide_tol
    sc = prm.scale
    h = prm.text_h_paper
    if axis == 'u':
        rng = [(e.v0, e.v1) for e in els]
        sides = ['top', 'bottom']
    else:
        rng = [(e.u0, e.u1) for e in els]
        sides = ['right', 'left']
    if side0 in sides:
        sides.remove(side0)
        sides.insert(0, side0)
    pts = set()
    for (a, b) in rng:
        pts.add(round((a + b) / 100.0) * 50.0)
        c = a + 100.0
        while c < b:
            pts.add(round(c / 50.0) * 50.0)
            c += 150.0
    mean_c = sum(r[0] + r[1] for r in rng) / (2.0 * len(rng))
    best = None
    for c in sorted(pts):
        hit = []
        for e in els:
            lo, hi = (e.v0, e.v1) if axis == 'u' else (e.u0, e.u1)
            thin = (e.u1 - e.u0) if axis == 'u' else (e.v1 - e.v0)
            if thin <= THROUGH_THIN_MM and lo + 50.0 <= c <= hi - 50.0:
                hit.append(e)
        if len(hit) < 2:
            continue
        strict = [inflate(e.box(), prm.mm(0.5)) for e in all_el if e not in hit]
        faces = []
        for e in hit:
            fs = e.faces_u if axis == 'u' else e.faces_v
            for (pos, ref) in fs:
                faces.append(RefItem(pos, ref, 'face', e.label, c, [e]))
        items = merge_items(faces, tol)
        if len(items) < 3:
            continue
        a0, a1 = items[0].pos, items[-1].pos
        for sd in sides:
            sg = SIDE_OUT[sd]
            t0, t1 = c + sg * T0 * sc, c + sg * (T0 + h + 0.8) * sc
            lo, hi = (t0, t1) if t0 < t1 else (t1, t0)
            strip = (a0, lo, a1, hi) if axis == 'u' else (lo, a0, hi, a1)
            if any(box_intersects(strip, b) for b in strict):
                continue
            ch = ChainPlan('satellite', sd, list(items), own=[id(e) for e in hit], gids=[], inner=c)
            ch.weight = 0.0
            ch.through = True
            finalize_texts(ch, prm)
            set_line(ch, c, prm)
            if layout.blocking(ch) != 0:
                continue
            if any(box_intersects(dimline_rect(ch, prm), b) for b in strict):
                continue
            bad = False
            for r in chain_text_rects(ch, prm):
                if any(box_intersects(r, b) for b in strict):
                    bad = True
                    break
            if bad:
                continue
            key = (-len(hit), 0 if sd == sides[0] else 1, abs(c - mean_c))
            if best is None or key < best[0]:
                best = (key, ch)
    return best[1] if best else None


def plan_satellites(clusters, grids, prm, layout, chains, plan):
    out = []
    tol = prm.coincide_tol
    failed = []            # метки элементов, которым не нашлось места
    disabled = []          # внутренние элементы при DIM_INTERIOR = False
    pending = []           # (кластер, элемент, ось): одиночная цепочка не поместилась
    all_el0 = [x for c0 in clusters for x in c0.elems]
    for cl in clusters:
        interior_ids = set(id(e) for e in cl.interior)
        for e in cl.elems:
            for axis, sides in AXES:
                if not missing_axes(e, axis, chains + out, tol):
                    continue
                if id(e) in interior_ids and not prm.dim_interior:
                    if e.label not in disabled:
                        disabled.append(e.label)
                    continue
                keep_cid = e.cid
                single = Cluster([e])
                single.classify(prm.facade_tol)
                e.cid = keep_cid
                cu, cv = cl.center()
                eu, ev = (e.u0 + e.u1) / 2.0, (e.v0 + e.v1) / 2.0
                if axis == 'u':
                    order = ['top', 'bottom'] if ev >= cv else ['bottom', 'top']
                else:
                    order = ['right', 'left'] if eu >= cu else ['left', 'right']
                if len(order) == 2 and corridor(e, order[0], all_el0) < CORRIDOR_MIN_MM and \
                        corridor(e, order[1], all_el0) > corridor(e, order[0], all_el0):
                    order = [order[1], order[0]]      # с предпочтительной стороны тесно (рядом чужой элемент): пробуем другую первой
                placed = None
                for s in order:
                    it = side_items(single, s, grids, prm)
                    if len(it) < 2:
                        continue
                    ch = ChainPlan('satellite', s, it, own=[id(e)], gids=[], inner=e.edge(s))
                    ch.weight = 0.0
                    finalize_texts(ch, prm)
                    if place_chain(ch, prm, layout, push_max=4):
                        placed = ch
                        break
                if placed is None:
                    pending.append((cl, e, axis))
                    continue
                layout.add_chain(placed)
                out.append(placed)

    all_el = [e for cl in clusters for e in cl.elems]
    # не поместившиеся одиночные: общая цепочка на группу соседних элементов (как ставит человек —
    # одна линия снаружи группы, выносные идут через соседей)
    for gcl, axis, els in group_pending(pending, prm):
        sides = AXES[0][1] if axis == 'u' else AXES[1][1]
        cu = sum((e.u0 + e.u1) / 2.0 for e in els) / len(els)
        cv = sum((e.v0 + e.v1) / 2.0 for e in els) / len(els)
        ccu, ccv = gcl.center()
        if axis == 'u':
            order = ['top', 'bottom'] if cv >= ccv else ['bottom', 'top']
        else:
            order = ['right', 'left'] if cu >= ccu else ['left', 'right']
        placed = None
        if len(els) >= 2:
            for s in order:
                faces_items = []
                for e in els:
                    fs = e.faces_u if axis == 'u' else e.faces_v
                    for (pos, ref) in fs:
                        faces_items.append(RefItem(pos, ref, 'face', e.label, e.edge(s), [e]))
                if len(faces_items) < 2:
                    continue
                faces_items = merge_items(faces_items, tol)
                if len(faces_items) < 2:
                    continue
                items = attach_grids(faces_items, axis, grids, prm, False)
                if s == 'top':
                    B = max(e.v1 for e in els)
                elif s == 'bottom':
                    B = min(e.v0 for e in els)
                elif s == 'right':
                    B = max(e.u1 for e in els)
                else:
                    B = min(e.u0 for e in els)
                gb = (min(e.u0 for e in els), min(e.v0 for e in els), max(e.u1 for e in els), max(e.v1 for e in els))
                gb = inflate(gb, GROUP_NEAR_MM)
                own = [id(e) for e in all_el if box_intersects(gb, e.box())]
                ch = ChainPlan('satellite', s, items, own=own, gids=[], inner=B)
                ch.weight = 0.0
                finalize_texts(ch, prm)
                strict = [inflate(e.box(), prm.mm(1.0)) for e in all_el if e not in els]

                def line_clear(c, strict=strict):
                    if any(box_intersects(dimline_rect(c, prm), b) for b in strict):
                        return False
                    for r in chain_text_rects(c, prm):
                        if any(box_intersects(r, b) for b in strict):
                            return False
                    return True

                if place_chain(ch, prm, layout, push_max=8, accept=line_clear):
                    placed = ch
                    break
        if placed is None and len(els) >= 2:
            placed = through_chain(els, axis, order[0], all_el, grids, prm, layout)
        if placed is not None:
            layout.add_chain(placed)
            out.append(placed)
        else:
            for e in els:
                if e.label not in failed:
                    failed.append(e.label)

    def summary(labels, reason):
        if not labels:
            return
        shown = u", ".join(labels[:6])
        if len(labels) > 6:
            shown += u" … (+%d)" % (len(labels) - 6)
        plan.skipped.append((u"элементов: %d" % len(labels), u"%s (%s)" % (reason, shown)))

    summary(failed, u"локальные размеры не поместились рядом с элементом без пересечений — поставьте вручную")
    summary(disabled, u"внутренние элементы не размечены, т.к. DIM_INTERIOR = False")
    return out


# ---------------------------------------------------------------------
#  Выравнивание соседних цепочек по одной линии
# ---------------------------------------------------------------------

def harmonize(chains, layout, prm):
    tol = prm.mm(prm.snap_paper)
    by_side = {}
    for ch in chains:
        if ch.kind in ('elements', 'satellite'):
            by_side.setdefault(ch.side, []).append(ch)
    for side, lst in by_side.items():
        out = SIDE_OUT[side]
        lst = sorted(lst, key=lambda c: c.line * out)
        i = 0
        while i < len(lst):
            grp = [lst[i]]
            j = i + 1
            while j < len(lst) and abs(lst[j].line - grp[-1].line) <= tol:
                grp.append(lst[j])
                j += 1
            i = j
            if len(grp) < 2:
                continue
            # выравниваем только цепочки, которые не перекрываются вдоль оси (стоят «рядом», а не «друг над другом»)
            target = grp[-1].line
            for ch in grp:
                if abs(ch.line - target) < 1e-6 or ch.is_global:
                    continue
                overl = False
                for o in grp:
                    if o is ch:
                        continue
                    a0, a1 = ch.rng()
                    b0, b1 = o.rng()
                    if a0 < b1 and b0 < a1:
                        overl = True
                        break
                if overl:
                    continue
                old_line = ch.line
                layout.remove_chain(ch)
                set_line(ch, target, prm)
                if layout.blocking(ch) != 0:
                    set_line(ch, old_line, prm)
                layout.add_chain(ch)


# ---------------------------------------------------------------------
#  Цепочки осей (глобальные, самые внешние)
# ---------------------------------------------------------------------

def grid_side(gs, axis, prm):
    """Сторона цепочки осей: там, где пузырьки осей (по большинству); если неясно — по настройкам (сверху / слева)."""
    s = sum(g.bubble_side for g in gs)
    if s > 0:
        out = 1
    elif s < 0:
        out = -1
    else:
        out = prm.grid_out_u if axis == 'u' else prm.grid_out_v
    if axis == 'u':
        return 'top' if out > 0 else 'bottom'
    return 'right' if out > 0 else 'left'


def select_main_grids(grids, prm, plan):
    """Основные оси: с видимым пузырьком на этом виде. Вспомогательные линии (без пузырька) в размерах не участвуют."""
    if GRID_EXCLUDE_REGEX:
        try:
            import re
            rx = re.compile(GRID_EXCLUDE_REGEX)
            kept = []
            dropped = []
            for g in grids:
                if rx.search(g.name or u""):
                    dropped.append(g)
                else:
                    kept.append(g)
            if dropped:
                plan.notes.append(u"Не учтены оси по имени (GRID_EXCLUDE_REGEX): %s" % u", ".join([g.name for g in dropped][:10]))
            grids = kept
        except Exception:
            pass
    if not prm.grid_bubble_only:
        return list(grids)
    used = []
    excluded = []
    for axis in ('u', 'v'):
        ag = [g for g in grids if g.axis == axis]
        main = [g for g in ag if g.has_bubble is not False]
        if len(main) >= 2 and len(main) < len(ag):
            used += main
            excluded += [g for g in ag if g.has_bubble is False]
        else:
            used += ag
    if excluded:
        names = [g.name for g in excluded]
        shown = u", ".join(names[:8]) + (u" … (+%d)" % (len(names) - 8) if len(names) > 8 else u"")
        plan.notes.append(u"Не учтены оси без видимого пузырька на этом виде (вспомогательные): %d шт. — %s. "
                          u"Чтобы включить их, поставьте GRID_BUBBLE_ONLY = False." % (len(names), shown))
    return used


def plan_grid_chains(grids, prm, layout, plan, skip_exists=None):
    out = []
    for axis, sides in AXES:
        gs = sorted([g for g in grids if g.axis == axis], key=lambda g: g.pos)
        gs = [g for i, g in enumerate(gs) if i == 0 or g.pos - gs[i - 1].pos > prm.coincide_tol]
        if len(gs) < 2:
            continue
        if skip_exists is not None and skip_exists(gs):
            plan.notes.append(u"цепочка осей (%s) уже есть на виде — пропущена" %
                              (u"по горизонтали" if axis == 'u' else u"по вертикали"))
            continue
        side = grid_side(gs, axis, prm)
        items = [RefItem(g.pos, g.ref, 'grid', g.name, None) for g in gs]
        ch = ChainPlan('grids', side, items, own=[], gids=[], inner=0.0)
        finalize_texts(ch, prm)
        e_el = layout.edge(side, True, False)
        e_zo = layout.edge(side, False, True)
        cands = []
        if e_el is not None:
            cands.append(e_el + ch.out * prm.mm(prm.first_row_paper))
        if e_zo is not None:
            cands.append(e_zo + ch.out * prm.mm(2.0))
        for o in layout.zones:
            if o.side == side and o.kind in ('elements', 'satellite', 'overall'):
                cands.append(o.line + ch.out * prm.mm(prm.row_step_paper))
        line = (max(cands) if ch.out > 0 else min(cands)) if cands else 0.0
        ch.inner = line - ch.out * prm.mm(2.0)
        set_line(ch, line, prm)
        layout.add_chain(ch)
        bub = [g for g in gs if g.bubble_side != 0]
        if bub:
            ends = [(g.hi if g.bubble_side > 0 else g.lo) for g in bub]
            far = (min(ends) if ch.out > 0 else max(ends))
            if (ch.out > 0 and ch.line >= far) or (ch.out < 0 and ch.line <= far):
                ch.warn.append(u"цепочка осей проходит за пузырьками — возможно, стоит удлинить оси на виде")
        out.append(ch)
        if prm.grid_overall and len(gs) >= 3:
            ov = ChainPlan('grids_overall', side, [items[0], items[-1]], own=[], gids=[], inner=ch.line + ch.out * ch.band)
            finalize_texts(ov, prm)
            set_line(ov, ch.line + ch.out * max(prm.mm(prm.row_step_paper), ch.band + prm.mm(2.0)), prm)
            layout.add_chain(ov)
            out.append(ov)
    return out


# ---------------------------------------------------------------------
#  Главная функция планировщика
# ---------------------------------------------------------------------

def _global_chains(elems, grids, prm, sel_centre):
    """Сквозные цепочки сторон: по две на ось (обе стороны), лишние (подмножества/одинаковые) отсеиваются."""
    groups = []
    for axis, sides in AXES:
        c = []
        for s in sides:
            runs, B = global_side_items(elems, s, grids, prm)
            for it in runs:
                ch = ChainPlan('elements', s, it, own=[id(e) for e in elems], gids=[0], inner=B)
                ch.weight = 1e18
                ch.is_global = True
                finalize_texts(ch, prm)
                c.append(ch)
        # участки одной стороны не мешают друг другу: сравниваем по сторонам только когда по одному участку
        by_side = {}
        for ch in c:
            by_side.setdefault(ch.side, []).append(ch)
        if len(by_side) == 2 and all(len(v) == 1 for v in by_side.values()):
            nsrc = []
            for ch in c:
                ids = set()
                for it in ch.items:
                    for s in it.srcs:
                        ids.add(id(s))
                nsrc.append(len(ids))
            if min(nsrc) >= GLOBAL_BOTH_MIN_ELEMS:
                # большой план: размеры ставят с обеих сторон, даже если числа совпадают (ГОСТ 2.307 п.2.5 допускает повторы)
                for ch in c:
                    groups.append((sel_centre, axis, [ch]))
            else:
                groups.append((sel_centre, axis, c))
        else:
            for ch in c:
                groups.append((sel_centre, axis, [ch]))
    return select_candidates(groups, prm, sel_centre)


def _try_place(ch, prm, layout, plan, placed, what):
    ok = place_chain(ch, prm, layout)
    if not ok and ch.alt is not None:
        alt = ch.alt
        if place_chain(alt, prm, layout):
            ch, ok = alt, True
    if not ok:
        if not prm.force_blocked:
            plan.skipped.append((what(ch), u"нет места без пересечений — поставьте вручную"))
            return None
        ch.warn.append(u"не нашлось свободного места без пересечений")
    layout.add_chain(ch)
    placed.append(ch)
    return ch


def add_inter_faces(elems):
    """Стены с проёмами: торцы проёмов (внутренние грани) добавляются к граням стены, чтобы размеры шли по проёмам.
    Идемпотентно (повторный вызов ничего не добавляет)."""
    for e in elems:
        if e.kind != u"Wall":
            continue
        for (inter, faces) in ((e.inter_u, e.faces_u), (e.inter_v, e.faces_v)):
            for it in inter:
                p, r = it[0], it[1]
                if any(abs(p - q) <= 1.0 for (q, rr) in faces):
                    continue
                faces.append((p, r))
            faces.sort(key=lambda f: f[0])


def plan_all(elems, grids_all, prm, grid_exists=None, fixed=None):
    """Элементы + оси -> список цепочек (Plan). fixed — прямоугольники уже существующих размеров (препятствия)."""
    plan = Plan()
    if not elems:
        return plan
    if WALL_INTER_FACES:
        add_inter_faces(elems)
    grids = select_main_grids(grids_all, prm, plan)
    clusters = build_clusters(elems, prm.cluster_gap)
    for c in clusters:
        c.classify(prm.facade_tol)
    plan.clusters = clusters
    sel_centre = ((min(e.u0 for e in elems) + max(e.u1 for e in elems)) / 2.0,
                  (min(e.v0 for e in elems) + max(e.v1 for e in elems)) / 2.0)

    layout = Layout(prm)
    layout.add_elems(elems)
    layout.fixed = list(fixed or [])

    def what(ch):
        return u"цепочка %s: %s" % (SIDE_RU.get(ch.side, ch.side), describe_chain(ch))

    placed = []
    served = {}
    # 1) сквозные цепочки сторон всего выбранного (как рисует человек: одна линия вдоль ряда/колонны)
    if prm.global_chains and len(elems) >= 2:
        gch = _global_chains(elems, grids, prm, sel_centre)
        for ch in gch:
            _try_place(ch, prm, layout, plan, placed, what)
        served = build_served(placed)

    # 2) цепочки по контуру групп (зданий) — только то, чего нет в сквозных
    gbound = {}
    for ch in placed:
        if ch.is_global:
            gbound[ch.side] = ch.inner
    groups = collect_candidates(clusters, grids, prm, served if placed else None, gbound)
    chosen = select_candidates(groups, prm, sel_centre)
    chosen = merge_chains(chosen, prm)
    chosen.sort(key=lambda c: (-len(c.items), -c.weight))
    for ch in chosen:
        _try_place(ch, prm, layout, plan, placed, what)

    # 3) локальные цепочки для граней, не попавших никуда
    sats = plan_satellites(clusters, grids, prm, layout, placed, plan)
    placed += sats

    if prm.align:
        harmonize(placed, layout, prm)

    extra = []
    if prm.group_overall:
        for ch in list(placed):
            if ch.kind == 'elements' and len(ch.items) > 3:
                ov = add_overall(ch, prm)
                layout.add_chain(ov)
                extra.append(ov)

    plan.chains = placed + extra
    if prm.grid_chain:
        plan.chains += plan_grid_chains(grids, prm, layout, plan, grid_exists)
    refine_texts(plan.chains, elems, prm, grids_all)
    return plan


def describe_chain(ch):
    """Текст цепочки для лога: «200 · 20 · 2530 ...»."""
    vals = []
    for i in range(len(ch.items) - 1):
        vals.append(str(int(round(ch.items[i + 1].pos - ch.items[i].pos))))
    return u" · ".join(vals)


# =====================================================================
#  АДАПТЕР REVIT  (работает только внутри Revit / pyRevit)
# =====================================================================

NORMAL_COS = 0.995           # грань «параллельна» оси, если косинус угла не меньше (~5,7 градусов)
FACE_POS_TOL_MM = 2.0        # грани в пределах этого допуска от крайней считаются «крайними»


def exc_text(ex):
    try:
        return u"%s" % ex
    except Exception:
        try:
            return repr(ex)
        except Exception:
            return u"ошибка"


def eid_int(eid):
    """Число из ElementId (Revit 2024+: .Value, раньше: .IntegerValue)."""
    try:
        return int(eid.Value)
    except Exception:
        return int(eid.IntegerValue)


def fold_angle(a):
    """Привести угол к диапазону (-45°, 45°] — оси ортогональной сетки."""
    q = math.pi / 2.0
    a = a % q
    if a > math.pi / 4.0:
        a -= q
    return a


class Frame(object):
    """Локальная система координат (u, v), повёрнутая на угол theta; координаты в мм."""

    def __init__(self, theta):
        if abs(theta) < 1e-6:
            theta = 0.0
        self.theta = theta
        self.c = math.cos(theta)
        self.s = math.sin(theta)

    def to_local_ft(self, x, y):
        """Футы мира -> мм локальной системы."""
        return ((x * self.c + y * self.s) * FT_MM, (-x * self.s + y * self.c) * FT_MM)

    def to_local_vec(self, x, y):
        return (x * self.c + y * self.s, -x * self.s + y * self.c)

    def to_world_ft(self, u, v):
        """мм локальной системы -> футы мира."""
        return ((u * self.c - v * self.s) / FT_MM, (u * self.s + v * self.c) / FT_MM)


def detect_theta(angles, view_phi):
    """Угол основного направления по списку углов линий (оси/стены): самое частое, ближайшее к «вправо» вида."""
    rels = [fold_angle(a - view_phi) for a in angles]
    if not rels:
        return view_phi
    best, best_cnt = None, -1
    tol = math.radians(0.5)
    for r in rels:
        mem = [x for x in rels if abs(x - r) <= tol]
        if len(mem) > best_cnt or (len(mem) == best_cnt and abs(r) < abs(best)):
            best, best_cnt = r, len(mem)
    mem = [x for x in rels if abs(x - best) <= tol]
    return view_phi + sum(mem) / float(len(mem))


if IN_REVIT:
    clr.AddReference("RevitAPI")
    clr.AddReference("RevitAPIUI")

    from Autodesk.Revit.DB import (
        FilteredElementCollector, BuiltInCategory, BuiltInParameter,
        Dimension, DimensionType, Grid, Wall, FamilyInstance,
        XYZ, Line, Reference, ReferenceArray,
        ElementId, Transaction, TransactionGroup,
        Options, ViewPlan, PlanarFace, Solid, GeometryInstance,
        FailureProcessingResult, IFailuresPreprocessor,
        DatumEnds, ElementTypeGroup,
    )
    try:
        from Autodesk.Revit.DB import DimensionStyleType
    except Exception:
        DimensionStyleType = None
    from Autodesk.Revit.UI.Selection import ObjectType, ISelectionFilter
    from pyrevit import forms, script

    doc = __revit__.ActiveUIDocument.Document
    uidoc = __revit__.ActiveUIDocument
    view = doc.ActiveView
    output = script.get_output()

    def category_ids():
        res = set()
        for name in INCLUDE_CATEGORIES:
            try:
                res.add(int(getattr(BuiltInCategory, name)))
            except Exception:
                pass
        return res

    class DimFailureSwallower(IFailuresPreprocessor):
        """Вместо диалога ошибок удаляет проблемные размеры, предупреждения гасит."""

        def __init__(self):
            self.had_errors = []

        def PreprocessFailures(self, failuresAccessor):
            failures = failuresAccessor.GetFailureMessages()
            for f in failures:
                try:
                    sev = f.GetSeverity()
                    desc = f.GetDescriptionText()
                    if sev == sev.Error:
                        self.had_errors.append(desc)
                        ids = f.GetFailingElementIds()
                        if ids and ids.Count > 0:
                            failuresAccessor.DeleteElements(ids)
                        else:
                            failuresAccessor.ResolveFailure(f)
                    elif sev == sev.Warning:
                        failuresAccessor.DeleteWarning(f)
                except Exception:
                    try:
                        failuresAccessor.ResolveFailure(f)
                    except Exception:
                        pass
            return FailureProcessingResult.Continue

    class PickFilter(ISelectionFilter):
        """В рамку попадают только оси и элементы нужных категорий."""

        def __init__(self, cat_ids):
            self.cat_ids = cat_ids

        def AllowElement(self, e):
            try:
                if isinstance(e, Grid):
                    return True
                c = e.Category
                if c is None:
                    return False
                return eid_int(c.Id) in self.cat_ids
            except Exception:
                return False

        def AllowReference(self, ref, point):
            return False

    # -----------------------------------------------------------------
    #  Ссылки на грани и оси
    # -----------------------------------------------------------------

    def symbol_to_instance_ref(sym_ref, instance):
        """Ссылка из GetSymbolGeometry() -> ссылка экземпляра (в stable-представлении меняем id типа на id экземпляра).

        Из символа: "{typeId}:1:RVTLINK/{грань}"  ->  для экземпляра: "{instanceId}:1:RVTLINK/{грань}"
        """
        try:
            stable = sym_ref.ConvertToStableRepresentation(doc)
            colon_idx = stable.index(":")
            new_stable = str(eid_int(instance.Id)) + stable[colon_idx:]
            return Reference.ParseFromStableRepresentation(doc, new_stable)
        except Exception:
            return None

    def get_grid_ref(grid):
        try:
            opt = Options()
            opt.ComputeReferences = True
            opt.IncludeNonVisibleObjects = True
            opt.View = view
            geo = grid.get_Geometry(opt)
            if geo:
                for item in geo:
                    if isinstance(item, Line) and item.Reference:
                        return item.Reference
            crv = grid.Curve
            if crv and crv.Reference:
                return crv.Reference
        except Exception:
            pass
        return None

    def element_label(e):
        try:
            cname = e.Category.Name if e.Category else u"Элемент"
        except Exception:
            cname = u"Элемент"
        return u"%s [%d]" % (cname, eid_int(e.Id))

    def scan_geometry(e, fr, nonvisible, is_family):
        """Обходит геометрию элемента: точки контура и плоские грани, параллельные осям (pos, ref, площадь)."""
        opt = Options()
        opt.ComputeReferences = True
        opt.IncludeNonVisibleObjects = nonvisible
        opt.View = view
        geo = e.get_Geometry(opt)
        pts = []
        fu = []
        fv = []
        if not geo:
            return pts, fu, fv

        def take_solid(sol, xf, family):
            for edge in sol.Edges:
                try:
                    crv = edge.AsCurve()
                    for k in (0, 1):
                        p = crv.GetEndPoint(k)
                        if xf is not None:
                            p = xf.OfPoint(p)
                        pts.append(fr.to_local_ft(p.X, p.Y))
                except Exception:
                    continue
            for face in sol.Faces:
                try:
                    if not isinstance(face, PlanarFace):
                        continue
                    ref = face.Reference
                    if ref is None:
                        continue
                    n = face.FaceNormal
                    o = face.Origin
                    if xf is not None:
                        n = xf.OfVector(n)
                        o = xf.OfPoint(o)
                    nu, nv = fr.to_local_vec(n.X, n.Y)
                    pu, pv = fr.to_local_ft(o.X, o.Y)
                    if abs(nu) < NORMAL_COS and abs(nv) < NORMAL_COS:
                        continue
                    if family:
                        ref = symbol_to_instance_ref(ref, e)
                        if ref is None:
                            continue
                    try:
                        area = face.Area
                    except Exception:
                        area = 0.0
                    if abs(nu) >= NORMAL_COS:
                        fu.append((pu, ref, area))
                    else:
                        fv.append((pv, ref, area))
                except Exception:
                    continue

        for item in geo:
            try:
                if isinstance(item, GeometryInstance):
                    xf = item.Transform
                    if is_family:
                        sym = item.GetSymbolGeometry()
                        if not sym:
                            continue
                        for si in sym:
                            if isinstance(si, Solid) and si.Faces.Size > 0:
                                take_solid(si, xf, True)
                    else:
                        inst = item.GetInstanceGeometry()
                        if inst:
                            for si in inst:
                                if isinstance(si, Solid) and si.Faces.Size > 0:
                                    take_solid(si, None, False)
                elif isinstance(item, Solid) and item.Faces.Size > 0:
                    take_solid(item, None, False)
            except Exception:
                continue
        return pts, fu, fv

    def dedupe_faces(faces):
        """[(pos, ref, area)] -> [(pos, ref)] без дублей по позиции (остаётся грань с большей площадью)."""
        faces = sorted(faces, key=lambda f: f[0])
        groups = []
        for f in faces:
            if groups and abs(f[0] - groups[-1][-1][0]) <= FACE_POS_TOL_MM:
                groups[-1].append(f)
            else:
                groups.append([f])
        out = []
        for g in groups:
            best = g[0]
            for f in g:
                if f[2] > best[2]:
                    best = f
            out.append((best[0], best[1]))
        return out

    def inter_faces(faces, lo, hi):
        """Внутренние плоские грани [(pos, ref, area)] (торцы проёмов и т.п.), по одной на позицию (с наибольшей площадью)."""
        cand = [f for f in faces if lo + INTER_MIN_MM < f[0] < hi - INTER_MIN_MM]
        cand.sort(key=lambda f: f[0])
        groups = []
        for f in cand:
            if groups and abs(f[0] - groups[-1][-1][0]) <= FACE_POS_TOL_MM:
                groups[-1].append(f)
            else:
                groups.append([f])
        out = []
        for g in groups[:12]:
            best = g[0]
            for f in g:
                if f[2] > best[2]:
                    best = f
            out.append((best[0], best[1], best[2]))
        return out

    def read_element(e, fr):
        """Элемент -> ElemInfo в локальной системе или (None, причина)."""
        is_family = isinstance(e, FamilyInstance)
        pts, fu, fv = scan_geometry(e, fr, False, is_family)
        if not pts and not fu and not fv:
            pts, fu, fv = scan_geometry(e, fr, True, is_family)
            if not pts and not fu and not fv:
                return None, u"нет геометрии на этом виде"
        if not fu and not fv:
            return None, u"нет плоских граней, параллельных осям сетки (повёрнут или криволинейный)"
        if pts:
            u0 = min(p[0] for p in pts)
            u1 = max(p[0] for p in pts)
            v0 = min(p[1] for p in pts)
            v1 = max(p[1] for p in pts)
        else:
            us = [x[0] for x in fu]
            vs = [x[0] for x in fv]
            if not us or not vs:
                return None, u"не удалось определить габариты"
            u0, u1, v0, v1 = min(us), max(us), min(vs), max(vs)
        if (u1 - u0) < MIN_ELEMENT_MM or (v1 - v0) < MIN_ELEMENT_MM:
            return None, u"слишком мал (< %d мм)" % int(MIN_ELEMENT_MM)

        def extremes(faces, lo, hi):
            out = []
            for target in (lo, hi):
                best = None
                for (pos, ref, area) in faces:
                    if abs(pos - target) <= FACE_POS_TOL_MM:
                        if best is None or area > best[2]:
                            best = (pos, ref, area)
                if best is not None:
                    out.append((best[0], best[1]))
            return out

        def intermediates(faces, lo, hi):
            cand = [f for f in faces if lo + INTER_MIN_MM < f[0] < hi - INTER_MIN_MM]
            cand.sort(key=lambda f: f[0])
            groups = []
            for f in cand:
                if groups and abs(f[0] - groups[-1][-1][0]) <= FACE_POS_TOL_MM:
                    groups[-1].append(f)
                else:
                    groups.append([f])
            out = []
            for g in groups[:INTER_MAX_PER_AXIS]:
                best = g[0]
                for f in g:
                    if f[2] > best[2]:
                        best = f
                out.append((best[0], best[1]))
            return out

        faces_u = extremes(fu, u0, u1)
        faces_v = extremes(fv, v0, v1)
        if len(faces_u) < 2 or len(faces_v) < 2:
            # не хватает граней на габаритных плоскостях: добавляем невидимую геометрию
            try:
                p2, fu2, fv2 = scan_geometry(e, fr, True, is_family)
                fu = fu + fu2
                fv = fv + fv2
                faces_u = extremes(fu, u0, u1)
                faces_v = extremes(fv, v0, v1)
            except Exception:
                pass
        if is_family and INTERMEDIATE_FACES:
            faces_u = faces_u + intermediates(fu, u0, u1)
            faces_v = faces_v + intermediates(fv, v0, v1)
        if not faces_u and not faces_v:
            return None, u"нет граней на габаритных плоскостях"
        info = ElemInfo(str(eid_int(e.Id)), element_label(e), u"Wall" if isinstance(e, Wall) else u"Column",
                        u0, u1, v0, v1, faces_u, faces_v, e)
        info.all_u = dedupe_faces(fu)
        info.all_v = dedupe_faces(fv)
        if info.kind == u"Wall":
            info.inter_u = inter_faces(fu, u0, u1)
            info.inter_v = inter_faces(fv, v0, v1)
        return info, None

    def recover_faces(elems):
        """Торец стены, срезанный соединением геометрии, не имеет грани со ссылкой. Берём копланарную грань соседа
        (в местах соединения стены лежат заподлицо). Возвращает число восстановленных граней."""
        tol = RECOVER_FACE_TOL_MM
        fixed = 0
        for e in elems:
            for axis in ('u', 'v'):
                lo, hi = (e.u0, e.u1) if axis == 'u' else (e.v0, e.v1)
                faces = e.faces_u if axis == 'u' else e.faces_v
                for target in (lo, hi):
                    if any(abs(p - target) <= FACE_POS_TOL_MM for (p, r) in faces):
                        continue
                    best = None
                    for o in elems:
                        if o is e:
                            continue
                        olo, ohi = (o.u0, o.u1) if axis == 'u' else (o.v0, o.v1)
                        if abs(olo - target) > tol and abs(ohi - target) > tol:
                            continue
                        for (p, r) in (o.all_u if axis == 'u' else o.all_v):
                            d = abs(p - target)
                            if d <= tol and (best is None or d < best[0]):
                                best = (d, p, r)
                    if best is None:
                        continue
                    faces.append((best[1], best[2]))
                    if axis == 'u':
                        if target == lo:
                            e.u0 = min(e.u0, best[1]) if best[1] < e.u0 else e.u0
                        else:
                            e.u1 = max(e.u1, best[1]) if best[1] > e.u1 else e.u1
                    else:
                        if target == lo:
                            e.v0 = min(e.v0, best[1]) if best[1] < e.v0 else e.v0
                        else:
                            e.v1 = max(e.v1, best[1]) if best[1] > e.v1 else e.v1
                    fixed += 1
        return fixed

    def read_grid(g, fr):
        """Ось -> GridInfo или (None, причина)."""
        try:
            crv = g.Curve
            if not isinstance(crv, Line):
                return None, u"не прямая (дуга/многосегментная)"
            p0 = crv.GetEndPoint(0)
            p1 = crv.GetEndPoint(1)
            u0, v0 = fr.to_local_ft(p0.X, p0.Y)
            u1, v1 = fr.to_local_ft(p1.X, p1.Y)
            du, dv = u1 - u0, v1 - v0
            length = math.hypot(du, dv)
            if length < 1.0:
                return None, u"нулевая длина"
            ref = get_grid_ref(g)
            if ref is None:
                return None, u"не удалось получить ссылку"
            if abs(dv) / length >= NORMAL_COS:
                axis, pos = 'u', (u0 + u1) / 2.0
                lo, hi = min(v0, v1), max(v0, v1)
                perp0, perp1 = v0, v1
            elif abs(du) / length >= NORMAL_COS:
                axis, pos = 'v', (v0 + v1) / 2.0
                lo, hi = min(u0, u1), max(u0, u1)
                perp0, perp1 = u0, u1
            else:
                return None, u"не параллельна осям основной сетки"
            side = 0
            has_bubble = None
            try:
                b0 = bool(g.IsBubbleVisibleInView(DatumEnds.End0, view))
                b1 = bool(g.IsBubbleVisibleInView(DatumEnds.End1, view))
                has_bubble = bool(b0 or b1)
                # какой конец кривой Grid.Curve соответствует DatumEnds.End0 — зависит от модели/вида (см. BUBBLE_END0_IS_P0)
                ends = []
                if b0:
                    ends.append('p0' if BUBBLE_END0_IS_P0 else 'p1')
                if b1:
                    ends.append('p1' if BUBBLE_END0_IS_P0 else 'p0')
                if len(ends) == 1:
                    pb, po = (perp0, perp1) if ends[0] == 'p0' else (perp1, perp0)
                    side = 1 if pb > po else -1
            except Exception:
                side = 0
                has_bubble = None
            return GridInfo(str(eid_int(g.Id)), g.Name, axis, pos, ref, lo, hi, side, g, has_bubble), None
        except Exception as ex:
            return None, exc_text(ex)

    # -----------------------------------------------------------------
    #  Тип размера
    # -----------------------------------------------------------------

    def linear_dim_types():
        res = []
        try:
            for t in FilteredElementCollector(doc).OfClass(DimensionType):
                try:
                    if DimensionStyleType is not None and t.StyleType != DimensionStyleType.Linear:
                        continue
                    res.append(t)
                except Exception:
                    continue
        except Exception:
            pass
        return res

    def type_name(t):
        try:
            return t.Name
        except Exception:
            try:
                return t.get_Parameter(BuiltInParameter.SYMBOL_NAME_PARAM).AsString()
            except Exception:
                return u""

    def pick_dim_type(notes):
        """Тип из DIM_TYPE_NAME, иначе тип по умолчанию для линейных размеров."""
        want = (DIM_TYPE_NAME or u"").strip()
        if want:
            for t in linear_dim_types():
                if type_name(t) == want:
                    return t
            notes.append(u"Тип размера «%s» не найден — использован тип по умолчанию." % want)
        try:
            tid = doc.GetDefaultElementTypeId(ElementTypeGroup.LinearDimensionType)
            t = doc.GetElement(tid)
            if t is not None:
                return t
        except Exception:
            pass
        return None

    def read_type_metrics(dt, prm):
        """Высота цифр и коэффициент ширины берём из типа размера (иначе — из настроек)."""
        if dt is None:
            return
        try:
            p = dt.get_Parameter(BuiltInParameter.TEXT_SIZE)
            if p is not None:
                h = p.AsDouble() * FT_MM
                if 1.0 <= h <= 10.0:
                    prm.text_h_paper = h
        except Exception:
            pass
        try:
            p = dt.get_Parameter(BuiltInParameter.TEXT_WIDTH_SCALE)
            if p is not None:
                w = p.AsDouble()
                if 0.3 <= w <= 3.0:
                    prm.width_factor = w
        except Exception:
            pass

    def audit_dim_type(dt):
        """Предупреждения, если тип размера не соответствует ГОСТ 2.307 (засечки 45°)."""
        msgs = []
        if dt is None:
            return msgs
        try:
            p = dt.get_Parameter(BuiltInParameter.DIM_STYLE_TICK_MARK)
            if p is not None:
                tid = p.AsElementId()
                if tid is None or eid_int(tid) <= 0:
                    msgs.append(u"В типе размера не задана засечка. По ГОСТ 2.307 п.3.5 на строительных чертежах — засечки под 45°.")
                else:
                    tm = doc.GetElement(tid)
                    name = (type_name(tm) if tm is not None else u"") or u""
                    low = name.lower()
                    ok = False
                    for k in (u"засечк", u"диагонал", u"diagonal", u"tick", u"slash", u"наклон"):
                        if k in low:
                            ok = True
                    if not ok:
                        msgs.append(u"Тип размера использует «%s» — это не засечка. По ГОСТ 2.307 п.3.5 нужны засечки под 45° "
                                    u"(задайте их в свойствах типа размера или укажите DIM_TYPE_NAME)." % name)
        except Exception:
            pass
        return msgs

    # -----------------------------------------------------------------
    #  Создание размеров
    # -----------------------------------------------------------------

    def scan_existing_dims(fr, prm):
        """Размеры, уже стоящие на виде: прямоугольники-препятствия в локальных координатах (по габаритам размера),
        наборы ссылок (чтобы не дублировать точно такие же) и наборы id элементов (для цепочек осей)."""
        rects = []
        rep_sets = []
        id_sets = []
        m = prm.mm(2.0)
        try:
            col = FilteredElementCollector(doc, view.Id).OfClass(Dimension)
        except Exception:
            return rects, rep_sets, id_sets
        for d in col:
            try:
                refs = [r for r in d.References]
            except Exception:
                refs = []
            reps = None
            if refs:
                id_sets.append(set(eid_int(r.ElementId) for r in refs))
                try:
                    reps = frozenset(r.ConvertToStableRepresentation(doc) for r in refs)
                    rep_sets.append(reps)
                except Exception:
                    reps = None
            try:
                bb = d.get_BoundingBox(view)
                if bb is None:
                    continue
                pts = [fr.to_local_ft(x, y) for x in (bb.Min.X, bb.Max.X) for y in (bb.Min.Y, bb.Max.Y)]
                rects.append(((min(p[0] for p in pts) - m, min(p[1] for p in pts) - m,
                               max(p[0] for p in pts) + m, max(p[1] for p in pts) + m), reps))
            except Exception:
                continue
        return rects, rep_sets, id_sets

    def make_grid_exists_checker(id_sets):
        """Есть ли на виде размер, который уже ссылается на все оси цепочки ."""
        def exists(gs):
            want = set()
            for g in gs:
                try:
                    want.add(eid_int(g.element.Id))
                except Exception:
                    return False
            for s in id_sets:
                if want <= s:
                    return True
            return False
        return exists

    def chain_reps(ch):
        try:
            return frozenset(it.ref.ConvertToStableRepresentation(doc) for it in ch.items)
        except Exception:
            return None

    def create_dimension(ch, fr, dim_type):
        ra = ReferenceArray()
        for it in ch.items:
            ra.Append(it.ref)
        a0 = ch.items[0].pos
        a1 = ch.items[-1].pos
        if ch.axis == 'u':
            x0, y0 = fr.to_world_ft(a0, ch.line)
            x1, y1 = fr.to_world_ft(a1, ch.line)
        else:
            x0, y0 = fr.to_world_ft(ch.line, a0)
            x1, y1 = fr.to_world_ft(ch.line, a1)
        ln = Line.CreateBound(XYZ(x0, y0, 0), XYZ(x1, y1, 0))
        if dim_type is not None:
            return doc.Create.NewDimension(view, ln, ra, dim_type)
        return doc.Create.NewDimension(view, ln, ra)

    def dim_segments(dim):
        """Список «сегментов» размера; для размера из одного сегмента — сам размер."""
        try:
            segs = list(dim.Segments)
            if segs:
                return segs
        except Exception:
            pass
        return [dim]

    def try_enable_leader(dim):
        """Включить выноску у размера (если в этой версии Revit есть такой параметр экземпляра)."""
        for name in ("DIM_LEADER", "DIM_LEADER_TYPE"):
            try:
                bip = getattr(BuiltInParameter, name, None)
                if bip is None:
                    continue
                p = dim.get_Parameter(bip)
                if p is not None and not p.IsReadOnly:
                    p.Set(1)
                    return True
            except Exception:
                continue
        return False

    def adjust_texts(ch, fr, prm, stats):
        """Перенести числа малых сегментов на выноски/за конец цепочки (по плану планировщика)."""
        dim = ch.dim
        n = len(ch.items) - 1
        need = [i for i in range(n) if ch.texts[i][0] != 0 or abs(ch.texts[i][1]) > 0.5]
        if not need:
            return
        segs = dim_segments(dim)
        if len(segs) != n:
            stats['mismatch'] += 1
            return
        keyed = []
        for s in segs:
            try:
                tp = s.TextPosition
                u, v = fr.to_local_ft(tp.X, tp.Y)
                keyed.append((u if ch.axis == 'u' else v, s))
            except Exception:
                stats['mismatch'] += 1
                return
        keyed.sort(key=lambda t: t[0])
        sc = prm.scale
        h = prm.text_h_paper
        dflt_sign = 1.0 if ch.axis == 'u' else -1.0
        moved_any = False
        for i in need:
            lvl, sh = ch.texts[i]
            s = keyed[i][1]
            try:
                if not s.IsTextPositionAdjustable():
                    stats['not_adjustable'] += 1
                    continue
                tp = s.TextPosition
                u, v = fr.to_local_ft(tp.X, tp.Y)
                if ch.axis == 'u':
                    along, perp = u, v
                else:
                    along, perp = v, u
                along += sh
                if lvl >= 1:
                    default_c = ch.line + dflt_sign * (T0 + h / 2.0) * sc
                    target_c = ch.line + ch.out * (level_d(prm, lvl) + h / 2.0) * sc
                    perp += (target_c - default_c)
                if ch.axis == 'u':
                    nu, nv = along, perp
                else:
                    nu, nv = perp, along
                x, y = fr.to_world_ft(nu, nv)
                s.TextPosition = XYZ(x, y, tp.Z)
                stats['moved'] += 1
                moved_any = True
            except Exception:
                stats['not_adjustable'] += 1
        if moved_any:
            if try_enable_leader(dim):
                stats['leader_on'] += 1
            else:
                stats['leader_unknown'] += 1

    def dim_alive(dim):
        try:
            return dim is not None and dim.IsValidObject and doc.GetElement(dim.Id) is not None
        except Exception:
            return False

    # -----------------------------------------------------------------
    #  Отчёт
    # -----------------------------------------------------------------

    SIDE_NAMES = {'top': u"сверху", 'bottom': u"снизу", 'left': u"слева", 'right': u"справа"}
    KIND_NAMES = {'elements': u"цепочка по элементам", 'satellite': u"локальная цепочка", 'overall': u"общий габарит",
                  'grids': u"цепочка осей", 'grids_overall': u"габарит осей"}

    def print_report(plan, stats, prm, dt_name, notes, n_alive):
        output.print_md(u"## Размеры по ГОСТ 2.307-2011 — результат")
        output.print_md(u"- Масштаб вида: **1:%d**, тип размера: **%s**, высота цифр: **%.1f мм**" %
                        (int(prm.scale), dt_name or u"по умолчанию", prm.text_h_paper))
        output.print_md(u"- Групп элементов: **%d**, цепочек: **%d**, создано размеров: **%d**" %
                        (len(plan.clusters), len(plan.chains), n_alive))
        output.print_md(u"- Чисел вынесено на выноски/за концы: **%d**" % stats['moved'])
        if stats['exists']:
            output.print_md(u"- Уже были на виде (пропущены): **%d**" % stats['exists'])
        if stats['fail']:
            output.print_md(u"### Не удалось создать (%d)" % len(stats['fail']))
            for (what, why) in stats['fail']:
                output.print_md(u"- %s — %s" % (what, why))
        if stats['deleted']:
            output.print_md(u"- Revit сам удалил проблемных размеров при завершении: **%d**" % stats['deleted'])
        if stats['moved'] and not stats['leader_on']:
            notes.append(u"Числа малых размеров перенесены на свои места, но включить выноски автоматически не удалось. "
                         u"Если у них нет линий-выносок — включите выноску в свойствах размера/типа размера.")
        if stats['not_adjustable'] or stats['mismatch']:
            output.print_md(u"- Не удалось сдвинуть числа: **%d** (сегменты не поддерживают перенос) / "
                            u"не сопоставлены сегменты: **%d**" % (stats['not_adjustable'], stats['mismatch']))
        warns = [(ch, w) for ch in plan.chains for w in ch.warn]
        if warns or plan.skipped or notes or plan.notes:
            output.print_md(u"### Требует внимания")
            for n in notes + plan.notes:
                output.print_md(u"- %s" % n)
            for (label, why) in plan.skipped:
                output.print_md(u"- пропущен **%s**: %s" % (label, why))
            agg = {}
            order = []
            for (ch, w) in warns:
                if w.startswith(u"отступ от контура сжат"):
                    key = u"у %d цепочек отступ от контура сжат до 7–9 мм (между линиями ГОСТ допускает 7 мм)"
                    agg[key] = agg.get(key, 0) + 1
                    if key not in order:
                        order.append(key)
                    continue
                output.print_md(u"- %s (%s): %s" % (KIND_NAMES.get(ch.kind, ch.kind), SIDE_NAMES.get(ch.side, ch.side), w))
            for key in order:
                output.print_md(u"- " + (key % agg[key]))

    # -----------------------------------------------------------------
    #  main
    # -----------------------------------------------------------------

    # -----------------------------------------------------------------
    #  Окно параметров
    # -----------------------------------------------------------------

    def fmt_num(v):
        return (u"%g" % v)

    def show_settings_dialog(type_names):
        """Окно с параметрами запуска. Возвращает ({имя: значение}, имя_типа_размера) либо None, если нажата «Отмена»."""
        clr.AddReference("PresentationFramework")
        clr.AddReference("PresentationCore")
        clr.AddReference("WindowsBase")
        from System.Windows import (Window, Thickness, TextWrapping, HorizontalAlignment, VerticalAlignment,
                                    WindowStartupLocation, SizeToContent, SystemParameters, FontWeights,
                                    GridLength)
        from System.Windows.Controls import (StackPanel, CheckBox, TextBlock, TextBox, ComboBox, Button, ScrollViewer,
                                             DockPanel, Dock, Grid, ColumnDefinition, ScrollBarVisibility,
                                             Orientation, Separator)
        from System.Windows.Media import Brushes

        win = Window()
        win.Title = u"Размеры ГОСТ — параметры"
        win.Width = 640
        win.SizeToContent = SizeToContent.Height
        win.MaxHeight = SystemParameters.WorkArea.Height * 0.92
        win.WindowStartupLocation = WindowStartupLocation.CenterScreen
        win.FontSize = 13
        try:
            from System.Windows.Interop import WindowInteropHelper
            from System.Diagnostics import Process
            WindowInteropHelper(win).Owner = Process.GetCurrentProcess().MainWindowHandle
        except Exception:
            pass

        root = DockPanel()
        win.Content = root

        # --- нижняя панель кнопок ---
        bar = DockPanel()
        bar.Margin = Thickness(12, 8, 12, 12)
        DockPanel.SetDock(bar, Dock.Bottom)
        btn_reset = Button()
        btn_reset.Content = u"По умолчанию"
        btn_reset.Padding = Thickness(12, 4, 12, 4)
        DockPanel.SetDock(btn_reset, Dock.Left)
        bar.Children.Add(btn_reset)
        right = StackPanel()
        right.Orientation = Orientation.Horizontal
        right.HorizontalAlignment = HorizontalAlignment.Right
        btn_ok = Button()
        btn_ok.Content = u"Построить"
        btn_ok.IsDefault = True
        btn_ok.Padding = Thickness(18, 4, 18, 4)
        btn_ok.Margin = Thickness(0, 0, 8, 0)
        btn_cancel = Button()
        btn_cancel.Content = u"Отмена"
        btn_cancel.IsCancel = True
        btn_cancel.Padding = Thickness(18, 4, 18, 4)
        right.Children.Add(btn_ok)
        right.Children.Add(btn_cancel)
        bar.Children.Add(right)
        root.Children.Add(bar)

        err = TextBlock()
        err.Foreground = Brushes.Red
        err.TextWrapping = TextWrapping.Wrap
        err.Margin = Thickness(14, 0, 14, 0)
        DockPanel.SetDock(err, Dock.Bottom)
        root.Children.Add(err)

        # --- содержимое с прокруткой ---
        scroll = ScrollViewer()
        scroll.VerticalScrollBarVisibility = ScrollBarVisibility.Auto
        body = StackPanel()
        body.Margin = Thickness(14, 12, 14, 4)
        scroll.Content = body
        root.Children.Add(scroll)

        def heading(text, top=10):
            tb = TextBlock()
            tb.Text = text
            tb.FontWeight = FontWeights.Bold
            tb.FontSize = 14
            tb.Margin = Thickness(0, top, 0, 6)
            return tb

        def note(text, left=0):
            tb = TextBlock()
            tb.Text = text
            tb.Foreground = Brushes.Gray
            tb.FontSize = 11.5
            tb.TextWrapping = TextWrapping.Wrap
            tb.Margin = Thickness(left, 0, 0, 0)
            return tb

        intro = note(u"Значения по умолчанию подходят для большинства планов. Меняйте только то, что нужно. "
                     u"Расстояния «на бумаге» умножаются на масштаб вида.")
        intro.Margin = Thickness(0, 0, 0, 4)
        body.Children.Add(intro)

        # --- тип размера ---
        body.Children.Add(heading(u"Тип размера", 8))
        type_box = ComboBox()
        type_items = [u"По умолчанию в проекте"] + list(type_names)
        for t in type_items:
            type_box.Items.Add(t)
        sel = 0
        want = (DIM_TYPE_NAME or u"").strip()
        if want and want in type_names:
            sel = type_names.index(want) + 1
        type_box.SelectedIndex = sel
        body.Children.Add(type_box)
        body.Children.Add(note(u"Тип должен быть настроен под ГОСТ: засечка 45°, высота цифр 2,5–3,5 мм, число над линией."))

        # --- что строить ---
        body.Children.Add(heading(u"Что строить"))
        check_boxes = {}
        defaults_checks = {}
        for (name, title, hint) in UI_CHECKS:
            cb = CheckBox()
            cb.Content = title
            cb.FontWeight = FontWeights.SemiBold
            cb.IsChecked = bool(globals()[name])
            cb.Margin = Thickness(0, 4, 0, 0)
            body.Children.Add(cb)
            body.Children.Add(note(hint, 20))
            check_boxes[name] = cb
            defaults_checks[name] = bool(globals()[name])

        # --- расстояния и числа ---
        body.Children.Add(heading(u"Расстояния и числа"))
        boxes = {}
        defaults_num = {}
        for (name, title, hint, lo, hi, unit, is_int) in UI_NUMBERS:
            row = Grid()
            row.Margin = Thickness(0, 6, 0, 0)
            c0 = ColumnDefinition()
            c1 = ColumnDefinition()
            c1.Width = GridLength(170)
            row.ColumnDefinitions.Add(c0)
            row.ColumnDefinitions.Add(c1)
            left = StackPanel()
            t = TextBlock()
            t.Text = title
            t.FontWeight = FontWeights.SemiBold
            t.TextWrapping = TextWrapping.Wrap
            left.Children.Add(t)
            left.Children.Add(note(hint))
            left.Margin = Thickness(0, 0, 10, 0)
            Grid.SetColumn(left, 0)
            row.Children.Add(left)
            right_col = StackPanel()
            tbx = TextBox()
            tbx.Text = fmt_num(globals()[name])
            tbx.Width = 80
            tbx.HorizontalAlignment = HorizontalAlignment.Left
            tbx.Padding = Thickness(3, 2, 3, 2)
            right_col.Children.Add(tbx)
            right_col.Children.Add(note(u"%s  (от %s до %s)" % (unit, fmt_num(lo), fmt_num(hi))))
            right_col.VerticalAlignment = VerticalAlignment.Top
            Grid.SetColumn(right_col, 1)
            row.Children.Add(right_col)
            body.Children.Add(row)
            boxes[name] = (tbx, lo, hi, is_int, title)
            defaults_num[name] = fmt_num(globals()[name])

        result = {'ok': False}

        def on_ok(sender, args):
            vals = {}
            bad = None
            for (name, cb) in check_boxes.items():
                vals[name] = (cb.IsChecked == True)
            for (name, (tbx, lo, hi, is_int, title)) in boxes.items():
                tbx.BorderBrush = Brushes.Gray
                try:
                    v = float((tbx.Text or u"").strip().replace(u",", u"."))
                except ValueError:
                    v = None
                if v is None or v < lo or v > hi or (is_int and v != int(v)):
                    tbx.BorderBrush = Brushes.Red
                    if bad is None:
                        bad = u"\u00ab%s\u00bb: введите %s от %s до %s." % (
                            title, u"целое число" if is_int else u"число", fmt_num(lo), fmt_num(hi))
                else:
                    vals[name] = int(v) if is_int else v
            if bad:
                err.Text = bad
                return
            i = type_box.SelectedIndex
            result['values'] = vals
            result['type'] = u"" if i <= 0 else type_names[i - 1]
            result['ok'] = True
            win.Close()

        def on_reset(sender, args):
            for (name, cb) in check_boxes.items():
                cb.IsChecked = defaults_checks[name]
            for (name, (tbx, lo, hi, is_int, title)) in boxes.items():
                tbx.Text = defaults_num[name]
                tbx.BorderBrush = Brushes.Gray
            err.Text = u""
            type_box.SelectedIndex = sel

        btn_ok.Click += on_ok
        btn_reset.Click += on_reset
        win.ShowDialog()
        if not result['ok']:
            return None
        return result['values'], result['type']

    def main():
        if not isinstance(view, ViewPlan):
            forms.alert(u"Откройте план (этаж, потолок, конструкции) и запустите скрипт снова.", title=__title__)
            return

        cat_ids = category_ids()

        # --- выбор: заранее выделенное либо рамка ---
        selected = []
        try:
            pre = [doc.GetElement(i) for i in uidoc.Selection.GetElementIds()]
            pre = [e for e in pre if e is not None and (isinstance(e, Grid) or
                   (e.Category is not None and eid_int(e.Category.Id) in cat_ids))]
        except Exception:
            pre = []
        if pre:
            selected = pre
        else:
            try:
                refs = uidoc.Selection.PickObjects(
                    ObjectType.Element, PickFilter(cat_ids),
                    u"Выделите рамкой оси, стены и колонны, затем нажмите Enter")
            except Exception:
                return          # Esc
            selected = [doc.GetElement(r.ElementId) for r in refs]
        if not selected:
            forms.alert(u"Ничего не выбрано.", title=__title__)
            return

        grid_elems = []
        elem_objs = []
        seen = set()
        for e in selected:
            if e is None:
                continue
            i = eid_int(e.Id)
            if i in seen:
                continue
            seen.add(i)
            if isinstance(e, Grid):
                grid_elems.append(e)
                continue
            try:
                if e.Category is None or eid_int(e.Category.Id) not in cat_ids:
                    continue
                if isinstance(e, FamilyInstance) and e.SuperComponent is not None:
                    continue
            except Exception:
                continue
            elem_objs.append(e)
        if not elem_objs:
            forms.alert(u"В выборке нет стен и колонн.", title=__title__)
            return


        # --- параметры запуска (окно); при ошибке окна работаем с настройками по умолчанию ---
        try:
            names = sorted(set(type_name(t) for t in linear_dim_types()))
            res = show_settings_dialog(names)
        except Exception as ex:
            res = ({}, DIM_TYPE_NAME)
            output.print_md(u"- Окно параметров не открылось (%s) — использованы значения по умолчанию." % exc_text(ex))
        if res is None:
            return          # «Отмена»
        apply_ui_settings(res[0])
        globals()['DIM_TYPE_NAME'] = res[1]

        notes = []
        # --- локальная система координат: по осям, ближайшая к направлению «вправо» вида ---
        try:
            rd = view.RightDirection
            phi = math.atan2(rd.Y, rd.X)
        except Exception:
            phi = 0.0
        angles = []
        for g in grid_elems:
            try:
                d = g.Curve.Direction
                angles.append(math.atan2(d.Y, d.X))
            except Exception:
                pass
        if not angles:                       # осей нет — берём направления стен
            for e in elem_objs:
                try:
                    if isinstance(e, Wall):
                        d = e.Location.Curve.Direction
                        angles.append(math.atan2(d.Y, d.X))
                except Exception:
                    pass
        theta = detect_theta(angles, phi)
        fr = Frame(theta)
        if abs(theta - phi) > math.radians(0.01):
            notes.append(u"Оси повёрнуты относительно вида на %.2f° — размеры построены вдоль осей." %
                         math.degrees(theta - phi))

        grids = []
        for g in grid_elems:
            gi, why = read_grid(g, fr)
            if gi is None:
                try:
                    nm = g.Name
                except Exception:
                    nm = u"?"
                notes.append(u"Ось %s пропущена: %s" % (nm, why))
            else:
                grids.append(gi)

        elems = []
        skipped_pre = []
        for e in elem_objs:
            try:
                info, why = read_element(e, fr)
            except Exception as ex:
                info, why = None, exc_text(ex)
            if info is None:
                skipped_pre.append((element_label(e), why))
            else:
                elems.append(info)

        if not elems:
            forms.alert(u"Не удалось прочитать геометрию ни одного элемента (см. окно вывода).", title=__title__)
            for (lbl, why) in skipped_pre:
                output.print_md(u"- пропущен **%s**: %s" % (lbl, why))
            return

        # --- параметры вида и типа размера ---
        try:
            scale = int(view.Scale)
        except Exception:
            scale = 100
        prm = Params(scale)
        dim_type = pick_dim_type(notes)
        read_type_metrics(dim_type, prm)
        notes += audit_dim_type(dim_type)
        dt_name = type_name(dim_type) if dim_type is not None else u""

        # --- размеры, уже стоящие на виде: препятствия и «уже есть» ---
        fixed, ex_reps, ex_ids = scan_existing_dims(fr, prm)

        # --- торцы стен, срезанные соединением: берём копланарные грани соседей ---
        nrec = recover_faces(elems)
        if nrec:
            notes.append(u"Восстановлено граней у стен с соединением геометрии: %d (взяты копланарные грани соседних элементов)." % nrec)

        # --- план: сначала «чистый», чтобы узнать, какие размеры на виде уже есть (их прямоугольники — не помеха) ---
        grid_chk = make_grid_exists_checker(ex_ids)
        plan = plan_all(elems, grids, prm, grid_chk, None)
        if fixed:
            planned = set()
            for ch in plan.chains:
                rp = chain_reps(ch)
                if rp is not None:
                    planned.add(rp)
            rects = [r for (r, rp) in fixed if rp is None or rp not in planned]
            if rects:
                plan = plan_all(elems, grids, prm, grid_chk, rects)
        plan.skipped = skipped_pre + plan.skipped

        if not plan.chains:
            forms.alert(u"Нечего ставить: не нашлось ни одной цепочки.", title=__title__)
            return

        stats = {'moved': 0, 'not_adjustable': 0, 'mismatch': 0, 'fail': [], 'deleted': 0,
                 'leader_on': 0, 'leader_unknown': 0, 'exists': 0}
        failure_handler = DimFailureSwallower()
        tg = TransactionGroup(doc, u"Размеры ГОСТ")
        tg.Start()
        t = None
        try:
            t = Transaction(doc, u"Размеры по ГОСТ")
            opts = t.GetFailureHandlingOptions()
            opts.SetFailuresPreprocessor(failure_handler)
            t.SetFailureHandlingOptions(opts)
            t.Start()
            created = []
            for ch in plan.chains:
                what = u"%s (%s): %s" % (KIND_NAMES.get(ch.kind, ch.kind), SIDE_NAMES.get(ch.side, ch.side),
                                         describe_chain(ch))
                reps = chain_reps(ch)
                if reps is not None and reps in ex_reps:
                    stats['exists'] += 1          # точно такой размер уже стоит на виде
                    continue
                try:
                    dim = create_dimension(ch, fr, dim_type)
                except Exception as ex:
                    stats['fail'].append((what, exc_text(ex)))
                    continue
                if dim is None:
                    stats['fail'].append((what, u"Revit не создал размер"))
                    continue
                ch.dim = dim
                created.append(ch)
            doc.Regenerate()           # без регенерации TextPosition недоступен
            for ch in created:
                try:
                    adjust_texts(ch, fr, prm, stats)
                except Exception:
                    stats['not_adjustable'] += 1
            t.Commit()
            tg.Assimilate()
        except Exception as ex:
            try:
                if t is not None and t.HasStarted() and not t.HasEnded():
                    t.RollBack()
            except Exception:
                pass
            try:
                tg.RollBack()
            except Exception:
                pass
            forms.alert(u"Ошибка:\n%s" % exc_text(ex), title=__title__)
            return

        n_alive = 0
        for ch in plan.chains:
            if ch.dim is not None:
                if dim_alive(ch.dim):
                    n_alive += 1
                else:
                    stats['deleted'] += 1
        print_report(plan, stats, prm, dt_name, notes, n_alive)

    if __name__ == "__main__":
        main()
