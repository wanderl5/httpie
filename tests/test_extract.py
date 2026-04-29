"""Tests for the --extract/-e option."""
import io
import json
from unittest import mock

import pytest

from httpie.core import (
    PathNotFound,
    parse_jsonpath,
    jsonpath_query,
    extract_json_field,
    process_extract_fields,
)


class TestParseJsonpath:
    """Tests for JSONPath parsing."""

    def test_simple_property(self):
        assert parse_jsonpath('data') == [('property', 'data')]
        assert parse_jsonpath('.data') == [('property', 'data')]
        assert parse_jsonpath('$.data') == [('property', 'data')]

    def test_nested_properties(self):
        assert parse_jsonpath('data.profile.email') == [
            ('property', 'data'),
            ('property', 'profile'),
            ('property', 'email'),
        ]

    def test_array_index(self):
        assert parse_jsonpath('data.items[0]') == [
            ('property', 'data'),
            ('property', 'items'),
            ('index', 0),
        ]

    def test_array_wildcard(self):
        assert parse_jsonpath('data.items[*]') == [
            ('property', 'data'),
            ('property', 'items'),
            ('wildcard', None),
        ]

    def test_wildcard_with_property(self):
        assert parse_jsonpath('data.items[*].name') == [
            ('property', 'data'),
            ('property', 'items'),
            ('wildcard', None),
            ('property', 'name'),
        ]

    def test_bracket_notation_single_quote(self):
        assert parse_jsonpath("data['profile']['email']") == [
            ('property', 'data'),
            ('property', 'profile'),
            ('property', 'email'),
        ]

    def test_bracket_notation_double_quote(self):
        assert parse_jsonpath('data["profile"]["email"]') == [
            ('property', 'data'),
            ('property', 'profile'),
            ('property', 'email'),
        ]

    def test_recursive_descent(self):
        assert parse_jsonpath('data..email') == [
            ('property', 'data'),
            ('recursive', 'email'),
        ]

    def test_missing_closing_bracket_single_quote(self):
        assert parse_jsonpath("data['profile") is None

    def test_missing_closing_bracket_double_quote(self):
        assert parse_jsonpath('data["profile') is None

    def test_missing_closing_bracket_array_index(self):
        assert parse_jsonpath('data.items[0') is None

    def test_missing_closing_bracket_wildcard(self):
        assert parse_jsonpath('data.items[*') is None

    def test_unclosed_bracket(self):
        assert parse_jsonpath('data[') is None

    def test_standalone_closing_bracket(self):
        assert parse_jsonpath('data]') is None

    def test_invalid_char_in_index(self):
        assert parse_jsonpath('data.items[abc]') is None

    def test_empty_after_dot(self):
        assert parse_jsonpath('data.') is None

    def test_empty_recursive_descent(self):
        assert parse_jsonpath('data..') is None


class TestJsonpathQuery:
    """Tests for JSONPath query evaluation."""

    def test_simple_property(self):
        data = {'data': {'email': 'test@example.com'}}
        steps = [('property', 'data'), ('property', 'email')]
        assert jsonpath_query(data, steps) == ['test@example.com']

    def test_array_index(self):
        data = {'items': [{'name': 'Item 1'}, {'name': 'Item 2'}]}
        steps = [('property', 'items'), ('index', 0), ('property', 'name')]
        assert jsonpath_query(data, steps) == ['Item 1']

    def test_array_wildcard(self):
        data = {'items': [{'name': 'Item 1'}, {'name': 'Item 2'}]}
        steps = [('property', 'items'), ('wildcard', None), ('property', 'name')]
        assert jsonpath_query(data, steps) == ['Item 1', 'Item 2']

    def test_recursive_descent(self):
        data = {
            'data': {
                'profile': {'email': 'test@example.com'},
                'nested': {'info': {'email': 'nested@example.com'}}
            }
        }
        steps = [('property', 'data'), ('recursive', 'email')]
        assert sorted(jsonpath_query(data, steps)) == [
            'nested@example.com',
            'test@example.com'
        ]


