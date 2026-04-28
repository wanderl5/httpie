from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, List, Optional, Union


@dataclass
class AssertionResult:
    success: bool
    jsonpath: str
    expected: Any
    actual: Any
    error_message: Optional[str] = None


class JSONPathParser:
    def __init__(self, jsonpath: str):
        self.jsonpath = jsonpath
        self.tokens = self._tokenize(jsonpath)

    def _tokenize(self, jsonpath: str) -> List[str]:
        tokens = []
        i = 0
        n = len(jsonpath)

        while i < n:
            if jsonpath[i] == '$':
                tokens.append('$')
                i += 1
            elif jsonpath[i] == '.':
                if i + 1 < n and jsonpath[i + 1] == '.':
                    tokens.append('..')
                    i += 2
                else:
                    tokens.append('.')
                    i += 1
            elif jsonpath[i] == '[':
                j = i + 1
                bracket_count = 1
                while j < n and bracket_count > 0:
                    if jsonpath[j] == '[':
                        bracket_count += 1
                    elif jsonpath[j] == ']':
                        bracket_count -= 1
                    j += 1
                tokens.append(jsonpath[i:j])
                i = j
            elif jsonpath[i] == '*':
                tokens.append('*')
                i += 1
            else:
                j = i
                while j < n and jsonpath[j] not in '$.[*':
                    j += 1
                if j > i:
                    tokens.append(jsonpath[i:j])
                    i = j
                else:
                    i += 1

        return tokens

    def evaluate(self, data: Any) -> List[Any]:
        if not self.tokens:
            return [data]

        if self.tokens[0] != '$':
            raise ValueError(f"JSONPath must start with '$', got: {self.jsonpath}")

        results = [data]
        i = 1
        n = len(self.tokens)

        while i < n:
            token = self.tokens[i]
            new_results = []

            if token == '.':
                if i + 1 >= n:
                    raise ValueError(f"Unexpected end of JSONPath after '.'")
                field = self.tokens[i + 1]
                i += 2
                for item in results:
                    if isinstance(item, dict) and field in item:
                        new_results.append(item[field])
            elif token == '..':
                if i + 1 >= n:
                    raise ValueError(f"Unexpected end of JSONPath after '..'")
                field = self.tokens[i + 1]
                i += 2
                for item in results:
                    new_results.extend(self._recursive_find(item, field))
            elif token.startswith('[') and token.endswith(']'):
                content = token[1:-1]
                i += 1
                for item in results:
                    if content.isdigit():
                        index = int(content)
                        if isinstance(item, (list, tuple)) and 0 <= index < len(item):
                            new_results.append(item[index])
                    elif content.startswith("'") and content.endswith("'"):
                        field = content[1:-1]
                        if isinstance(item, dict) and field in item:
                            new_results.append(item[field])
                    elif content.startswith('"') and content.endswith('"'):
                        field = content[1:-1]
                        if isinstance(item, dict) and field in item:
                            new_results.append(item[field])
                    elif content == '*':
                        if isinstance(item, dict):
                            new_results.extend(item.values())
                        elif isinstance(item, (list, tuple)):
                            new_results.extend(item)
            elif token == '*':
                i += 1
                for item in results:
                    if isinstance(item, dict):
                        new_results.extend(item.values())
                    elif isinstance(item, (list, tuple)):
                        new_results.extend(item)
            else:
                field = token
                i += 1
                for item in results:
                    if isinstance(item, dict) and field in item:
                        new_results.append(item[field])

            results = new_results
            if not results:
                break

        return results

    def _recursive_find(self, data: Any, field: str) -> List[Any]:
        results = []
        if isinstance(data, dict):
            if field in data:
                results.append(data[field])
            for value in data.values():
                results.extend(self._recursive_find(value, field))
        elif isinstance(data, (list, tuple)):
            for item in data:
                results.extend(self._recursive_find(item, field))
        return results


def parse_json_value(value_str: str) -> Any:
    value_str = value_str.strip()

    if not value_str:
        return ''

    if value_str.lower() == 'true':
        return True
    if value_str.lower() == 'false':
        return False
    if value_str.lower() == 'null':
        return None

    if re.match(r'^-?\d+(\.\d+)?$', value_str):
        if '.' in value_str:
            return float(value_str)
        return int(value_str)

    if (value_str.startswith('"') and value_str.endswith('"')) or \
       (value_str.startswith("'") and value_str.endswith("'")):
        try:
            return json.loads(value_str)
        except json.JSONDecodeError:
            return value_str[1:-1]

    if value_str.startswith('[') or value_str.startswith('{'):
        try:
            return json.loads(value_str)
        except json.JSONDecodeError:
            pass

    return value_str


