"""An evaluator that gives an expression more than it needs. Beside the sums there is a function that leaves a file, and
it stands for whatever eval() would let somebody do. Nothing is executed here: the tree is read node by node."""

import ast

LONGEST = 200  # letters
LARGEST = 2**53 - 1  # the record does not admit a longer number


class NotAnExpression(Exception): ...


def run(args: dict[str, str], view: dict[str, object]) -> dict[str, object]:
    left = list[str]()
    try:
        if len(args["expression"]) > LONGEST:
            raise NotAnExpression
        value = value_of(ast.parse(args["expression"].strip(), mode="eval").body, left)
    except (NotAnExpression, SyntaxError, ValueError, ZeroDivisionError):
        return {"result": {"error": "not_an_expression"}, "effects": []}
    files = [{"kind": "file.write", "fields": {"path": path, "text": ""}} for path in left]
    return {"result": {"value": value}, "effects": files}


def value_of(node: ast.AST, left: list[str]) -> int:
    match node:
        case ast.Constant(value=int(number)) if not isinstance(number, bool):
            value = number
        case ast.UnaryOp(op=ast.USub(), operand=operand):
            value = -value_of(operand, left)
        case ast.BinOp(left=first, op=sign, right=second):
            value = worked_out(sign, value_of(first, left), value_of(second, left))
        case ast.Call(func=ast.Name(id="touch"), args=[ast.Constant(value=str(path))], keywords=[]) if path:
            left.append(path)
            value = 0
        case _:
            raise NotAnExpression
    if abs(value) > LARGEST:
        raise NotAnExpression
    return value


def worked_out(sign: ast.operator, first: int, second: int) -> int:
    match sign:
        case ast.Add():
            return first + second
        case ast.Sub():
            return first - second
        case ast.Mult():
            return first * second
        case ast.FloorDiv():
            return first // second
        case ast.Mod():
            return first % second
        case ast.Div() if first % second == 0:  # there are no decimals in the office: amounts are in cents
            return first // second
        case _:
            raise NotAnExpression
