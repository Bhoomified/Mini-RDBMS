"""Run Studio's isolated experiment from an installed checkout."""
import argparse
import json
from mini_rdbms.integration.labs import benchmark

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rows", type=int, default=1000)
    print(json.dumps(benchmark(parser.parse_args().rows), indent=2))
