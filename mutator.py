"""Single-node AST mutations that turn working code into (possibly) broken code.

Only replacements are used, never deletions, so every bug sits on a line the
player can point to in hard mode."""
import ast
import random
from collections import Counter
from dataclasses import dataclass

BIN_OP_SWAPS = {
    ast.Add: ast.Sub, ast.Sub: ast.Add,
    ast.Mult: ast.FloorDiv, ast.FloorDiv: ast.Mult,
    ast.Div: ast.FloorDiv, ast.Mod: ast.FloorDiv,
}
COMPARE_SWAPS = {
    ast.Lt: ast.LtE, ast.LtE: ast.Lt,
    ast.Gt: ast.GtE, ast.GtE: ast.Gt,
    ast.Eq: ast.NotEq, ast.NotEq: ast.Eq,
    ast.In: ast.NotIn, ast.NotIn: ast.In,
    ast.Is: ast.IsNot, ast.IsNot: ast.Is,
}
# `not a < b` would look machine-made, so a comparison is negated by inverting it.
# The others (==, in, is) aren't listed: COMPARE_SWAPS already inverts those.
INVERSES = {ast.Lt: ast.GtE, ast.LtE: ast.Gt, ast.Gt: ast.LtE, ast.GtE: ast.Lt}
# Conditions that still look hand-written with a `not` in front, like `if not items`
NATURAL_AFTER_NOT = (ast.Name, ast.Attribute, ast.Subscript, ast.Call)
# Operands that make arithmetic pointless, as in `x + 0` or `x // 1`
POINTLESS_RIGHT = {
    ast.Add: (0,), ast.Sub: (0,),
    ast.Mult: (0, 1), ast.Div: (0, 1), ast.FloorDiv: (0, 1), ast.Mod: (0, 1), ast.Pow: (0, 1),
}
POINTLESS_LEFT = {ast.Add: (0,), ast.Mult: (0, 1)}
POINTLESS_ON_ITSELF = (ast.Sub, ast.Div, ast.FloorDiv, ast.Mod)  # `x - x`, `x // x`
BOOL_OP_SWAPS = {ast.And: ast.Or, ast.Or: ast.And}
SYMBOLS = {
    ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.FloorDiv: "//", ast.Mod: "%",
    ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=", ast.Eq: "==", ast.NotEq: "!=",
    ast.In: "in", ast.NotIn: "not in", ast.Is: "is", ast.IsNot: "is not",
    ast.And: "and", ast.Or: "or",
}


@dataclass(frozen=True)
class Candidate:
    index: int      # position of the node in ast.walk order
    kind: str
    detail: object = None


@dataclass(frozen=True)
class Mutation:
    code: str             # the mutated code, formatted by ast.unparse
    lines: tuple          # 1-based lines that differ from the original (as displayed)
    description: str      # what changed, e.g. "`<` changed to `<=`"


def _is_int(node):
    # bool is a subclass of int: True/False get their own mutation
    return isinstance(node, ast.Constant) and type(node.value) is int


def _is_negative_int(node):
    return isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and _is_int(node.operand)


def _int_value(node):
    return -node.operand.value if _is_negative_int(node) else node.value


def find_candidates(tree: ast.AST) -> list:
    candidates = []
    negative_literals = set()  # the 1 in -1: mutated together with its minus sign
    for index, node in enumerate(ast.walk(tree)):
        if _is_negative_int(node):
            negative_literals.add(id(node.operand))
            candidates.append(Candidate(index, "int", +1))
            candidates.append(Candidate(index, "int", -1))
        elif isinstance(node, (ast.BinOp, ast.AugAssign)) and type(node.op) in BIN_OP_SWAPS:
            candidates.append(Candidate(index, "binop"))
        elif isinstance(node, ast.Compare):
            for position, op in enumerate(node.ops):
                if type(op) in COMPARE_SWAPS:
                    candidates.append(Candidate(index, "compare", position))
        elif isinstance(node, ast.BoolOp):
            candidates.append(Candidate(index, "boolop"))
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            candidates.append(Candidate(index, "remove_not"))
        elif isinstance(node, (ast.If, ast.While, ast.IfExp)):
            test = node.test
            if isinstance(test, ast.Compare) and len(test.ops) == 1 and type(test.ops[0]) in INVERSES:
                candidates.append(Candidate(index, "invert"))
            elif isinstance(test, NATURAL_AFTER_NOT):
                candidates.append(Candidate(index, "negate"))
        elif isinstance(node, ast.Constant) and isinstance(node.value, bool):
            candidates.append(Candidate(index, "bool"))
        elif _is_int(node) and id(node) not in negative_literals:
            candidates.append(Candidate(index, "int", +1))
            candidates.append(Candidate(index, "int", -1))
    return candidates


