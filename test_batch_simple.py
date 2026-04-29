#!/usr/bin/env python3
"""Simple test script for batch mode functionality."""

import tempfile
import os
import sys
sys.path.insert(0, '/bigdata/solo-coder/httpie')


def test_read_batch_requests():
    """Test read_batch_requests function."""
    from httpie.core import read_batch_requests
    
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


def test_batch_mode_integration():
    """Test batch mode integration with real HTTP requests."""
    from httpie.core import run_batch_mode
    from httpie.context import Environment
    
    print('Testing batch mode integration...')
    
    with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
        f.write('{"url": "http://httpbin.org/status/200"}\n')
        f.write('{"url": "http://httpbin.org/status/201"}\n')
        temp_path = f.name
    
    try:
        env = Environment()
        env.stdout_isatty = False
        
        import argparse
        args = argparse.Namespace()
        args.batch = open(temp_path, 'r')
        args.concurrency = 2
        
        exit_status = run_batch_mode(args, env)
        
        print(f'  Exit status: {exit_status}')
        
        env.stdout.seek(0)
        output = env.stdout.read()
        print(f'  Output contains Summary: {"=== Summary ===" in output}')
        print(f'  Output contains Total: {"Total: 2" in output}')
        
        args.batch.close()
        
        assert exit_status == 0, f'Expected success exit status, got {exit_status}'
        assert '=== Summary ===' in output
        assert 'Total: 2' in output
        print('  ✓ Integration test passed')
        
    except Exception as e:
        print(f'  ✗ Integration test failed: {e}')
        import traceback
        traceback.print_exc()
    finally:
        os.unlink(temp_path)
    
    print('Integration test completed!\n')


if __name__ == '__main__':
    test_read_batch_requests()
    test_batch_mode_integration()
    print('All tests completed!')