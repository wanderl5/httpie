import json

import pytest
import responses

from httpie.status import ExitStatus
from httpie.json_assertions import (
    parse_json_value,
    parse_assertion,
    evaluate_assertion,
    run_assertions,
    format_assertion_error,
    _compare_values,
    JSONPathParser,
    AssertionResult,
)

from .utils import DUMMY_URL, MockEnvironment, http


class TestCompareValues:
    def test_same_type_equal(self):
        assert _compare_values('ok', 'ok') is True
        assert _compare_values(42, 42) is True
        assert _compare_values(3.14, 3.14) is True
        assert _compare_values(True, True) is True
        assert _compare_values(False, False) is True
        assert _compare_values(None, None) is True

    def test_same_type_not_equal(self):
        assert _compare_values('ok', 'fail') is False
        assert _compare_values(42, 100) is False
        assert _compare_values(3.14, 2.71) is False
        assert _compare_values(True, False) is False

    def test_cross_type_should_fail(self):
        assert _compare_values('false', True) is False
        assert _compare_values('true', True) is False
        assert _compare_values('1', 1) is False
        assert _compare_values('0', 0) is False
        assert _compare_values(1, True) is False
        assert _compare_values(0, False) is False
        assert _compare_values(True, 1) is False
        assert _compare_values(False, 0) is False
        assert _compare_values(1.0, True) is False
        assert _compare_values(True, 1.0) is False
        assert _compare_values('1.0', 1.0) is False
        assert _compare_values(None, False) is False
        assert _compare_values(None, 0) is False
        assert _compare_values(None, '') is False
        assert _compare_values('', False) is False
        assert _compare_values([], False) is False
        assert _compare_values({}, False) is False

    def test_json_numbers_should_be_equal(self):
        assert _compare_values(1, 1.0) is True
        assert _compare_values(1.0, 1) is True
        assert _compare_values(42, 42.0) is True
        assert _compare_values(42.0, 42) is True
        assert _compare_values(0, 0.0) is True
        assert _compare_values(0.0, 0) is True
        assert _compare_values(-1, -1.0) is True
        assert _compare_values(3.14, 3.14) is True
        assert _compare_values(3.14, 3) is False

    def test_list_comparison(self):
        assert _compare_values([1, 2, 3], [1, 2, 3]) is True
        assert _compare_values([1, 2, 3], [1, 2, 4]) is False
        assert _compare_values([1, 2], [1, 2, 3]) is False
        assert _compare_values(['a', 'b'], ['a', 'b']) is True

    def test_dict_comparison(self):
        assert _compare_values({'a': 1, 'b': 2}, {'a': 1, 'b': 2}) is True
        assert _compare_values({'a': 1, 'b': 2}, {'a': 1, 'b': 3}) is False
        assert _compare_values({'a': 1}, {'a': 1, 'b': 2}) is False
        assert _compare_values({'x': {'y': 'z'}}, {'x': {'y': 'z'}}) is True


class TestParseJsonValue:
    def test_string(self):
        assert parse_json_value('ok') == 'ok'
        assert parse_json_value('hello world') == 'hello world'

    def test_integer(self):
        assert parse_json_value('42') == 42
        assert parse_json_value('-100') == -100

    def test_float(self):
        assert parse_json_value('3.14') == 3.14
        assert parse_json_value('-2.71') == -2.71

    def test_boolean(self):
        assert parse_json_value('true') is True
        assert parse_json_value('TRUE') is True
        assert parse_json_value('True') is True
        assert parse_json_value('false') is False
        assert parse_json_value('FALSE') is False

    def test_null(self):
        assert parse_json_value('null') is None
        assert parse_json_value('NULL') is None

    def test_quoted_string(self):
        assert parse_json_value('"quoted"') == 'quoted'
        assert parse_json_value("'single'") == 'single'

    def test_array(self):
        assert parse_json_value('[1,2,3]') == [1, 2, 3]
        assert parse_json_value('["a","b"]') == ['a', 'b']

    def test_object(self):
        assert parse_json_value('{"key":"value"}') == {'key': 'value'}


