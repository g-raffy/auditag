#!/usr/bin/env python3
from typing import List, Optional
from pathlib import Path
import json
import logging
import subprocess
import abc
from datetime import datetime, timedelta


class TimeRange:
    def __init__(self, start: float, end: float):
        assert start <= end
        self.start = start
        self.end = end

    def duration(self) -> float:
        return self.end - self.start

    def __repr__(self):
        return f'TimeRange({self.start}, {self.end})'


def find_silence_segments(audio_file_path: Path, audio_length_seconds: float, min_silence_duration: float) -> List[TimeRange]:
    # min_silence_duration : in seconds
    silences = []
    # find the silence positions in the input mp3 file
    result = subprocess.run(['ffmpeg', '-i', str(audio_file_path), '-af', f'silencedetect=n=-50dB:d={min_silence_duration}', '-f', 'null', '-'], capture_output=True, text=True, check=True)
    silence_starts = []
    silence_ends = []
    for line in result.stderr.splitlines():
        if 'silence_start' in line:
            silence_starts.append(float(line.split('silence_start: ')[1]))
        elif 'silence_end' in line:
            silence_ends.append(float(line.split('silence_end: ')[1].split(' | ')[0]))
    assert len(silence_starts) == len(silence_ends)

    epsilon = 0.01  # in seconds
    forced_silence_duration = 0.1  # in seconds
    silences = [TimeRange(start, end) for start, end in zip(silence_starts, silence_ends)]
    if len(silences) > 0:
        # check if there is silence at the start of the file
        if silences[0].start > epsilon:
            logging.warning('adding a forced silence at the start of the file because the first silence starts at %f s instead of 0.0 s', silences[0].start)
            # add a tiny forced silence at the start of the file, hoping that it is silent
            silences.insert(0, TimeRange(0.0, forced_silence_duration))

        # check if there is silence at the end of the file
        if silences[-1].end < audio_length_seconds - epsilon:
            logging.warning('adding a forced silence at the end of the file because the last silence ends at %f s instead of %s s', silences[-1].end, audio_length_seconds)
            # add a tiny forced silence at the start of the file, hoping that it is silent
            silences.append(TimeRange(audio_length_seconds - forced_silence_duration, audio_length_seconds))

    return silences


def get_real_silence_ranges(real_track_ranges: List[TimeRange], sample_total_duration: float) -> List[TimeRange]:
    num_tracks = len(real_track_ranges)
    real_silence_ranges = []
    real_silence_ranges.append(TimeRange(0.0, real_track_ranges[0].start))
    for i in range(num_tracks - 1):
        silence_start = real_track_ranges[i].end
        silence_end = real_track_ranges[i + 1].start
        real_silence_ranges.append(TimeRange(silence_start, silence_end))
    real_silence_ranges.append(TimeRange(real_track_ranges[-1].end, sample_total_duration))
    return real_silence_ranges


def is_in_real_silence(time: float, real_silence_ranges: List[TimeRange]) -> bool:
    for silence_range in real_silence_ranges:
        if time >= silence_range.start and time <= silence_range.end:
            return True
    return False


def check_track_ranges_validity(track_ranges: List[TimeRange], silences: List[TimeRange], sample_total_duration: float) -> bool:
    # check that both start and end of adjusted ranges fall in silence segments
    for track_index, adjusted_track_range in enumerate(track_ranges):
        assert is_in_real_silence(adjusted_track_range.start, silences), f'track {track_index + 1} start time ({adjusted_track_range.start}) does not fall in a silence segment: {silences}'
        assert is_in_real_silence(adjusted_track_range.end, silences), f'track {track_index + 1} end time ({adjusted_track_range.start}) does not fall in a silence segment: {silences}'
        assert adjusted_track_range.end <= sample_total_duration, f'track {track_index + 1} end time ({adjusted_track_range.end}) exceeds the total sample duration ({sample_total_duration})'


