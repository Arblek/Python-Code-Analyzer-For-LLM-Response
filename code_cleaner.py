import ast
import symtable

MIN_LINES = 5
MAX_LINES = 15

# Top-level statements that define things the function may need. Assignments are
# only kept if a definition uses them. Everything else (prints, example calls,
# `if __name__ == "__main__":` blocks) is dropped, so it can't inflate the line
# count or run when the tests import the code.
DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
ASSIGNMENTS = (ast.Assign, ast.AnnAssign)
KEEP_NODES = (ast.Import, ast.ImportFrom) + DEFINITIONS + ASSIGNMENTS
DOCSTRING_OWNERS = (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


class CleanError(ValueError):
    """The code can't be used in the game (no target function, bad syntax...)."""


def _strip_docstrings(tree: ast.AST):
    # Docstrings often describe the intended behaviour, which would give the bug away
    for node in ast.walk(tree):
        if not isinstance(node, DOCSTRING_OWNERS) or not node.body:
            continue
        first = node.body[0]
        if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
                and isinstance(first.value.value, str):
            node.body = node.body[1:] or [ast.Pass()]


def _names(node: ast.AST) -> set:
    return {child.id for child in ast.walk(node) if isinstance(child, ast.Name)}


def _global_names_used(definitions: list) -> set:
    """Module-level names the definitions read or declare global.

    Locals don't count: a variable `result` inside the function is no reason to
    keep an example `result = f(2)` below it."""
    source = ast.unparse(ast.Module(body=definitions, type_ignores=[]))
    used, tables = set(), [symtable.symtable(source, "<code>", "exec")]
    while tables:
        table = tables.pop()
        tables.extend(table.get_children())
        # Decorators, defaults and base classes are evaluated in the module's scope,
        # and a class body can read a global with the same name as its attribute.
        reads_globals = table.get_type() in ("module", "class")
        for symbol in table.get_symbols():
            if symbol.is_global() or (reads_globals and symbol.is_referenced()):
                used.add(symbol.get_name())
    return used


def _drop_unused_assignments(body: list) -> list:
    needed = _global_names_used([node for node in body if isinstance(node, DEFINITIONS)])
    unchecked = [node for node in body if isinstance(node, ASSIGNMENTS)]
    kept = set()
    while True:  # until stable, as a kept assignment can need another one
        wanted = []
        for node in unchecked:
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(_names(target) & needed for target in targets):
                wanted.append(node)
        if not wanted:
            break
        for node in wanted:
            kept.add(node)
            unchecked.remove(node)
            needed |= _names(node)
    return [node for node in body if not isinstance(node, ASSIGNMENTS) or node in kept]


def clean(code: str, func_name: str) -> str:
    """Return the code as the player will see it: only the definitions, no
    comments or docstrings, formatted by ast.unparse.

    Every version shown in the game (original and mutant) goes through
    ast.unparse, so the formatting can never give the answer away."""
    if not code:
        raise CleanError("No code found")
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        raise CleanError(f"Syntax error at line {e.lineno}") from e

    tree.body = [node for node in tree.body if isinstance(node, KEEP_NODES)]
    if not any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == func_name
               for node in tree.body):
        raise CleanError(f"Function '{func_name}' not found")

    try:
        tree.body = _drop_unused_assignments(tree.body)
    except SyntaxError as e:  # some, like a stray nonlocal, are only found after parsing
        raise CleanError(f"Syntax error: {e.msg}") from e
    _strip_docstrings(tree)
    return ast.unparse(tree)


def count_lines(code: str) -> int:
    """Lines of code, not counting the blank lines ast.unparse puts between definitions."""
    return sum(1 for line in code.splitlines() if line.strip())


def is_valid_length(code: str) -> bool:
    return MIN_LINES <= count_lines(code) <= MAX_LINES
