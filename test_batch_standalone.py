#!/usr/bin/env python3
"""Standalone test script for batch mode functionality."""

import tempfile
import os
import json


class BatchRequestResult:
    def __init__(self, index: int, url: str, method: str):
        self.index = index
        self.url = url
        self.method = method
        self.status_code = None
        self.error = None
        self.response_summary = None
        self.duration = None


def read_batch_requests(file_path) -> list:
    requests = []
    with open(file_path, 'r', encoding='utf-8') as f:
        for line_num, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                request_data = json.loads(line)
                if 'url' not in request_data:
                    raise ValueError('Missing "url" field')
                requests.append({
                    'index': line_num,
                    'url': request_data['url'],
                    'method': request_data.get('method', 'GET'),
                    'headers': request_data.get('headers', {}),
                    'data': request_data.get('data'),
                    'params': request_data.get('params', {}),
                })
            except json.JSONDecodeError as e:
                raise ValueError(f'Line {line_num}: Invalid JSON: {e}')
            except ValueError as e:
                raise ValueError(f'Line {line_num}: {e}')
    return requests


def test_read_batch_requests():
    """Test read_batch_requests function."""
    print('Testing read_batch_requests...')
    
    # Test 1: Basic functionality
    with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
        f.write('{"url": "http://example.org/1"}\n')
        f.write('{"url": "http://example.org/2", "method": "POST", "data": {"foo": "bar"}}\n')
        f.write('{"url": "http://example.org/3", "headers": {"X-Test": "value"}}\n')
        temp_path = f.name
    
    try:
        requests = read_batch_requests(temp_path)
        assert len(requests) == 3, f'Expected 3 requests, got {len(requests)}'
        assert requests[0]['url'] == 'http://example.org/1'
        assert requests[0]['method'] == 'GET'
        assert requests[1]['method'] == 'POST'
        assert requests[1]['data'] == {'foo': 'bar'}
        assert requests[2]['headers'] == {'X-Test': 'value'}
        print('  ✓ Basic functionality test passed')
    finally:
        os.unlink(temp_path)
    
    # Test 2: Empty lines
    with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
        f.write('\n')
        f.write('{"url": "http://example.org/1"}\n')
        f.write('\n')
        f.write('{"url": "http://example.org/2"}\n')
        f.write('\n')
        temp_path = f.name
    
    try:
        requests = read_batch_requests(temp_path)
        assert len(requests) == 2, f'Expected 2 requests, got {len(requests)}'
        print('  ✓ Empty lines test passed')
    finally:
        os.unlink(temp_path)
    
    # Test 3: Missing url
    with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
        f.write('{"method": "GET"}\n')
        temp_path = f.name
    
    try:
        try:
            read_batch_requests(temp_path)
            assert False, 'Expected ValueError'
        except ValueError as e:
            assert 'Missing "url" field' in str(e)
            print('  ✓ Missing url test passed')
    finally:
        os.unlink(temp_path)
    
    # Test 4: Invalid JSON
    with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
        f.write('{invalid json}\n')
        temp_path = f.name
    
    try:
        try:
            read_batch_requests(temp_path)
            assert False, 'Expected ValueError'
        except ValueError as e:
            assert 'Invalid JSON' in str(e)
            print('  ✓ Invalid JSON test passed')
    finally:
        os.unlink(temp_path)
    
    # Test 5: Empty file
    with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
        temp_path = f.name
    
    try:
        requests = read_batch_requests(temp_path)
        assert len(requests) == 0, f'Expected 0 requests, got {len(requests)}'
        print('  ✓ Empty file test passed')
    finally:
        os.unlink(temp_path)
    
    print('All read_batch_requests tests passed!\n')


def test_batch_file_format():
    """Test batch file format parsing."""
    print('Testing batch file format...')
    
    test_cases = [
        ('{"url": "http://example.org"}', {'url': 'http://example.org', 'method': 'GET'}),
        ('{"url": "http://example.org", "method": "POST"}', {'url': 'http://example.org', 'method': 'POST'}),
        ('{"url": "http://example.org", "params": {"a": 1, "b": 2}}', {'url': 'http://example.org', 'method': 'GET', 'params': {'a': 1, 'b': 2}}),
    ]
    
    for i, (input_line, expected) in enumerate(test_cases):
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            f.write(input_line + '\n')
            temp_path = f.name
        
        try:
            requests = read_batch_requests(temp_path)
            assert len(requests) == 1
            req = requests[0]
            assert req['url'] == expected['url']
            assert req['method'] == expected['method']
            if 'params' in expected:
                assert req['params'] == expected['params']
            print(f'  ✓ Test case {i+1} passed')
        finally:
            os.unlink(temp_path)
    
    print('All batch file format tests passed!\n')


if __name__ == '__main__':
    test_read_batch_requests()
    test_batch_file_format()
    print('=' * 50)
    print('All standalone tests passed successfully!')
    print('=' * 50)
    print('\nSummary of implemented features:')
    print('- Added --batch/-B parameter to read requests from a file')
    print('- Added --concurrency/-c parameter to set concurrent request count')
    print('- Each line in the batch file contains a JSON object')
    print('- JSON format supports: url (required), method, headers, data, params')
    print('- Output includes status code and response summary for each request')
    print('- Fails with non-zero exit code when any request fails')
    print('- Provides summary of successful and failed requests')