class TestExtractJsonField:
    """Tests for extract_json_field function."""

    def test_simple_field(self):
        data = {'data': {'profile': {'email': 'test@example.com'}}}
        assert extract_json_field(data, 'data.profile.email') == ['test@example.com']

    def test_array_wildcard(self):
        data = {
            'data': {
                'items': [
                    {'id': 1, 'name': 'Item 1'},
                    {'id': 2, 'name': 'Item 2'}
                ]
            }
        }
        assert extract_json_field(data, 'data.items[*].name') == ['Item 1', 'Item 2']

    def test_path_not_found(self):
        data = {'data': {'profile': {'email': 'test@example.com'}}}
        assert extract_json_field(data, 'data.nonexistent') is PathNotFound
        assert extract_json_field(data, 'data.profile.nonexistent') is PathNotFound

    def test_json_null_value(self):
        data = {'data': {'profile': {'email': None, 'name': 'John'}}}
        assert extract_json_field(data, 'data.profile.email') == [None]

    def test_boolean_value(self):
        data = {'data': {'enabled': True, 'disabled': False}}
        assert extract_json_field(data, 'data.enabled') == [True]
        assert extract_json_field(data, 'data.disabled') == [False]

    def test_numeric_value(self):
        data = {'data': {'count': 42, 'price': 3.14}}
        assert extract_json_field(data, 'data.count') == [42]
        assert extract_json_field(data, 'data.price') == [3.14]

    def test_recursive_descent(self):
        data = {
            'data': {
                'profile': {'email': 'test@example.com'},
                'items': [{'email': 'item@example.com'}]
            }
        }
        assert sorted(extract_json_field(data, 'data..email')) == [
            'item@example.com',
            'test@example.com'
        ]


