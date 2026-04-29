import json
import time
import pytest
import tempfile
from pathlib import Path

from httpie.status import ExitStatus
from httpie.core import read_batch_requests, send_batch_request
from httpie.context import Environment
from tests.utils import MockEnvironment


class TestBatchRequests:
    def test_read_batch_requests_valid(self):
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            f.write('{"url": "http://example.org/1"}\n')
            f.write('{"url": "http://example.org/2", "method": "POST", "data": {"foo": "bar"}}\n')
            f.write('{"url": "http://example.org/3", "headers": {"X-Test": "value"}}\n')
            temp_path = f.name
        
        try:
            requests = read_batch_requests(temp_path)
            assert len(requests) == 3
            assert requests[0]['url'] == 'http://example.org/1'
            assert requests[0]['method'] == 'GET'
            assert requests[1]['method'] == 'POST'
            assert requests[1]['data'] == {'foo': 'bar'}
            assert requests[2]['headers'] == {'X-Test': 'value'}
        finally:
            Path(temp_path).unlink()

    def test_read_batch_requests_empty_lines(self):
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            f.write('\n')
            f.write('{"url": "http://example.org/1"}\n')
            f.write('\n')
            f.write('{"url": "http://example.org/2"}\n')
            f.write('\n')
            temp_path = f.name
        
        try:
            requests = read_batch_requests(temp_path)
            assert len(requests) == 2
        finally:
            Path(temp_path).unlink()

    def test_read_batch_requests_missing_url(self):
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            f.write('{"method": "GET"}\n')
            temp_path = f.name
        
        try:
            with pytest.raises(ValueError, match='Missing "url" field'):
                read_batch_requests(temp_path)
        finally:
            Path(temp_path).unlink()

    def test_read_batch_requests_invalid_json(self):
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            f.write('{invalid json}\n')
            temp_path = f.name
        
        try:
            with pytest.raises(ValueError, match='Invalid JSON'):
                read_batch_requests(temp_path)
        finally:
            Path(temp_path).unlink()

    def test_read_batch_requests_empty_file(self):
        with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
            temp_path = f.name
        
        try:
            requests = read_batch_requests(temp_path)
            assert len(requests) == 0
        finally:
            Path(temp_path).unlink()


def test_batch_concurrency_is_effective(httpbin):
    delay_url = f'{httpbin.url}/delay/1'
    
    with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
        for i in range(5):
            f.write(f'{{"url": "{delay_url}"}}\n')
        temp_path = f.name
    
    try:
        env = MockEnvironment()
        env.stdout_isatty = False
        
        import argparse
        args = argparse.Namespace()
        args.batch = open(temp_path, 'r')
        args.concurrency = 5
        
        from httpie.core import run_batch_mode
        
        start_time = time.time()
        exit_status = run_batch_mode(args, env)
        total_time = time.time() - start_time
        
        args.batch.close()
        
        assert exit_status == ExitStatus.SUCCESS, f'Expected success, got {exit_status}'
        
        env.stdout.seek(0)
        output = env.stdout.read()
        assert '=== Summary ===' in output
        assert 'Total: 5' in output
        assert 'Success: 5' in output
        assert 'Failed: 0' in output
        
        assert total_time < 3, f'Expected concurrent execution to take <3s with concurrency=5, took {total_time:.2f}s'
    
    finally:
        Path(temp_path).unlink()