def parse_assertion(assertion_str: str) -> tuple[str, Any]:
    match = re.match(r'^(\$[^=]*?)=(.*)$', assertion_str, re.DOTALL)
    if not match:
        raise ValueError(
            f"Invalid assertion format: '{assertion_str}'. "
            f"Expected format: JSONPATH=VALUE (e.g., '$.status=ok')"
        )

    jsonpath = match.group(1).strip()
    expected_value_str = match.group(2).strip()

    if not jsonpath:
        raise ValueError("JSONPath cannot be empty")

    expected_value = parse_json_value(expected_value_str)

    return jsonpath, expected_value


def evaluate_assertion(
    json_data: Any,
    jsonpath: str,
    expected_value: Any
) -> AssertionResult:
    try:
        parser = JSONPathParser(jsonpath)
        results = parser.evaluate(json_data)
    except Exception as e:
        return AssertionResult(
            success=False,
            jsonpath=jsonpath,
            expected=expected_value,
            actual=None,
            error_message=f"JSONPath evaluation error: {e}"
        )

    if not results:
        return AssertionResult(
            success=False,
            jsonpath=jsonpath,
            expected=expected_value,
            actual=None,
            error_message=f"No value found at JSONPath: {jsonpath}"
        )

    actual_value = results[0] if len(results) == 1 else results

    try:
        success = _compare_values(actual_value, expected_value)
    except Exception as e:
        return AssertionResult(
            success=False,
            jsonpath=jsonpath,
            expected=expected_value,
            actual=actual_value,
            error_message=f"Comparison error: {e}"
        )

    return AssertionResult(
        success=success,
        jsonpath=jsonpath,
        expected=expected_value,
        actual=actual_value
    )


def _compare_values(actual: Any, expected: Any) -> bool:
    if actual is None and expected is None:
        return True
    if actual is None or expected is None:
        return False

    if isinstance(expected, str) and not isinstance(actual, str):
        try:
            actual_str = str(actual)
            return actual_str == expected
        except Exception:
            return False

    if type(actual) != type(expected):
        try:
            if isinstance(expected, bool):
                return bool(actual) == expected
            if isinstance(expected, int):
                return int(actual) == expected
            if isinstance(expected, float):
                return float(actual) == expected
            if isinstance(expected, str):
                return str(actual) == expected
        except (TypeError, ValueError):
            return False

    if isinstance(expected, (list, tuple)):
        if len(actual) != len(expected):
            return False
        for a, e in zip(actual, expected):
            if not _compare_values(a, e):
                return False
        return True

    if isinstance(expected, dict):
        if set(actual.keys()) != set(expected.keys()):
            return False
        for key, e in expected.items():
            if not _compare_values(actual[key], e):
                return False
        return True

    return actual == expected


def format_assertion_error(result: AssertionResult) -> str:
    lines = [f"JSON assertion failed: {result.jsonpath}"]

    if result.error_message:
        lines.append(f"  error: {result.error_message}")
    else:
        expected_repr = json.dumps(result.expected, ensure_ascii=False)
        actual_repr = json.dumps(result.actual, ensure_ascii=False) if result.actual is not None else "null"
        lines.append(f"  expected: {expected_repr}")
        lines.append(f"  actual:   {actual_repr}")

    return "\n".join(lines)


def run_assertions(
    json_data: Any,
    assertions: List[str]
) -> tuple[bool, List[AssertionResult]]:
    results = []
    all_passed = True

    for assertion_str in assertions:
        try:
            jsonpath, expected_value = parse_assertion(assertion_str)
        except ValueError as e:
            result = AssertionResult(
                success=False,
                jsonpath="",
                expected=None,
                actual=None,
                error_message=str(e)
            )
            results.append(result)
            all_passed = False
            continue

        result = evaluate_assertion(json_data, jsonpath, expected_value)
        results.append(result)

        if not result.success:
            all_passed = False

    return all_passed, results
