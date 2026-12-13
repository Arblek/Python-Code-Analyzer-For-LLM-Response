import ast

# Nodes that start a new scope: their return/break/unreachable code is checked separately
SCOPE_NODES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)
LOOP_NODES = (ast.For, ast.AsyncFor, ast.While)
TERMINATORS = (ast.Break, ast.Return, ast.Raise, ast.Continue)


class VisitNodesSafety(ast.NodeVisitor):
    def __init__(self, code):
        super().__init__()
        self.errors = []

        self.tree = self.check_for_indentations_or_syntax_errors(code)
        if self.tree:
            self.visit(self.tree)

    def visit_While(self, node: ast.While):
        if not self._loop_has_exit(node):
            if isinstance(node.test, ast.Constant):
                if node.test.value:
                    self.errors.append(f"Infinite loop at line {node.lineno}")
            elif not self._contains_call(node.test):
                # A call in the condition (e.g. next(it), q.empty()) can change its
                # result every iteration, so we can only judge pure conditions.
                condition_vars = self._names_in(node.test)
                modified_vars = self._modified_variables(node)
                if not any(self._is_modified(name, modified_vars) for name in condition_vars):
                    self.errors.append(
                        f"Possible infinite loop at line {node.lineno}: "
                        f"{sorted(condition_vars)} never modified in loop")

        self.generic_visit(node)

    def visit_FunctionDef(self, node: ast.FunctionDef):
        for line in self.check_for_unreachable_code(node):
            self.errors.append(f"Unreachable code at line {line}")

        mutable_default = self.check_for_mutable_args_in_func_def(node)
        if mutable_default:
            default_node, data_type = mutable_default
            self.errors.append(
                f"Mutable {data_type} argument in function definition at line: {default_node.lineno}")

        self.generic_visit(node)
    visit_AsyncFunctionDef = visit_FunctionDef

    def _loop_has_exit(self, loop: ast.While):
        # return/raise anywhere in the loop exits it, but a break only exits the
        # loop it belongs to, so breaks inside nested loops don't count.
        stack = [(statement, False) for statement in loop.body]
        while stack:
            node, in_nested_loop = stack.pop()
            if isinstance(node, (ast.Return, ast.Raise)):
                return True
            if isinstance(node, ast.Break) and not in_nested_loop:
                return True
            if isinstance(node, SCOPE_NODES):
                continue
            nested = in_nested_loop or isinstance(node, LOOP_NODES)
            stack.extend((child, nested) for child in ast.iter_child_nodes(node))
        return False

    def _contains_call(self, node):
        return any(isinstance(n, ast.Call) for n in ast.walk(node))

    def _is_modified(self, name, modified_vars):
        return any(name == m or name.startswith(m + ".") for m in modified_vars)

    def _modified_variables(self, node: ast.While):
        modified_vars = set()

        for modified in ast.walk(node):
            if isinstance(modified, ast.Assign):
                targets = modified.targets
            elif isinstance(modified, (ast.AugAssign, ast.AnnAssign, ast.NamedExpr)):
                targets = [modified.target]
            elif isinstance(modified, (ast.For, ast.AsyncFor)):
                targets = [modified.target]
            elif isinstance(modified, ast.Delete):
                targets = modified.targets
            elif isinstance(modified, ast.Call) and isinstance(modified.func, ast.Attribute):
                # obj.method(...) may mutate obj in place (q.pop(), items.append(x))
                targets = [modified.func.value]
            else:
                continue
            for target in targets:
                modified_vars |= self._names_in(target)

        return modified_vars

    def _names_in(self, node):
        bases = {id(n.value) for n in ast.walk(node) if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)}
        names = set()

        for name in ast.walk(node):
            if isinstance(name, ast.Name) and id(name) not in bases:
                names.add(name.id)
            elif isinstance(name, ast.Attribute):
                names.add(ast.unparse(name))

        return names

    def check_for_mutable_args_in_func_def(self, node):
        all_defaults = node.args.defaults + [d for d in node.args.kw_defaults if d is not None]
        for arg in all_defaults:
            if isinstance(arg, ast.List):
                return arg, "list"
            elif isinstance(arg, ast.Dict):
                return arg, "dictionary"
            elif isinstance(arg, ast.Set):
                return arg, "set"
        return None

    def check_for_unreachable_code(self, node):
        """Return the line numbers of statements that follow a return/raise/break/continue
        in the same block. Nested functions/classes are skipped: they are visited on their own."""
        unreachable_lines = []
        stack = [node]

        while stack:
            current = stack.pop()
            for field in ("body", "orelse", "finalbody", "handlers", "cases"):
                statements = getattr(current, field, None)
                if not isinstance(statements, list):
                    continue

                has_terminated = False
                for statement in statements:
                    if has_terminated:
                        unreachable_lines.append(statement.lineno)
                        break  # report the first dead statement of each block only
                    if isinstance(statement, TERMINATORS):
                        has_terminated = True

                stack.extend(s for s in statements if not isinstance(s, SCOPE_NODES))

        return sorted(unreachable_lines)

    def check_for_indentations_or_syntax_errors(self, code):
        try:
            return ast.parse(code)
        except IndentationError as e:
            self.errors.append(f"Indentation error at line {e.lineno}")
            return None
        except SyntaxError as e:
            self.errors.append(f"Syntax error at line {e.lineno}")
            return None
        except TypeError:
            self.errors.append("No code found")
            return None