class ITrackRangeAdjuster(abc.ABC):
    @abc.abstractmethod
    def adjust_track_ranges(self, real_track_ranges: List[TimeRange], tracks_expected_durations: List[float], sample_total_duration: float) -> List[TimeRange]:
        pass


class UnexplainedSilenceSpreader(ITrackRangeAdjuster):
    ''' An adjuster that equally spreads the unexplained silence time between tracks '''
    snap_to_seconds: bool

    def __init__(self, snap_to_seconds: bool = False):
        super().__init__()
        self.snap_to_seconds = snap_to_seconds

    def adjust_track_ranges(self, real_track_ranges: List[TimeRange], tracks_expected_durations: List[float], sample_total_duration: float) -> List[TimeRange]:

        assert len(real_track_ranges) == len(tracks_expected_durations)
        num_tracks = len(real_track_ranges)
        real_durations = [tr.duration() for tr in real_track_ranges]

        for track_index in range(num_tracks):
            assert real_durations[track_index] > 0.0
            assert real_durations[track_index] <= tracks_expected_durations[track_index]
            real_track_range = real_track_ranges[track_index]
            assert real_track_range.start >= 0.0
            assert real_track_range.end <= sample_total_duration

        real_silence_ranges = get_real_silence_ranges(real_track_ranges, sample_total_duration)

        total_expected_silences = sample_total_duration - sum(tracks_expected_durations)
        avg_expected_silence = total_expected_silences / (num_tracks - 1)

        adjusted_track_ranges = []
        track_start = 0.0
        for track_index, expected_duration in enumerate(tracks_expected_durations):
            adjusted_track_range = TimeRange(track_start, track_start + expected_duration)
            adjusted_track_ranges.append(adjusted_track_range)
            track_start = adjusted_track_range.end + avg_expected_silence
            if self.snap_to_seconds:
                track_start = float(round(track_start))

        check_track_ranges_validity(adjusted_track_ranges, real_silence_ranges, sample_total_duration)

        assert len(adjusted_track_ranges) == len(real_track_ranges)
        return adjusted_track_ranges


class TrackCenterer(ITrackRangeAdjuster):
    ''' An adjuster that centers each track in the middle of the real track range '''
    snap_to_seconds: bool

    def __init__(self, snap_to_seconds: bool = False):
        super().__init__()
        self.snap_to_seconds = snap_to_seconds

    def adjust_track_ranges(self, real_track_ranges: List[TimeRange], tracks_expected_durations: List[float], sample_total_duration: float) -> List[TimeRange]:
        assert len(real_track_ranges) == len(tracks_expected_durations)
        num_tracks = len(real_track_ranges)
        real_durations = [tr.duration() for tr in real_track_ranges]

        for track_index in range(num_tracks):
            assert real_durations[track_index] > 0.0
            assert real_durations[track_index] <= tracks_expected_durations[track_index], f'track {track_index + 1} real duration ({real_durations[track_index]}) exceeds the expected duration ({tracks_expected_durations[track_index]} ({str(timedelta(seconds=tracks_expected_durations[track_index]))})); this means that the track contents are not the expected ones'
            real_track_range = real_track_ranges[track_index]
            assert real_track_range.start >= 0.0
            assert real_track_range.end <= sample_total_duration

        adjusted_track_ranges = []
        for track_index, (real_track_range, expected_duration) in enumerate(zip(real_track_ranges, tracks_expected_durations)):
            real_center = (real_track_range.start + real_track_range.end) / 2.0
            adjusted_start = real_center - expected_duration / 2.0
            if self.snap_to_seconds:
                adjusted_start = float(round(adjusted_start))
            assert adjusted_start >= 0.0, f'track {track_index + 1} adjusted start time is negative: {adjusted_start}'
            adjusted_end = adjusted_start + expected_duration
            assert adjusted_end <= sample_total_duration, f'track {track_index + 1} adjusted end time exceeds the total sample duration: {adjusted_end} > {sample_total_duration}'
            adjusted_track_range = TimeRange(adjusted_start, adjusted_end)
            adjusted_track_ranges.append(adjusted_track_range)

        real_silence_ranges = get_real_silence_ranges(real_track_ranges, sample_total_duration)
        check_track_ranges_validity(adjusted_track_ranges, real_silence_ranges, sample_total_duration)

        assert len(adjusted_track_ranges) == len(real_track_ranges)
        return adjusted_track_ranges


