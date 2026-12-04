#!/usr/bin/env python3
"""Run all tests and show summary"""
import subprocess
import sys


def run_command(cmd, description):
    """Run a command and report results"""
    print(f"\n{'='*60}")
    print(f"{description}")
    print(f"{'='*60}")
    
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    print(result.stdout)
    if result.stderr:
        print(result.stderr)
    
    return result.returncode == 0


def main():
    """Run all test suites"""
    print("\n" + "="*60)
    print("RUNNING ALL TESTS")
    print("="*60)
    
    results = {}
    
    # System tests
    results['system'] = run_command(
        'python test_system.py',
        'SYSTEM TESTS (Core Functionality)'
    )
    
    # Unit tests
    results['pytest'] = run_command(
        'python -m pytest tests/ -v --tb=short',
        'UNIT & INTEGRATION TESTS (pytest)'
    )
    
    # Summary
    print("\n" + "="*60)
    print("TEST SUMMARY")
    print("="*60)
    
    all_passed = True
    for name, passed in results.items():
        status = "✓ PASS" if passed else "✗ FAIL"
        print(f"{name:20s} {status}")
        if not passed:
            all_passed = False
    
    print("="*60)
    
    if all_passed:
        print("\n✓ ALL TEST SUITES PASSED")
        return 0
    else:
        print("\n✗ SOME TESTS FAILED")
        return 1


if __name__ == '__main__':
    sys.exit(main())