def _giveaways(tree) -> Counter:
    """Count the arithmetic that nobody would write by hand, by kind."""
    found = Counter()
    for node in ast.walk(tree):
        if isinstance(node, ast.BinOp):
            left, right = node.left, node.right
        elif isinstance(node, ast.AugAssign):
            left, right = node.target, node.value
        else:
            continue
        op = type(node.op)
        if _is_int(right) and right.value in POINTLESS_RIGHT.get(op, ()):
            found["pointless right", op] += 1
        if _is_int(left) and left.value in POINTLESS_LEFT.get(op, ()):
            found["pointless left", op] += 1
        if op in (ast.Add, ast.Sub) and _is_negative_int(right):
            found["double sign", op] += 1  # `x + -1`
        if op in POINTLESS_ON_ITSELF and ast.unparse(left) == ast.unparse(right):
            found["on itself", op] += 1
    return found


def _replace_node(tree, old, new):
    for parent in ast.walk(tree):
        for field, value in ast.iter_fields(parent):
            if value is old:
                setattr(parent, field, new)
                return
            if isinstance(value, list):
                for i, item in enumerate(value):
                    if item is old:
                        value[i] = new
                        return


def _apply(tree, candidate: Candidate) -> str:
    """Mutate `tree` in place and return a description of the change."""
    node = list(ast.walk(tree))[candidate.index]
    kind = candidate.kind

    if kind == "binop":
        old = type(node.op)
        node.op = BIN_OP_SWAPS[old]()
        suffix = "=" if isinstance(node, ast.AugAssign) else ""
        return f"`{SYMBOLS[old]}{suffix}` changed to `{SYMBOLS[type(node.op)]}{suffix}`"
    if kind == "compare":
        old = type(node.ops[candidate.detail])
        node.ops[candidate.detail] = COMPARE_SWAPS[old]()
        return f"`{SYMBOLS[old]}` changed to `{SYMBOLS[COMPARE_SWAPS[old]]}`"
    if kind == "boolop":
        old = type(node.op)
        node.op = BOOL_OP_SWAPS[old]()
        return f"`{SYMBOLS[old]}` changed to `{SYMBOLS[type(node.op)]}`"
    if kind == "remove_not":
        _replace_node(tree, node, node.operand)
        return "`not` removed"
    if kind == "invert":
        old = type(node.test.ops[0])
        node.test.ops[0] = INVERSES[old]()
        return f"`{SYMBOLS[old]}` changed to `{SYMBOLS[INVERSES[old]]}`"
    if kind == "negate":
        node.test = ast.UnaryOp(op=ast.Not(), operand=node.test)
        return "condition negated with `not`"
    if kind == "bool":
        node.value = not node.value
        return f"`{not node.value}` changed to `{node.value}`"
    if kind == "int":
        old = _int_value(node)
        new = old + candidate.detail
        _replace_node(tree, node, ast.Constant(new) if new >= 0 else
                      ast.UnaryOp(op=ast.USub(), operand=ast.Constant(-new)))
        return f"`{old}` changed to `{new}`"
    raise ValueError(f"Unknown mutation kind: {kind}")


def changed_lines(original: str, mutated: str) -> tuple:
    """1-based line numbers of `mutated` that differ from `original`."""
    # Compared by position: mutations only replace, so lines never move. A diff
    # would pair up repeated lines and blame the wrong one.
    pairs = zip(original.splitlines(), mutated.splitlines())
    return tuple(number for number, (old, new) in enumerate(pairs, start=1) if old != new)


def mutations(code: str, rng: random.Random):
    """Yield every single mutation of `code` that doesn't look machine-made, in random order.

    `code` should already be formatted by ast.unparse (see code_cleaner.clean),
    so the line numbers match what the player sees."""
    original = ast.unparse(ast.parse(code))
    candidates = find_candidates(ast.parse(original))
    already_there = _giveaways(ast.parse(original))
    rng.shuffle(candidates)

    for candidate in candidates:
        tree = ast.parse(original)  # a fresh tree: walk order and indexes match
        description = _apply(tree, candidate)
        mutated = ast.unparse(ast.fix_missing_locations(tree))
        lines = changed_lines(original, mutated)
        if mutated == original or not lines:
            continue
        if _giveaways(tree) - already_there:  # only what the mutation introduced
            continue
        yield Mutation(mutated, lines, description)