def get_track_ranges(audio_file_path: Path, min_silence_duration: float) -> List[TimeRange]:
    wanted_silence_duration = 1.0  # in seconds

    # get the length of the input mp3 file
    result = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'default=noprint_wrappers=1:nokey=1', str(audio_file_path)], capture_output=True, text=True, check=True)
    audio_length_seconds = float(result.stdout.strip())
    logging.info('length of the input audio file: %.2f seconds', audio_length_seconds)

    silences = find_silence_segments(audio_file_path, audio_length_seconds, min_silence_duration)
    logging.info('detected %d silences', len(silences))
    for i, silence in enumerate(silences):
        logging.info('silence %2d: start=%.2f end=%.2f duration=%.2f', i + 1, silence.start, silence.end, silence.duration())

    num_tracks = len(silences) - 1
    track_ranges = []
    for track_index in range(num_tracks):
        silence_before = silences[track_index]
        silence_after = silences[track_index + 1]
        track_time_range = TimeRange(silence_before.end, silence_after.start)
        if silence_before.duration() > wanted_silence_duration:
            track_time_range.start -= wanted_silence_duration
        else:
            track_time_range.start -= silence_before.duration()
        if silence_after.duration() > wanted_silence_duration:
            track_time_range.end += wanted_silence_duration
        else:
            track_time_range.end += silence_after.duration()
        track_ranges.append(track_time_range)
        duration = track_time_range.duration()
        logging.info('track %2d: start=%.2f s end=%.2f s real duration=%.2f s (%s)', track_index + 1, track_time_range.start, track_time_range.end, duration, str(timedelta(seconds=duration)))

    return track_ranges


def get_adjusted_track_ranges(audio_file_path: Path, tracks_expected_durations: List[float], min_silence_duration: float) -> List[TimeRange]:
    # get the length of the input mp3 file
    result = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'default=noprint_wrappers=1:nokey=1', str(audio_file_path)], capture_output=True, text=True, check=True)
    audio_length_seconds = float(result.stdout.strip())
    logging.info('length of the input audio file: %.2f seconds', audio_length_seconds)
    avg_silence = (audio_length_seconds - sum(tracks_expected_durations)) / (len(tracks_expected_durations) - 1)
    logging.info('average silence between tracks: %.2f seconds', avg_silence)

    silences = find_silence_segments(audio_file_path, audio_length_seconds, min_silence_duration)
    logging.info('detected %d silences', len(silences))
    for i, silence in enumerate(silences):
        logging.info('silence %2d: start=%.2f end=%.2f duration=%.2f', i + 1, silence.start, silence.end, silence.duration())

    assert len(silences) == len(tracks_expected_durations) + 1, f'the number of detected silences is not compatible with the number of tracks ({len(tracks_expected_durations) + 1} silences are expected for {len(tracks_expected_durations)} tracks)'

    shorten_last_silence = True
    max_silence_duration = 3.0  # in seconds
    if shorten_last_silence:
        # shorten the last silence if it is too long (for some reason some of my mp3 have a bery long silence at the end, like 10 seconds or more)
        last_silence = silences[-1]
        if last_silence.duration() > max_silence_duration:
            logging.info('shortening the last silence from %.2f to %.2f seconds', last_silence.duration(), max_silence_duration)
            audio_length_seconds -= last_silence.duration() - max_silence_duration

    real_track_ranges = []
    for track_index, track_duration in enumerate(tracks_expected_durations):
        track_time_range = TimeRange(silences[track_index].end, silences[track_index + 1].start)
        real_track_ranges.append(track_time_range)
        real_duration = track_time_range.duration()
        logging.info('track %2d: start=%.2f s end=%.2f s real duration=%.2f s (%s) (official duration: %.2f s (%s))', track_index + 1, track_time_range.start, track_time_range.end, real_duration, str(timedelta(seconds=real_duration)), track_duration, str(timedelta(seconds=track_duration)))

    # adjuster = UnexplainedSilenceSpreader()
    adjuster = TrackCenterer(snap_to_seconds=True)

    adjusted_track_ranges = adjuster.adjust_track_ranges(real_track_ranges, tracks_expected_durations, audio_length_seconds)
    logging.info('after adjustment:')
    for track_index, (real_track_range, adjusted_track_range, expected_duration) in enumerate(zip(real_track_ranges, adjusted_track_ranges, tracks_expected_durations)):
        # adjusted_duration_in_minutes = adjusted_track_range.duration()
        logging.info('track %2d: real start=%.2f s end=%.2f s real duration=%.2f s | adjusted start=%.2f s end=%.2f s adjusted duration=%.2f s (official duration: %.2f s = %s )', track_index + 1, real_track_range.start, real_track_range.end, real_track_range.duration(), adjusted_track_range.start, adjusted_track_range.end, adjusted_track_range.duration().total_seconds(), str(timedelta(seconds=adjusted_track_range.duration())), expected_duration)

    return adjusted_track_ranges


