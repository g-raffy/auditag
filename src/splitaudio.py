#!/usr/bin/env python3
from pathlib import Path
import argparse
import logging
from lib.core import split_audio_file


def main():
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser()
    parser.add_argument('--input-audio', type=Path, required=True, help='the file path of the input audio in mp3 format')
    parser.add_argument('--output-dir', type=Path, required=True, help='the root path where the output files are expected to go')
    parser.epilog = '\
        eg\
            ./src/splitaudio.py --input-audio ~/private/Music/kill-bill-vol1/all.mp3 --output-dir ~/private/Music/kill-bill-vol1/tracks'
    args = parser.parse_args()
    print(args)
    split_audio_file(args.input_audio, args.output_dir)


main()
