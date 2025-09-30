#!/usr/bin/env python3
from pathlib import Path
import argparse
import logging
from lib.core import split_audio_file


def main():
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser(description='splits an audio file based on the silences it detects')
    parser.add_argument('--input-audio', type=Path, required=True, help='the file path of the input audio in mp3 format')
    parser.add_argument('--output-dir', type=Path, required=True, help='the root path where the output files are expected to go')
    parser.add_argument('--min-silence-duration', type=float, default=1.0, help='the minimum duration (in seconds) of a silence to be considered as a split point (default: 1.0 second)')
    parser.epilog = '\
        eg\
            ./src/splitaudio.py --input-audio ~/private/Music/kill-bill-vol1/all.mp3 --output-dir ~/private/Music/kill-bill-vol1/tracks'
    args = parser.parse_args()
    print(args)
    split_audio_file(args.input_audio, args.output_dir, args.min_silence_duration)


main()