class Author():
    json_dict: dict  # the original json dict from musicbrainz

    def __init__(self, json_dict: dict):
        self.json_dict = json_dict

    @property
    def name(self) -> str:
        return self.json_dict.get('name')

    @property
    def is_composer(self) -> str:
        return self.json_dict.get('disambiguation', '').lower().find('composer') != -1 or self.json_dict.get('disambiguation', '').lower().find('arranger') != -1 or self.json_dict.get('type', '').lower() == 'composer'


class MbzTrack():
    json_dict: dict  # the original json dict from musicbrainz

    def __init__(self, json_dict: dict):
        self.json_dict = json_dict

    @property
    def duration(self) -> float:
        return float(self.json_dict.get('length')) / 1000.0  # in s

    @property
    def title(self) -> str:
        return self.json_dict.get('title')

    @property
    def artists(self) -> List[Author]:
        artists = []
        recording_dict = self.json_dict.get('recording')
        if recording_dict is not None:
            artist_credit_dict = recording_dict.get('artist-credit')
            if artist_credit_dict is not None:
                for artist_credit in artist_credit_dict:
                    artist_dict = artist_credit.get('artist')
                    if artist_dict is not None:
                        artists.append(Author(artist_dict))
        return artists

    @property
    def composer(self) -> Optional[Author]:
        composer = None
        for artist in self.artists:
            if artist.is_composer:
                composer = artist
                break
        return composer

    @property
    def release_date(self) -> Optional[datetime]:
        release_date = None
        recording_dict = self.json_dict.get('recording')
        if recording_dict is not None:
            release_date = datetime(year=int(recording_dict.get('first-release-date')), month=1, day=1)
        return release_date


def sanitize_filename(name: str) -> str:
    return name.replace('/', '_').replace('\\', '_').replace(':', '_').replace('*', '_').replace('?', '_').replace('"', '_').replace('<', '_').replace('>', '_').replace('|', '_')


class IAudioFileNamer(abc.ABC):

    @abc.abstractmethod
    def get_audio_file_name(self, track: MbzTrack, track_index: int, total_tracks: int, collection_name: str) -> str:
        pass


class ByCollectionNamer(IAudioFileNamer):

    def get_audio_file_name(self, track: MbzTrack, track_index: int, total_tracks: int, collection_name: str) -> str:
        track_title = sanitize_filename(track.title)
        return f'{collection_name}/{track_index + 1:02d} - {track_title}'


class ByPerformerNamer(IAudioFileNamer):

    def get_audio_file_name(self, track: MbzTrack, track_index: int, total_tracks: int, collection_name: str) -> str:
        track_title = sanitize_filename(track.title)
        main_performer_name = track.artists[0].name if len(track.artists) > 0 else 'Unknown Artist'
        return f'{main_performer_name}/{track_title}'