class TestParseAssertion:
    def test_simple_assertion(self):
        jsonpath, expected = parse_assertion('$.status=ok')
        assert jsonpath == '$.status'
        assert expected == 'ok'

    def test_boolean_assertion(self):
        jsonpath, expected = parse_assertion('$.ready=true')
        assert jsonpath == '$.ready'
        assert expected is True

        jsonpath, expected = parse_assertion('$.ready=false')
        assert jsonpath == '$.ready'
        assert expected is False

    def test_numeric_assertion(self):
        jsonpath, expected = parse_assertion('$.count=42')
        assert jsonpath == '$.count'
        assert expected == 42

    def test_nested_path(self):
        jsonpath, expected = parse_assertion('$.data.value=deep')
        assert jsonpath == '$.data.value'
        assert expected == 'deep'

    def test_array_path(self):
        jsonpath, expected = parse_assertion('$.items[0]=first')
        assert jsonpath == '$.items[0]'
        assert expected == 'first'

    def test_value_with_equals(self):
        jsonpath, expected = parse_assertion('$.path=/api/v1/endpoint=test')
        assert jsonpath == '$.path'
        assert expected == '/api/v1/endpoint=test'

    def test_invalid_format(self):
        with pytest.raises(ValueError, match='Invalid assertion format'):
            parse_assertion('invalid')

        with pytest.raises(ValueError, match='Invalid assertion format'):
            parse_assertion('nosign')

    def test_empty_jsonpath(self):
        with pytest.raises(ValueError, match='JSONPath cannot be empty'):
            parse_assertion('=value')


class TestJSONPathParser:
    def test_simple_field(self):
        data = {'status': 'ok'}
        parser = JSONPathParser('$.status')
        assert parser.evaluate(data) == ['ok']

    def test_nested_field(self):
        data = {'data': {'value': 'deep'}}
        parser = JSONPathParser('$.data.value')
        assert parser.evaluate(data) == ['deep']

    def test_array_index(self):
        data = {'items': ['first', 'second', 'third']}
        parser = JSONPathParser('$.items[1]')
        assert parser.evaluate(data) == ['second']

    def test_root_array(self):
        data = ['a', 'b', 'c']
        parser = JSONPathParser('$[0]')
        assert parser.evaluate(data) == ['a']

    def test_wildcard(self):
        data = {'a': 1, 'b': 2}
        parser = JSONPathParser('$.*')
        result = parser.evaluate(data)
        assert set(result) == {1, 2}

    def test_recursive_descent(self):
        data = {
            'level1': {
                'target': 'found1',
                'level2': {
                    'target': 'found2'
                }
            }
        }
        parser = JSONPathParser('$..target')
        result = parser.evaluate(data)
        assert 'found1' in result
        assert 'found2' in result

    def test_path_not_found(self):
        data = {'status': 'ok'}
        parser = JSONPathParser('$.nonexistent')
        assert parser.evaluate(data) == []


class TestEvaluateAssertion:
    def test_successful_assertion(self):
        data = {'status': 'ok'}
        result = evaluate_assertion(data, '$.status', 'ok')
        assert result.success is True
        assert result.expected == 'ok'
        assert result.actual == 'ok'

    def test_failed_assertion(self):
        data = {'status': 'fail'}
        result = evaluate_assertion(data, '$.status', 'ok')
        assert result.success is False
        assert result.expected == 'ok'
        assert result.actual == 'fail'

    def test_path_not_found(self):
        data = {'status': 'ok'}
        result = evaluate_assertion(data, '$.nonexistent', 'value')
        assert result.success is False
        assert result.actual is None
        assert 'No value found' in result.error_message

    def test_boolean_strict(self):
        data = {'ready': True}
        result = evaluate_assertion(data, '$.ready', True)
        assert result.success is True

        result = evaluate_assertion(data, '$.ready', 1)
        assert result.success is False

        result = evaluate_assertion(data, '$.ready', 'true')
        assert result.success is False

    def test_numeric_strict(self):
        data = {'count': 42}
        result = evaluate_assertion(data, '$.count', 42)
        assert result.success is True

        result = evaluate_assertion(data, '$.count', '42')
        assert result.success is False

        result = evaluate_assertion(data, '$.count', 42.0)
        assert result.success is False

    def test_string_strict(self):
        data = {'value': '1'}
        result = evaluate_assertion(data, '$.value', '1')
        assert result.success is True

        result = evaluate_assertion(data, '$.value', 1)
        assert result.success is False


class TestRunAssertions:
    def test_all_pass(self):
        data = {'status': 'ok', 'ready': True, 'count': 42}
        assertions = ['$.status=ok', '$.ready=true', '$.count=42']
        all_passed, results = run_assertions(data, assertions)
        assert all_passed is True
        assert all(r.success for r in results)

    def test_some_fail(self):
        data = {'status': 'ok', 'ready': True, 'count': 42}
        assertions = ['$.status=ok', '$.ready=false', '$.count=100']
        all_passed, results = run_assertions(data, assertions)
        assert all_passed is False
        assert results[0].success is True
        assert results[1].success is False
        assert results[2].success is False

    def test_invalid_assertion_format(self):
        data = {'status': 'ok'}
        assertions = ['invalid_assertion']
        all_passed, results = run_assertions(data, assertions)
        assert all_passed is False
        assert 'Invalid assertion format' in results[0].error_message


