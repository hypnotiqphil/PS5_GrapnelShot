#!/usr/bin/env python3
"""gpu/vk/dark_watch.h: a part of the picture that goes black for a while is said once with how long it lasted; light that changes is not."""
import os, subprocess, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
def main():
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(["g++", "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-fsanitize=address,undefined", os.path.join(HERE, "dark_watch_test.cpp"), "-o", d + "/t"], check=True)
        print(subprocess.run([d + "/t"], check=True, capture_output=True, text=True).stdout.strip())
if __name__ == "__main__":
    main()