def split_audio_file(audio_file_path: Path, output_dir: Path, min_silence_duration: float):
    assert audio_file_path.exists()
    output_dir.mkdir(parents=True, exist_ok=True)
    # raise NotImplementedError()

    track_ranges = get_track_ranges(audio_file_path, min_silence_duration)

    input_file_extension = audio_file_path.suffix.lstrip(".").lower()
    output_file_extension = input_file_extension
    if input_file_extension in ['m4a']:
        logging.warning('forcing the output file type to be "mp4" instead of "%s" as a workaround for https://www.reddit.com/r/ffmpeg/comments/86xy0r/comment/dwa968f/', output_file_extension)
        output_file_extension = 'mp4'

    output_audio_tracks_paths = []
    for track_index, track_range in enumerate(track_ranges):
        output_file_path = output_dir / f'track-{track_index + 1:02d}.{output_file_extension}'
        output_file_path.parent.mkdir(parents=True, exist_ok=True)
        output_audio_tracks_paths.append(output_file_path)
        # extract the track using ffmpeg
        track_exporter_cmd = ['ffmpeg']
        track_exporter_cmd += ['-i', str(audio_file_path)]
        track_exporter_cmd += ['-ss', str(track_range.start), '-to', str(track_range.end)]
        track_exporter_cmd += ['-reset_timestamps', '1']
        if input_file_extension in ['m4a']:
            logging.info('adding -strict -2 ffmpeg option as a workaround for https://www.reddit.com/r/ffmpeg/comments/86xy0r/comment/dwa968f/')
            track_exporter_cmd += ['-strict', '-2']
        track_exporter_cmd += ['-c', 'copy', str(output_file_path)]  # https://stackoverflow.com/questions/62939463/splitting-m4a-into-multiple-files-with-ffmpeg
        if output_file_path.exists():
            logging.info('%s already exists, overwriting it', output_file_path)
            output_file_path.unlink()
        logging.info('track %2d: length=%.2f start=%.2f end=%.2f output="%s"', track_index + 1, track_range.duration(), track_range.start, track_range.end, output_file_path.name)
        completed_process = subprocess.run(track_exporter_cmd, capture_output=True, check=False)
        if completed_process.returncode != 0:
            logging.error('ffmpeg command %s failed : %s', ' '.join(track_exporter_cmd), completed_process.stderr)
            raise RuntimeError('ffmpeg failed')