class TestFormatAssertionError:
    def test_format_simple_error(self):
        result = AssertionResult(
            success=False,
            jsonpath='$.status',
            expected='ok',
            actual='fail'
        )
        output = format_assertion_error(result)
        assert 'JSON assertion failed: $.status' in output
        assert 'expected: "ok"' in output
        assert 'actual: "fail"' in output

    def test_format_error_with_message(self):
        result = AssertionResult(
            success=False,
            jsonpath='$.nonexistent',
            expected='value',
            actual=None,
            error_message='No value found at path'
        )
        output = format_assertion_error(result)
        assert 'JSON assertion failed: $.nonexistent' in output
        assert 'error: No value found' in output


@responses.activate
class TestHTTPIntegration:
    def test_successful_assertion(self):
        body = json.dumps({'status': 'ok', 'ready': True})
        responses.add(
            responses.GET,
            DUMMY_URL,
            body=body,
            content_type='application/json',
        )
        r = http(
            '--assert-json', '$.status=ok',
            '--assert-json', '$.ready=true',
            DUMMY_URL,
        )
        assert r.exit_status == ExitStatus.SUCCESS
        assert r.stderr == ''

    def test_failed_assertion(self):
        body = json.dumps({'status': 'fail', 'ready': False})
        responses.add(
            responses.GET,
            DUMMY_URL,
            body=body,
            content_type='application/json',
        )
        r = http(
            '--assert-json', '$.status=ok',
            DUMMY_URL,
            tolerate_error_exit_status=True,
        )
        assert r.exit_status == ExitStatus.ERROR_JSON_ASSERTION
        assert 'JSON assertion failed: $.status' in r.stderr
        assert 'expected: "ok"' in r.stderr
        assert 'actual: "fail"' in r.stderr

    def test_multiple_assertions_some_fail(self):
        body = json.dumps({'status': 'ok', 'ready': False, 'count': 42})
        responses.add(
            responses.GET,
            DUMMY_URL,
            body=body,
            content_type='application/json',
        )
        r = http(
            '--assert-json', '$.status=ok',
            '--assert-json', '$.ready=true',
            '--assert-json', '$.count=42',
            DUMMY_URL,
            tolerate_error_exit_status=True,
        )
        assert r.exit_status == ExitStatus.ERROR_JSON_ASSERTION
        assert 'JSON assertion failed: $.ready' in r.stderr

    def test_non_json_response(self):
        body = 'Not a JSON response'
        responses.add(
            responses.GET,
            DUMMY_URL,
            body=body,
            content_type='text/plain',
        )
        r = http(
            '--assert-json', '$.status=ok',
            DUMMY_URL,
            tolerate_error_exit_status=True,
        )
        assert r.exit_status == ExitStatus.ERROR_JSON_ASSERTION
        assert 'unable to parse response body as JSON' in r.stderr

    def test_field_not_found(self):
        body = json.dumps({'status': 'ok'})
        responses.add(
            responses.GET,
            DUMMY_URL,
            body=body,
            content_type='application/json',
        )
        r = http(
            '--assert-json', '$.nonexistent=value',
            DUMMY_URL,
            tolerate_error_exit_status=True,
        )
        assert r.exit_status == ExitStatus.ERROR_JSON_ASSERTION
        assert 'No value found' in r.stderr

    def test_boolean_type_strictness(self):
        body = json.dumps({'ready': True})
        responses.add(
            responses.GET,
            DUMMY_URL,
            body=body,
            content_type='application/json',
        )
        r = http(
            '--assert-json', '$.ready=true',
            DUMMY_URL,
        )
        assert r.exit_status == ExitStatus.SUCCESS

        responses.reset()
        responses.add(
            responses.GET,
            DUMMY_URL,
            body=body,
            content_type='application/json',
        )
        r = http(
            '--assert-json', '$.ready=1',
            DUMMY_URL,
            tolerate_error_exit_status=True,
        )
        assert r.exit_status == ExitStatus.ERROR_JSON_ASSERTION

    def test_numeric_type_strictness(self):
        body = json.dumps({'count': 42})
        responses.add(
            responses.GET,
            DUMMY_URL,
            body=body,
            content_type='application/json',
        )
        r = http(
            '--assert-json', '$.count=42',
            DUMMY_URL,
        )
        assert r.exit_status == ExitStatus.SUCCESS

        responses.reset()
        responses.add(
            responses.GET,
            DUMMY_URL,
            body=body,
            content_type='application/json',
        )
        r = http(
            '--assert-json', '$.count="42"',
            DUMMY_URL,
            tolerate_error_exit_status=True,
        )
        assert r.exit_status == ExitStatus.ERROR_JSON_ASSERTION

    def test_with_check_status_both_pass(self):
        body = json.dumps({'status': 'ok'})
        responses.add(
            responses.GET,
            DUMMY_URL,
            body=body,
            content_type='application/json',
            status=200,
        )
        r = http(
            '--check-status',
            '--assert-json', '$.status=ok',
            DUMMY_URL,
        )
        assert r.exit_status == ExitStatus.SUCCESS

    def test_with_check_status_http_error(self):
        responses.add(
            responses.GET,
            DUMMY_URL,
            body='Error',
            content_type='text/plain',
            status=500,
        )
        r = http(
            '--check-status',
            '--assert-json', '$.status=ok',
            DUMMY_URL,
            tolerate_error_exit_status=True,
        )
        assert r.exit_status == ExitStatus.ERROR_HTTP_5XX

    def test_json_number_int_vs_float_should_pass(self):
        body = json.dumps({'count': 1})
        responses.add(
            responses.GET,
            DUMMY_URL,
            body=body,
            content_type='application/json',
        )
        r = http(
            '--assert-json', '$.count=1.0',
            DUMMY_URL,
        )
        assert r.exit_status == ExitStatus.SUCCESS

        responses.reset()
        body = json.dumps({'count': 1.0})
        responses.add(
            responses.GET,
            DUMMY_URL,
            body=body,
            content_type='application/json',
        )
        r = http(
            '--assert-json', '$.count=1',
            DUMMY_URL,
        )
        assert r.exit_status == ExitStatus.SUCCESS

    def test_regression_string_false_vs_bool_true_should_fail(self):
        body = json.dumps({'ready': 'false'})
        responses.add(
            responses.GET,
            DUMMY_URL,
            body=body,
            content_type='application/json',
        )
        r = http(
            '--assert-json', '$.ready=true',
            DUMMY_URL,
            tolerate_error_exit_status=True,
        )
        assert r.exit_status == ExitStatus.ERROR_JSON_ASSERTION
        assert 'JSON assertion failed: $.ready' in r.stderr
        assert 'expected: true' in r.stderr
        assert 'actual: "false"' in r.stderr

    def test_regression_string_true_vs_bool_true_should_fail(self):
        body = json.dumps({'ready': 'true'})
        responses.add(
            responses.GET,
            DUMMY_URL,
            body=body,
            content_type='application/json',
        )
        r = http(
            '--assert-json', '$.ready=true',
            DUMMY_URL,
            tolerate_error_exit_status=True,
        )
        assert r.exit_status == ExitStatus.ERROR_JSON_ASSERTION
        assert 'JSON assertion failed: $.ready' in r.stderr
        assert 'expected: true' in r.stderr
        assert 'actual: "true"' in r.stderr

    def test_regression_int_1_vs_bool_true_should_fail(self):
        body = json.dumps({'ready': 1})
        responses.add(
            responses.GET,
            DUMMY_URL,
            body=body,
            content_type='application/json',
        )
        r = http(
            '--assert-json', '$.ready=true',
            DUMMY_URL,
            tolerate_error_exit_status=True,
        )
        assert r.exit_status == ExitStatus.ERROR_JSON_ASSERTION
        assert 'JSON assertion failed: $.ready' in r.stderr
        assert 'expected: true' in r.stderr
        assert 'actual: 1' in r.stderr

    def test_regression_int_0_vs_bool_false_should_fail(self):
        body = json.dumps({'ready': 0})
        responses.add(
            responses.GET,
            DUMMY_URL,
            body=body,
            content_type='application/json',
        )
        r = http(
            '--assert-json', '$.ready=false',
            DUMMY_URL,
            tolerate_error_exit_status=True,
        )
        assert r.exit_status == ExitStatus.ERROR_JSON_ASSERTION
        assert 'JSON assertion failed: $.ready' in r.stderr
        assert 'expected: false' in r.stderr
        assert 'actual: 0' in r.stderr

    def test_regression_bool_true_vs_int_1_should_fail(self):
        body = json.dumps({'ready': True})
        responses.add(
            responses.GET,
            DUMMY_URL,
            body=body,
            content_type='application/json',
        )
        r = http(
            '--assert-json', '$.ready=1',
            DUMMY_URL,
            tolerate_error_exit_status=True,
        )
        assert r.exit_status == ExitStatus.ERROR_JSON_ASSERTION
        assert 'JSON assertion failed: $.ready' in r.stderr
        assert 'expected: 1' in r.stderr
        assert 'actual: true' in r.stderr