class TestProcessExtractFields:
    """Tests for process_extract_fields function."""

    def test_single_field_extraction(self):
        class MockResponse:
            text = json.dumps({'data': {'profile': {'email': 'test@example.com'}}})

        class MockStdout:
            def __init__(self):
                self.buffer = io.BytesIO()
                self.content = ''

            def write(self, text):
                self.content += text

            def flush(self):
                pass

        class MockStderr:
            def __init__(self):
                self.content = ''

            def write(self, text):
                self.content += text

        class MockEnv:
            def __init__(self):
                self.stdout = MockStdout()
                self.stderr = MockStderr()

        env = MockEnv()
        response = MockResponse()

        result = process_extract_fields(env, response, 'data.profile.email')
        assert result is True
        assert env.stdout.content == 'test@example.com\n'
        assert env.stderr.content == ''

    def test_multiple_fields(self):
        class MockResponse:
            text = json.dumps({
                'data': {
                    'profile': {'email': 'test@example.com', 'name': 'John Doe'}
                }
            })

        class MockStdout:
            def __init__(self):
                self.content = ''

            def write(self, text):
                self.content += text

            def flush(self):
                pass

        class MockStderr:
            def __init__(self):
                self.content = ''

            def write(self, text):
                self.content += text

        class MockEnv:
            def __init__(self):
                self.stdout = MockStdout()
                self.stderr = MockStderr()

        env = MockEnv()
        response = MockResponse()

        result = process_extract_fields(env, response, 'data.profile.email,data.profile.name')
        assert result is True
        assert 'test@example.com\n' in env.stdout.content
        assert 'John Doe\n' in env.stdout.content

    def test_path_not_found_error(self):
        class MockResponse:
            text = json.dumps({'data': {'profile': {'email': 'test@example.com'}}})

        class MockStdout:
            def __init__(self):
                self.content = ''

            def write(self, text):
                self.content += text

            def flush(self):
                pass

        class MockStderr:
            def __init__(self):
                self.content = ''

            def write(self, text):
                self.content += text

        class MockEnv:
            def __init__(self):
                self.stdout = MockStdout()
                self.stderr = MockStderr()

        env = MockEnv()
        response = MockResponse()

        result = process_extract_fields(env, response, 'data.nonexistent')
        assert result is False
        assert 'error: path "data.nonexistent" not found in response\n' in env.stderr.content

    def test_json_null_output(self):
        class MockResponse:
            text = json.dumps({'data': {'email': None}})

        class MockStdout:
            def __init__(self):
                self.content = ''

            def write(self, text):
                self.content += text

            def flush(self):
                pass

        class MockStderr:
            def __init__(self):
                self.content = ''

            def write(self, text):
                self.content += text

        class MockEnv:
            def __init__(self):
                self.stdout = MockStdout()
                self.stderr = MockStderr()

        env = MockEnv()
        response = MockResponse()

        result = process_extract_fields(env, response, 'data.email')
        assert result is True
        assert env.stdout.content == 'null\n'

    def test_boolean_output(self):
        class MockResponse:
            text = json.dumps({'data': {'enabled': True, 'disabled': False}})

        class MockStdout:
            def __init__(self):
                self.content = ''

            def write(self, text):
                self.content += text

            def flush(self):
                pass

        class MockStderr:
            def __init__(self):
                self.content = ''

            def write(self, text):
                self.content += text

        class MockEnv:
            def __init__(self):
                self.stdout = MockStdout()
                self.stderr = MockStderr()

        env = MockEnv()
        response = MockResponse()

        result = process_extract_fields(env, response, 'data.enabled,data.disabled')
        assert result is True
        assert 'true\n' in env.stdout.content
        assert 'false\n' in env.stdout.content

    def test_array_output(self):
        class MockResponse:
            text = json.dumps({'data': {'items': [1, 2, 3]}})

        class MockStdout:
            def __init__(self):
                self.content = ''

            def write(self, text):
                self.content += text

            def flush(self):
                pass

        class MockStderr:
            def __init__(self):
                self.content = ''

            def write(self, text):
                self.content += text

        class MockEnv:
            def __init__(self):
                self.stdout = MockStdout()
                self.stderr = MockStderr()

        env = MockEnv()
        response = MockResponse()

        result = process_extract_fields(env, response, 'data.items[*]')
        assert result is True
        assert env.stdout.content == '1\n2\n3\n'

    def test_invalid_json_response(self):
        class MockResponse:
            text = 'not valid json'

        class MockStdout:
            def __init__(self):
                self.content = ''

            def write(self, text):
                self.content += text

            def flush(self):
                pass

        class MockStderr:
            def __init__(self):
                self.content = ''

            def write(self, text):
                self.content += text

        class MockEnv:
            def __init__(self):
                self.stdout = MockStdout()
                self.stderr = MockStderr()

        env = MockEnv()
        response = MockResponse()

        result = process_extract_fields(env, response, 'data.email')
        assert result is False
        assert 'error: response body is not valid JSON\n' in env.stderr.content

    def test_malformed_jsonpath_missing_closing_bracket(self):
        class MockResponse:
            text = json.dumps({'data': {'profile': {'email': 'test@example.com'}}})

        class MockStdout:
            def __init__(self):
                self.content = ''

            def write(self, text):
                self.content += text

            def flush(self):
                pass

        class MockStderr:
            def __init__(self):
                self.content = ''

            def write(self, text):
                self.content += text

        class MockEnv:
            def __init__(self):
                self.stdout = MockStdout()
                self.stderr = MockStderr()

        env = MockEnv()
        response = MockResponse()

        result = process_extract_fields(env, response, "data['profile")
        assert result is False
        assert 'error: path "data[\'profile" not found in response\n' in env.stderr.content

    def test_malformed_jsonpath_invalid_index(self):
        class MockResponse:
            text = json.dumps({'data': {'items': [1, 2, 3]}})

        class MockStdout:
            def __init__(self):
                self.content = ''

            def write(self, text):
                self.content += text

            def flush(self):
                pass

        class MockStderr:
            def __init__(self):
                self.content = ''

            def write(self, text):
                self.content += text

        class MockEnv:
            def __init__(self):
                self.stdout = MockStdout()
                self.stderr = MockStderr()

        env = MockEnv()
        response = MockResponse()

        result = process_extract_fields(env, response, 'data.items[abc]')
        assert result is False
        assert 'error: path "data.items[abc]" not found in response\n' in env.stderr.content

    def test_malformed_jsonpath_standalone_bracket(self):
        class MockResponse:
            text = json.dumps({'data': {'profile': {'email': 'test@example.com'}}})

        class MockStdout:
            def __init__(self):
                self.content = ''

            def write(self, text):
                self.content += text

            def flush(self):
                pass

        class MockStderr:
            def __init__(self):
                self.content = ''

            def write(self, text):
                self.content += text

        class MockEnv:
            def __init__(self):
                self.stdout = MockStdout()
                self.stderr = MockStderr()

        env = MockEnv()
        response = MockResponse()

        result = process_extract_fields(env, response, 'data]')
        assert result is False
        assert 'error: path "data]" not found in response\n' in env.stderr.content

    def test_malformed_jsonpath_empty_after_dot(self):
        class MockResponse:
            text = json.dumps({'data': {'profile': {'email': 'test@example.com'}}})

        class MockStdout:
            def __init__(self):
                self.content = ''

            def write(self, text):
                self.content += text

            def flush(self):
                pass

        class MockStderr:
            def __init__(self):
                self.content = ''

            def write(self, text):
                self.content += text

        class MockEnv:
            def __init__(self):
                self.stdout = MockStdout()
                self.stderr = MockStderr()

        env = MockEnv()
        response = MockResponse()

        result = process_extract_fields(env, response, 'data.')
        assert result is False
        assert 'error: path "data." not found in response\n' in env.stderr.content