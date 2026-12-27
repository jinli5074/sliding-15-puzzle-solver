"""Exact solver for the 4x4 sliding 15-puzzle (fewest single-tile slides).

Method
------
A* search (buckets ordered by f = g + h, deepest first inside a bucket)
guided by an additive (disjoint) pattern-database heuristic:

* The 15 tiles are split into three disjoint groups of five:
  {1,2,3,5,6}, {4,7,8,11,12} and {9,10,13,14,15}.
* For each group a table gives, for every placement of its five tiles,
  the fewest moves of those tiles that bring them home while the other
  tiles are ignored (they may be passed through freely).  A second
  per-group table is a bitmask over the blank cell: bit b is set when
  having the blank at cell b forces at least two extra moves of the
  group's tiles beyond that placement-only bound (the blank is cut off
  from where it is needed by the group's own tiles).  Adding 2 in that
  case is still a lower bound on the group's tile moves, because the
  exact blank-aware pattern distance is the placement bound plus an
  even number, and the bit records exactly when that number is >= 2.
* Every slide moves exactly one tile, which belongs to exactly one
  group, so the sum of the three group bounds never exceeds the number
  of slides still needed: the heuristic is admissible.  It is also
  consistent (one slide changes one group bound by at most one), so
  the first time A* generates the goal board its length is optimal,
  and no shorter solution can exist.
* The same three tables are read a second way on the transposed board
  (reflecting in the main diagonal maps the goal to itself and turns
  the partition into {1,2,5,6,9}, {10,11,13,14,15} and {3,4,7,8,12}).
  That reading is likewise an
  admissible, consistent bound, and the search uses the maximum of
  the two readings.

The tables were built offline by breadth-first search over each
group's abstract state space (placements of five tiles, with and
without the blank) and are stored in tables.txt as base64 of an
LZMA-compressed byte string: for each group, 16**5 placement-bound
bytes indexed by the five tile cells packed in nibbles, followed by
16**5 little-endian 16-bit blank masks in the same order.

Input/output: reads the single file in /input and writes the matching
file in /output (one answer per board, boards back to back with no
count).  With no /input directory it reads boards from standard input
and writes answers to standard output, which is handy for the sample.
"""

import array
import base64
import lzma
import os
import sys

GROUPS = ((1, 2, 3, 5, 6), (4, 7, 8, 11, 12), (9, 10, 13, 14, 15))

NEIGH = []
for _c in range(16):
    _r, _col = divmod(_c, 4)
    _ns = []
    if _r > 0:
        _ns.append(_c - 4)
    if _r < 3:
        _ns.append(_c + 4)
    if _col > 0:
        _ns.append(_c - 1)
    if _col < 3:
        _ns.append(_c + 1)
    NEIGH.append(tuple(_ns))
NEIGH = tuple(NEIGH)
SH = tuple(4 * c for c in range(16))
GOAL = sum(t << (4 * (t - 1)) for t in range(1, 16))


def load_tables():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "tables.txt")
    with open(path, "rb") as fh:
        data = lzma.decompress(base64.b64decode(fh.read()))
    tables = []
    off = 0
    for _ in range(3):
        base = data[off:off + 1048576]
        mask = array.array("H")
        mask.frombytes(data[off + 1048576:off + 3145728])
        tables.append((base, mask))
        off += 3145728
    return tables


TABLES = load_tables()

# A "reading" is one way of applying the three group tables: the plain
# partition, and the transposed (mirrored) partition.  For each reading
# and tile we record which group slot it belongs to, the nibble shift of
# its cell inside that group's table index, and the cell map of the
# reading (identity, or transpose).
def make_reading(sigma):
    inv = [0] * 16
    for i, v in enumerate(sigma):
        inv[v] = i
    info = [None] * 16
    for slot, group in enumerate(GROUPS):
        for i, g in enumerate(group):
            tile = sigma[g - 1] + 1
            info[tile] = (slot, 4 * i, tuple(inv))
    return info