def split_and_tag_audio_file(audio_file_path: Path, mbz_file_path: Path, output_dir: Path, min_silence_duration: float):
    assert audio_file_path.exists()
    assert mbz_file_path.exists()
    output_dir.mkdir(parents=True, exist_ok=True)
    # raise NotImplementedError()

    # load musicbrainz json file
    with mbz_file_path.open('r') as f:
        mbz = json.load(f)
    # print(mbz)  # DEBUG print

    # audio_file_namer = ByCollectionNamer()
    audio_file_namer = ByPerformerNamer()

    # extract track list
    track_dicts = mbz['media'][0]['tracks']
    tracks = [MbzTrack(track_dict) for track_dict in track_dicts]
    album_title = mbz.get('title')
    logging.info('number of tracks: %d', len(tracks))
    track_lengths = [track.duration for track in tracks]  # in s
    track_ranges = get_adjusted_track_ranges(audio_file_path, track_lengths, min_silence_duration)

    output_audio_tracks_paths = []
    for track_index, (track, track_range) in enumerate(zip(tracks, track_ranges)):
        track_title = track.title
        output_file_path = audio_file_namer.get_audio_file_name(track, track_index, len(tracks), album_title if album_title is not None else 'Unknown Album')
        output_file_path = output_dir / f'{output_file_path}.mp3'
        output_file_path.parent.mkdir(parents=True, exist_ok=True)
        output_audio_tracks_paths.append(output_file_path)
        composer = track.composer
        track_exporter_cmd = ['ffmpeg']
        track_exporter_cmd += ['-i', str(audio_file_path)]
        track_exporter_cmd += ['-ss', str(track_range.start), '-to', str(track_range.end)]
        # add metadata tags (https://jmesb.com/how_to/create_id3_tags_using_ffmpeg)
        track_exporter_cmd += ['-metadata', f'title={track_title}']
        if composer is not None:
            track_exporter_cmd += ['-metadata', f'composer={composer.name}']
        for artist in track.artists:
            track_exporter_cmd += ['-metadata', f'artist={artist.name}']
        release_date = track.release_date
        if release_date is not None:
            track_exporter_cmd += ['-metadata', f'date={release_date.year}']
        if album_title is not None:
            track_exporter_cmd += ['-metadata', f'album={album_title}']
        track_exporter_cmd += ['-c', 'copy', str(output_file_path)]

        # extract the track using ffmpeg
        if output_file_path.exists():
            logging.info('%s already exists, overwriting it', output_file_path)
            output_file_path.unlink()
        logging.info('track %2d: title="%s" length=%.2f start=%.2f end=%.2f output="%s"', track_index + 1, track_title, track_range.duration(), track_range.start, track_range.end, output_file_path.name)
        subprocess.run(track_exporter_cmd, check=True, capture_output=True)

    playlist_path = output_dir / f'{album_title}.m3u'
    with playlist_path.open('wt', encoding='utf8') as f:
        f.write('#EXTM3U\n')
        f.write(f'#PLAYLIST:{album_title if album_title is not None else "Unknown"}\n')
        f.write(f'#EXTNAME:{album_title if album_title is not None else "Unknown"}\n')
        f.write(f'#EXTALB:{album_title if album_title is not None else "Unknown"}\n')
        for track_index, (track, output_audio_track_path) in enumerate(zip(tracks, output_audio_tracks_paths)):
            f.write(f'#EXTINF:{int(track.duration)},{track.title}\n')
            # f.write(f'#EXTART:{track.composer.name if track.composer is not None else "Unknown"}\n')
            # if track.release_date is not None:
            #     f.write(f'#EXTART:{track.release_date.year}\n')
            # f.write(f'#EXTGENRE:Unknown\n')
            # f.write(f'#EXTURL:Unknown\n')
            # f.write(f'#EXTCOMMENT:Split using auditag\n')
            # f.write(f'#EXTCODEC:mp3\n')
            # f.write(f'#EXTBITRATE:Unknown\n')
            # f.write(f'#EXTSAMPLERATE:Unknown\n')
            # f.write(f'#EXTCHANNELS:Unknown\n')
            # f.write(f'#EXTENCODER:Unknown\n')
            # f.write(f'#EXTDATE:{datetime.now().strftime('%Y-%m-%d')}\n')
            # f.write(f'#EXTVERSION:1\n')
            # f.write(f'#EXTPLAYLIST:1\n')
            # f.write(f'#EXTALBUMART:Unknown\n')
            # f.write(f'#EXTCOVER:Unknown\n')
            # f.write(f'#EXTLYRICS:Unknown\n')
            # f.write(f'#EXTRATING:Unknown\n')
            # f.write(f'#EXTREPLAYGAIN_TRACK_GAIN:Unknown\n')
            # f.write(f'#EXTREPLAYGAIN_ALBUM_GAIN:Unknown\n')
            # f.write(f'#EXTREPLAYGAIN_TRACK_PEAK:Unknown\n')
            # f.write(f'#EXTREPLAYGAIN_ALBUM_PEAK:Unknown\n')
            # f.write(f'#EXTMCDI:Unknown\n')
            # f.write(f'#EXTPUBLISHER:Unknown\n')
            # f.write(f'#EXTISRC:Unknown\n')
            # f.write(f'#EXTCATALOG:Unknown\n')
            # f.write(f'#EXTLABEL:Unknown\n')
            # f.write(f'#EXTORIGINALYEAR:Unknown\n')
            # f.write(f'#EXTORIGINALARTIST:Unknown\n')
            # f.write(f'#EXTMIXARTIST:Unknown\n')
            # f.write(f'#EXTMIXTITLE:Unknown\n')
            # f.write(f'#EXTMIXALBUM:Unknown\n')
            # f.write(f'#EXTMIXGENRE:Unknown\n')
            # f.write(f'#EXTMIXCOMMENT:Unknown\n')
            # f.write(f'#EXTMIXCOVER:Unknown\n')
            # f.write(f'#EXTMIXLYRICS:Unknown\n')
            # f.write(f'#EXTMIXRATING:Unknown\n')
            # f.write(f'#EXTMIXREPLAYGAIN_TRACK_GAIN:Unknown\n')
            # f.write(f'#EXTMIXREPLAYGAIN_ALBUM_GAIN:Unknown\n')
            # f.write(f'#EXTMIXREPLAYGAIN_TRACK_PEAK:Unknown\n')
            # f.write(f'#EXTMIXREPLAYGAIN_ALBUM_PEAK:Unknown\n')
            # f.write(f'#EXTMIXMCDI:Unknown\n')
            # f.write(f'#EXTMIXPUBLISHER:Unknown\n')
            # f.write(f'#EXTMIXISRC:Unknown\n')
            # f.write(f'#EXTMIXCATALOG:Unknown\n')
            # f.write(f'#EXTMIXLABEL:Unknown\n')
            # f.write(f'#EXTMIXORIGINALYEAR:Unknown\n')
            # f.write(f'#EXTMIXORIGINALARTIST:Unknown\n')
            # f.write(f'#EXTMIXDISCNUMBER:1\n')
            # f.write(f'#EXTMIXTRACKNUMBER:{track_index + 1}\n')
            # f.write(f'#EXTMIXTOTALTRACKS:{len(tracks)}\n')
            # f.write(f'#EXTMIXDISCCOUNT:1\n')
            # f.write(f'#EXTMIXTOTALDISCS:1\n')
            # f.write(f'#EXTMIXTOTALTRACKS:{len(tracks)}\n')
            # f.write(f'#EXTMIXTOTALTIME:{int(track.duration)}\n')
            # f.write(f'#EXTMIXBITRATE:Unknown\n')
            # f.write(f'#EXTMIXSAMPLERATE:Unknown\n')
            # f.write(f'#EXTMIXCHANNELS:Unknown\n')
            # f.write(f'#EXTMIXENCODER:Unknown\n')
            # f.write(f'#EXTMIXDATE:{datetime.now().strftime('%Y-%m-%d')}\n')
            # f.write(f'#EXTMIXVERSION:1\n')
            # f.write(f'#EXTMIXPLAYLIST:1\n')
            # f.write(f'#EXTMIXALBUMART:Unknown\n')
            # f.write(f'#EXTMIXCOVER:Unknown\n')
            # f.write(f'#EXTMIXLYRICS:Unknown\n')
            # f.write(f'#EXTMIXRATING:Unknown\n')
            # f.write(f'#EXTMIXREPLAYGAIN_TRACK_GAIN:Unknown\n')
            # f.write(f'#EXTMIXREPLAYGAIN_ALBUM_GAIN:Unknown\n')
            # f.write(f'#EXTMIXREPLAYGAIN_TRACK_PEAK:Unknown\n')
            # f.write(f'#EXTMIXREPLAYGAIN_ALBUM_PEAK:Unknown\n')
            # f.write(f'#EXTMIXMCDI:Unknown\n')
            # f.write(f'#EXTMIXPUBLISHER:Unknown\n')
            # f.write(f'#EXTMIXISRC:Unknown\n')
            # f.write(f'#EXTMIXCATALOG:Unknown\n')
            # f.write(f'#EXTMIXLABEL:Unknown\n')
            # f.write(f'#EXTMIXORIGINALYEAR:Unknown\n')
            # f.write(f'#EXTMIXORIGINALARTIST:Unknown\n')
            # f.write(f'{output_audio_track_path.name}\n')
            f.write(f'{output_audio_track_path.relative_to(output_dir)}\n')
    logging.info('playlist file written to %s', f)
