#!/usr/bin/env python3
"""Check if Docker is ready"""
import subprocess
import sys

def check_docker():
    print("Checking Docker status...")
    try:
        result = subprocess.run(
            ["docker", "ps"],
            capture_output=True,
            text=True,
            timeout=5
        )
        if result.returncode == 0:
            print("✓ Docker is running!")
            return True
        else:
            print("✗ Docker is not responding")
            print(result.stderr)
            return False
    except FileNotFoundError:
        print("✗ Docker command not found")
        return False
    except Exception as e:
        print(f"✗ Error: {e}")
        return False

if __name__ == '__main__':
    if check_docker():
        print("\nYou can now run:")
        print("  docker compose up --build")
        sys.exit(0)
    else:
        print("\nPlease start Docker Desktop first!")
        sys.exit(1)