READINGS = (
    make_reading(list(range(16))),
    make_reading([(c % 4) * 4 + c // 4 for c in range(16)]),
)

# INFO[(tile << 8) | (blank << 4) | neighbour] describes sliding `tile`
# from `neighbour` into `blank`, for both readings at once.  Node state
# packs the six group table indices into one integer (20 bits each) and
# the six group bound values into another (5 bits each); the fields
# below say where each reading's group index/value lives, how the index
# changes, which table to read, and which blank-mask bit to test.
INFO = [None] * (16 * 256)
for _tile in range(1, 16):
    _per = []
    for _r in range(2):
        _slot, _shift, _cmap = READINGS[_r][_tile]
        _per.append((_slot, _shift, _cmap, _r * 3 + _slot))
    for _blank in range(16):
        for _nb in NEIGH[_blank]:
            _fields = []
            _pack_delta = 0
            for _slot, _shift, _cmap, _k in _per:
                _d = (_cmap[_blank] - _cmap[_nb]) << _shift
                _base, _mask = TABLES[_slot]
                _fields += [20 * _k, _d, _base, _mask, 1 << _cmap[_nb], 5 * _k]
                _pack_delta += _d << (20 * _k)
            _fields.append(_pack_delta)
            INFO[(_tile << 8) | (_blank << 4) | _nb] = tuple(_fields)


def initial_state(board):
    pos = [0] * 16
    for cell, tile in enumerate(board):
        pos[tile] = cell
    idxpack = 0
    valpack = 0
    hs = []
    for r in range(2):
        info = READINGS[r]
        indices = [0, 0, 0]
        for tile in range(1, 16):
            slot, shift, cmap = info[tile]
            indices[slot] |= cmap[pos[tile]] << shift
        blank_coord = info[1][2][pos[0]]
        total = 0
        for slot in range(3):
            k = r * 3 + slot
            idxpack |= indices[slot] << (20 * k)
            base, mask = TABLES[slot]
            value = base[indices[slot]]
            if (mask[indices[slot]] >> blank_coord) & 1:
                value += 2
            valpack |= value << (5 * k)
            total += value
        hs.append(total)
    start = 0
    for cell, tile in enumerate(board):
        start |= tile << (4 * cell)
    return start, pos[0], idxpack, valpack, hs[0], hs[1]


def solve(board):
    """Fewest slides to solve one board (list of 16 ints, 0 = blank)."""
    start, blank, idxpack, valpack, h0, h1 = initial_state(board)
    if start == GOAL:
        return 0
    # Buckets keyed by (f - f0) * 128 + (127 - g): increasing f, and
    # deepest (largest g) first within one f.  A child can land one
    # bucket before the current key (same f, one deeper), so the scan
    # pointer is allowed to step back.
    buckets = [[] for _ in range(8192)]
    f0 = h0 if h0 > h1 else h1
    key = 127
    buckets[key].append((start, blank, 16, 0, h0, h1, idxpack, valpack))
    best = {start: 0}
    remaining = 1
    neigh = NEIGH
    sh = SH
    info_all = INFO
    while remaining:
        while not buckets[key]:
            key += 1
        board_int, blank, prev, g, h0, h1, idxpack, valpack = buckets[key].pop()
        remaining -= 1
        if best.get(board_int, 99) < g:
            continue
        ng = g + 1
        bsh = sh[blank]
        for nb in neigh[blank]:
            if nb == prev:
                continue
            tile = (board_int >> sh[nb]) & 15
            nboard = board_int ^ (tile << bsh) ^ (tile << sh[nb])
            if best.get(nboard, 99) <= ng:
                continue
            if nboard == GOAL:
                # Consistent heuristic + goal generated from the
                # lowest-f open node: this length is optimal.
                return ng
            (s0, d0, tab0, mask0, bcm0, vs0,
             s1, d1, tab1, mask1, bcm1, vs1,
             pack_delta) = info_all[(tile << 8) | (blank << 4) | nb]
            ni0 = ((idxpack >> s0) & 1048575) + d0
            nv0 = tab0[ni0] + (2 if mask0[ni0] & bcm0 else 0)
            v0 = (valpack >> vs0) & 31
            nh0 = h0 + nv0 - v0
            ni1 = ((idxpack >> s1) & 1048575) + d1
            nv1 = tab1[ni1] + (2 if mask1[ni1] & bcm1 else 0)
            v1 = (valpack >> vs1) & 31
            nh1 = h1 + nv1 - v1
            best[nboard] = ng
            f = ng + (nh0 if nh0 > nh1 else nh1) - f0
            ckey = f * 128 + (127 - ng)
            buckets[ckey].append(
                (nboard, nb, blank, ng, nh0, nh1,
                 idxpack + pack_delta,
                 valpack + ((nv0 - v0) << vs0) + ((nv1 - v1) << vs1)))
            remaining += 1
            if ckey < key:
                key = ckey
    raise RuntimeError("no solution found")


def main():
    in_dir = "/input"
    text = None
    out_path = None
    if os.path.isdir(in_dir):
        names = [n for n in os.listdir(in_dir) if n.endswith(".in")]
        if names:
            name = sorted(names)[0]
            with open(os.path.join(in_dir, name), "r", encoding="utf-8") as fh:
                text = fh.read()
            os.makedirs("/output", exist_ok=True)
            out_path = os.path.join("/output", name[:-3] + ".out")
    if text is None:
        text = sys.stdin.read()
    nums = [int(x) for x in text.split()]
    answers = []
    for i in range(0, len(nums) - 15, 16):
        answers.append(str(solve(nums[i:i + 16])))
    out = "\n".join(answers)
    if out:
        out += "\n"
    if out_path is not None:
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(out)
    else:
        sys.stdout.write(out)


if __name__ == "__main__":
    main()