def test_batch_sequential_vs_concurrent(httpbin):
    delay_url = f'{httpbin.url}/delay/1'
    
    with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
        for i in range(3):
            f.write(f'{{"url": "{delay_url}"}}\n')
        temp_path = f.name
    
    try:
        import argparse
        
        args_sequential = argparse.Namespace()
        args_sequential.batch = open(temp_path, 'r')
        args_sequential.concurrency = 1
        
        env_sequential = MockEnvironment()
        env_sequential.stdout_isatty = False
        
        from httpie.core import run_batch_mode
        
        start_seq = time.time()
        exit_seq = run_batch_mode(args_sequential, env_sequential)
        time_seq = time.time() - start_seq
        args_sequential.batch.close()
        
        assert exit_seq == ExitStatus.SUCCESS, f'Sequential failed with status {exit_seq}'
        
        args_concurrent = argparse.Namespace()
        args_concurrent.batch = open(temp_path, 'r')
        args_concurrent.concurrency = 3
        
        env_concurrent = MockEnvironment()
        env_concurrent.stdout_isatty = False
        
        start_conc = time.time()
        exit_conc = run_batch_mode(args_concurrent, env_concurrent)
        time_conc = time.time() - start_conc
        args_concurrent.batch.close()
        
        assert exit_conc == ExitStatus.SUCCESS, f'Concurrent failed with status {exit_conc}'
        
        assert time_seq >= 3, f'Sequential should take at least 3s (3 requests × 1s delay), took {time_seq:.2f}s'
        assert time_conc < 2, f'Concurrent should take <2s with concurrency=3, took {time_conc:.2f}s'
        assert time_conc < time_seq * 0.5, (
            f'Concurrent ({time_conc:.2f}s) should be at least 2x faster than sequential ({time_seq:.2f}s)'
        )
    
    finally:
        Path(temp_path).unlink()


@pytest.mark.parametrize('concurrency', [1, 3, 5])
def test_batch_concurrency_param(httpbin, concurrency):
    with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
        for i in range(5):
            f.write(f'{{"url": "{httpbin.url}/get?n={i}"}}\n')
        temp_path = f.name
    
    try:
        env = MockEnvironment()
        env.stdout_isatty = False
        
        import argparse
        args = argparse.Namespace()
        args.batch = open(temp_path, 'r')
        args.concurrency = concurrency
        
        from httpie.core import run_batch_mode
        exit_status = run_batch_mode(args, env)
        
        assert exit_status == ExitStatus.SUCCESS, f'Expected success, got {exit_status}'
        
        env.stdout.seek(0)
        output = env.stdout.read()
        
        assert '=== Summary ===' in output
        assert 'Total: 5' in output
        assert 'Success: 5' in output
        
        args.batch.close()
    finally:
        Path(temp_path).unlink()


def test_batch_with_failure(httpbin):
    with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
        f.write(f'{{"url": "{httpbin.url}/status/200"}}\n')
        f.write(f'{{"url": "{httpbin.url}/status/404"}}\n')
        f.write(f'{{"url": "{httpbin.url}/status/500"}}\n')
        temp_path = f.name
    
    try:
        env = MockEnvironment()
        env.stdout_isatty = False
        
        import argparse
        args = argparse.Namespace()
        args.batch = open(temp_path, 'r')
        args.concurrency = 1
        
        from httpie.core import run_batch_mode
        exit_status = run_batch_mode(args, env)
        
        assert exit_status == ExitStatus.ERROR
        
        env.stdout.seek(0)
        output = env.stdout.read()
        
        assert 'Failed requests:' in output
        assert '404' in output
        assert '500' in output
        
        args.batch.close()
    finally:
        Path(temp_path).unlink()


def test_batch_all_success(httpbin):
    with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
        f.write(f'{{"url": "{httpbin.url}/status/200"}}\n')
        f.write(f'{{"url": "{httpbin.url}/status/201"}}\n')
        temp_path = f.name
    
    try:
        env = MockEnvironment()
        env.stdout_isatty = False
        
        import argparse
        args = argparse.Namespace()
        args.batch = open(temp_path, 'r')
        args.concurrency = 2
        
        from httpie.core import run_batch_mode
        exit_status = run_batch_mode(args, env)
        
        assert exit_status == ExitStatus.SUCCESS
        
        env.stdout.seek(0)
        output = env.stdout.read()
        
        assert 'Success: 2' in output
        assert 'Failed: 0' in output
        
        args.batch.close()
    finally:
        Path(temp_path).unlink()