"""Recover the literal amounts and vertical totals in Intuit's Excel reports."""

import re

from migration import require
REPORTS = {"trialbalance", "balancesheet", "profitandloss"}


def report_amount(expression, column, row, rows):
    """Parse only cents, earlier same-column references and grouped +/- sums."""
    from openpyxl.utils import column_index_from_string
    from preservation.reader import amount

    error = "Unrecognized report formula. Export values to CSV."
    require(isinstance(expression, str) and 0 < len(expression) <= 32768, error)
    stack = []
    total, sign, operand = 0, 1, True
    for part in re.findall(r"[A-Z]+[0-9]+|[0-9]+(?:\.[0-9]+)?|.", expression, re.S):
        if operand and part == "(":
            stack.append((total, sign))
            total, sign = 0, 1
        elif not operand and part == ")":
            require(stack, error)
            previous, multiplier = stack.pop()
            total = previous + multiplier * total
        elif not operand and part in ("+", "-"):
            sign, operand = (1 if part == "+" else -1), True
        elif operand and part == "-":
            sign = -sign
        else:
            require(operand, error)
            if part[0].isalpha():
                ref = re.fullmatch(r"([A-Z]{1,3})([1-9][0-9]{0,6})", part)
                require(ref and ref[1] == column and 0 < int(ref[2]) < row, error)
                part = rows[int(ref[2]) - 1][column_index_from_string(column) - 1]
            else:
                require(part[0].isdigit(), error)
            total += sign * amount(part)
            operand = False
    require(not operand and not stack, error)
    return total


def recover(sheet, rows):
    from preservation.reader import amount
    from qbo_migration import dollars

    sheet.reset_dimensions()
    for row in sheet:
        for cell in row:
            if cell.data_type != "f":
                continue
            cached = rows[cell.row - 1][cell.column - 1]
            # The default QBO export writes zero for every cached formula.
            if cached and amount(cached) == 0:
                require(isinstance(cell.value, str), "Export report values to CSV.")
                value = report_amount(cell.value[1:], cell.column_letter, cell.row, rows)
                rows[cell.row - 1][cell.column - 1] = dollars(value)
