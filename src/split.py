#!/usr/bin/env python3
from typing import List, Optional
from pathlib import Path
import argparse
import logging
from lib.core import split_and_tag_audio_file


def main():
    logging.basicConfig(level=logging.INFO)
    parser = argparse.ArgumentParser()
    parser.add_argument('--input-audio', type=Path, required=True, help='the file path of the input audio in mp3 format')
    parser.add_argument('--mbz-file-path', type=Path, required=True, help='the file path of the audio track description file describing the input audio file (in musicbrainz json file format)')
    parser.add_argument('--output-dir', type=Path, required=True, help='the root path where the output files are expected to go')
    parser.add_argument('--min-silence-duration', type=float, default=1.0, help='the minimum duration (in seconds) of a silence to be considered as a split point (default: 1.0 second)')
    parser.epilog = '\
        eg\
            ./src/split.py --input-audio ~/private/Music/kill-bill-vol1/all.mp3 --mbz-file-path ./db/musicbrainz/release/30863582-a315-4b0e-acea-bd95f451276d.json --output-dir ~/private/Music/kill-bill-vol1/tracks'
    args = parser.parse_args()
    print(args)
    split_and_tag_audio_file(args.input_audio, args.mbz_file_path, args.output_dir, args.min_silence_duration)


main()
