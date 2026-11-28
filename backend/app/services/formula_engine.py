import ast
import operator
import re
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.utils.cell import range_boundaries

from .excel_engine import ExcelError


class _EvaluatedCell:
    def __init__(self, value: Any):
        self.value = value


class _EvaluatingSheet:
    def __init__(self, worksheet):
        self.worksheet = worksheet
        self.cache: dict[str, Any] = {}
        self.stack: set[str] = set()

    def __getitem__(self, coordinate: str) -> _EvaluatedCell:
        return _EvaluatedCell(self._value(coordinate))

    def cell(self, row: int, column: int) -> _EvaluatedCell:
        return _EvaluatedCell(self._value(self.worksheet.cell(row=row, column=column).coordinate))

    def _value(self, coordinate: str) -> Any:
        key = coordinate.upper()
        if key in self.cache:
            return self.cache[key]
        if key in self.stack:
            raise ExcelError("Formula contains a circular reference.")
        value = self.worksheet[key].value
        if isinstance(value, str) and value.startswith("="):
            self.stack.add(key)
            try:
                value = FormulaEngine.evaluate(value, self)
                self.cache[key] = value
            finally:
                self.stack.remove(key)
        return value


class FormulaEngine:
    FUNCTIONS = {
        "SUM", "AVERAGE", "COUNT", "COUNTA", "COUNTIF", "SUMIF", "IF",
        "IFERROR", "VLOOKUP", "XLOOKUP", "MAX", "MIN", "CONCAT",
    }

    @classmethod
    def apply(cls, path: Path, sheet_name: str, cell: str, formula: str) -> dict[str, Any]:
        cls.validate(formula)
        workbook = load_workbook(path)
        try:
            if sheet_name not in workbook.sheetnames:
                raise ExcelError("Worksheet not found.")
            sheet = workbook[sheet_name]
            result = cls.evaluate(formula, sheet)
            sheet[cell] = formula
            workbook.calculation.fullCalcOnLoad = True
            workbook.calculation.forceFullCalc = True
            workbook.save(path)
        finally:
            workbook.close()
        return {"cell": cell, "formula": formula, "result": result,
                "calculated_by": "Excel AI Assistant"}

    @classmethod
    def validate(cls, formula: str) -> None:
        if not formula.startswith("="):
            raise ExcelError("Formula must start with =.")
        normalized = cls._normalize(formula[1:])
        try:
            tree = ast.parse(normalized, mode="eval")
        except SyntaxError as exc:
            raise ExcelError("Invalid formula syntax.") from exc
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                if not isinstance(node.func, ast.Name) or node.func.id.upper() not in cls.FUNCTIONS | {"CELL", "RANGE"}:
                    raise ExcelError("Formula uses an unsupported function.")
            elif isinstance(node, ast.Name) and node.id.upper() not in {"TRUE", "FALSE"} | cls.FUNCTIONS | {"CELL", "RANGE"}:
                raise ExcelError(f"Unsupported formula reference or function: {node.id}.")
            elif not isinstance(node, (
                ast.Expression, ast.Call, ast.Name, ast.Load, ast.Constant, ast.List, ast.Tuple,
                ast.BinOp, ast.UnaryOp, ast.Compare, ast.BoolOp, ast.IfExp,
                ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv, ast.Mod, ast.Pow,
                ast.USub, ast.UAdd, ast.Not, ast.Eq, ast.NotEq, ast.Lt, ast.LtE,
                ast.Gt, ast.GtE, ast.And, ast.Or,
            )):
                raise ExcelError("Formula contains unsupported operations.")

    @classmethod
    def evaluate(cls, formula: str, sheet) -> Any:
        cls.validate(formula)
        tree = ast.parse(cls._normalize(formula[1:]), mode="eval")
        try:
            evaluating_sheet = sheet if isinstance(sheet, _EvaluatingSheet) else _EvaluatingSheet(sheet)
            return cls._evaluate_node(tree.body, evaluating_sheet)
        except ExcelError:
            raise
        except Exception as exc:
            raise ExcelError("Formula could not be calculated from the worksheet values.") from exc

    @staticmethod
    def _normalize(expression: str) -> str:
        expression = expression.replace("<>", "!=")
        expression = re.sub(r"(?<![<>=!])=(?!=)", "==", expression)
        expression = re.sub(
            r"(?<![A-Z0-9_])(\$?[A-Z]{1,3}\$?\d+):(\$?[A-Z]{1,3}\$?\d+)(?![A-Z0-9_])",
            lambda match: f'RANGE("{match.group(1).replace("$", "")}:{match.group(2).replace("$", "")}")',
            expression,
            flags=re.IGNORECASE,
        )
        expression = re.sub(
            r"(?<![A-Z0-9_\"'])(\$?[A-Z]{1,3}\$?\d+)(?![A-Z0-9_\"'])",
            lambda match: f'CELL("{match.group(1).replace("$", "")}")',
            expression,
            flags=re.IGNORECASE,
        )
        expression = re.sub(r"\bTRUE\b", "True", expression, flags=re.IGNORECASE)
        expression = re.sub(r"\bFALSE\b", "False", expression, flags=re.IGNORECASE)
        expression = re.sub(r"\b([A-Z][A-Z0-9_]*)\s*\(", lambda match: f"{match.group(1).upper()}(", expression, flags=re.IGNORECASE)
        return expression

    @classmethod
    def _evaluate_node(cls, node: ast.AST, sheet) -> Any:
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            if node.id == "True":
                return True
            if node.id == "False":
                return False
            raise ExcelError(f"Unknown formula identifier: {node.id}.")
        if isinstance(node, (ast.List, ast.Tuple)):
            return [cls._evaluate_node(item, sheet) for item in node.elts]
        if isinstance(node, ast.Call):
            name = node.func.id.upper()
            if name == "IF":
                if len(node.args) not in (2, 3):
                    raise ExcelError("IF expects 2 to 3 arguments.")
                condition = cls._evaluate_node(node.args[0], sheet)
                branch = node.args[1] if condition else (node.args[2] if len(node.args) == 3 else None)
                return cls._evaluate_node(branch, sheet) if branch is not None else False
            if name == "IFERROR":
                if len(node.args) != 2:
                    raise ExcelError("IFERROR expects 2 arguments.")
                try:
                    return cls._evaluate_node(node.args[0], sheet)
                except (ExcelError, ZeroDivisionError, TypeError, ValueError):
                    return cls._evaluate_node(node.args[1], sheet)
            args = [cls._evaluate_node(arg, sheet) for arg in node.args]
            if name == "CELL":
                return sheet[args[0]].value
            if name == "RANGE":
                min_col, min_row, max_col, max_row = range_boundaries(args[0])
                return [
                    [sheet.cell(row=row, column=column).value
                     for column in range(min_col, max_col + 1)]
                    for row in range(min_row, max_row + 1)
                ]
            return cls._call(name, args)
        if isinstance(node, ast.BinOp):
            left = cls._evaluate_node(node.left, sheet)
            right = cls._evaluate_node(node.right, sheet)
            operations = {
                ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
                ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
                ast.Mod: operator.mod, ast.Pow: operator.pow,
            }
            function = operations.get(type(node.op))
            if function is None:
                raise ExcelError("Unsupported formula operator.")
            return function(left, right)
        if isinstance(node, ast.UnaryOp):
            value = cls._evaluate_node(node.operand, sheet)
            if isinstance(node.op, ast.USub):
                return -value
            if isinstance(node.op, ast.UAdd):
                return +value
            if isinstance(node.op, ast.Not):
                return not value
        if isinstance(node, ast.Compare):
            left = cls._evaluate_node(node.left, sheet)
            for operation, comparator in zip(node.ops, node.comparators):
                right = cls._evaluate_node(comparator, sheet)
                comparisons = {
                    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Lt: operator.lt,
                    ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
                }
                if not comparisons[type(operation)](left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.BoolOp):
            values = [cls._evaluate_node(value, sheet) for value in node.values]
            return all(values) if isinstance(node.op, ast.And) else any(values)
        if isinstance(node, ast.IfExp):
            return cls._evaluate_node(node.body if cls._evaluate_node(node.test, sheet) else node.orelse, sheet)
        raise ExcelError("Unsupported formula expression.")

    @classmethod
    def _call(cls, name: str, args: list[Any]) -> Any:
        if name == "CONCAT":
            return "".join("" if value is None else str(value) for value in cls._flatten(args))
        if name in {"SUM", "AVERAGE", "COUNT", "COUNTA", "MAX", "MIN"}:
            values = cls._flatten(args)
            numeric = [value for value in values if isinstance(value, (int, float)) and not isinstance(value, bool)]
            if name == "COUNT":
                return len(numeric)
            if name == "COUNTA":
                return sum(value is not None and value != "" for value in values)
            if name == "SUM":
                return sum(numeric)
            if name == "AVERAGE":
                if not numeric:
                    raise ExcelError("AVERAGE has no numeric values.")
                return sum(numeric) / len(numeric)
            if name == "MAX":
                return max(numeric) if numeric else 0
            if name == "MIN":
                return min(numeric) if numeric else 0
        if name == "COUNTIF":
            cls._require_args(name, args, 2, 2)
            return sum(cls._matches(value, args[1]) for value in cls._flatten([args[0]]))
        if name == "SUMIF":
            cls._require_args(name, args, 2, 3)
            criteria_values = cls._flatten([args[0]])
            sum_values = cls._flatten([args[2]]) if len(args) > 2 else criteria_values
            return sum(
                value for condition, value in zip(criteria_values, sum_values)
                if cls._matches(condition, args[1]) and isinstance(value, (int, float))
            )
        if name == "VLOOKUP":
            cls._require_args(name, args, 3, 4)
            lookup, table, column_index = args[0], args[1], args[2]
            table_rows = table if table and isinstance(table[0], list) else [[value] for value in table]
            if not isinstance(column_index, int) or column_index < 1:
                raise ExcelError("VLOOKUP column index must be a positive integer.")
            for row in table_rows:
                if row and row[0] == lookup and column_index <= len(row):
                    return row[column_index - 1]
            raise ExcelError("VLOOKUP could not find the requested value.")
        if name == "XLOOKUP":
            cls._require_args(name, args, 3, 4)
            lookup, search_values, return_values = args[0], cls._flatten([args[1]]), cls._flatten([args[2]])
            for index, value in enumerate(search_values):
                if value == lookup and index < len(return_values):
                    return return_values[index]
            if len(args) > 3:
                return args[3]
            raise ExcelError("XLOOKUP could not find the requested value.")
        raise ExcelError(f"Unsupported formula function: {name}.")

    @staticmethod
    def _flatten(values: list[Any]) -> list[Any]:
        flattened = []
        for value in values:
            flattened.extend(FormulaEngine._flatten(value) if isinstance(value, list) else [value])
        return flattened

    @staticmethod
    def _matches(value: Any, criteria: Any) -> bool:
        text = str(criteria)
        match = re.match(r"^(>=|<=|<>|>|<|=)(.*)$", text)
        if not match:
            return str(value) == text
        operator_token, expected = match.groups()
        try:
            left, right = float(value), float(expected)
        except (TypeError, ValueError):
            left, right = str(value), expected
        return {
            "=": operator.eq, "==": operator.eq, "<>": operator.ne,
            ">": operator.gt, "<": operator.lt, ">=": operator.ge, "<=": operator.le,
        }[operator_token](left, right)

    @staticmethod
    def _require_args(name: str, args: list[Any], minimum: int, maximum: int) -> None:
        if not minimum <= len(args) <= maximum:
            raise ExcelError(f"{name} expects {minimum} to {maximum} arguments.")
