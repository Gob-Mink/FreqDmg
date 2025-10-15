import os
import numpy as np
import re
# from scipy.io import wavfile
import soundfile as sf
import numpy as np
import scipy.io.wavfile as wavfile
from pydub import AudioSegment
# from pydub.silence import detect_silence

import argparse
import warnings

# Suppress WavFileWarnings about unrecognized chunks in WAV files
warnings.filterwarnings('ignore', category=UserWarning, module='scipy.io.wavfile')


def is_wav_file(file_path):
    """Check if the file is a WAV file."""
    return file_path.lower().endswith('.wav')

def check_wav_format(wav_file):
    """Check if the WAV file format is valid (24-bit, 48 kHz, mono or stereo)."""
    
    if not is_wav_file(wav_file):
        return False, f"{wav_file} is not a valid WAV file!"

    try:
        # Read the file using soundfile
        wav_data, sample_rate = sf.read(wav_file, dtype='int32')
    except Exception as e:
        return False, f"Error reading {wav_file}: {str(e)}"

    # Validate sample rate
    if sample_rate != 48000:
        return False, f"{wav_file} has an invalid sample rate of {sample_rate} Hz. Only 48 kHz is allowed."

    # Check number of channels
    num_channels = 1 if len(wav_data.shape) == 1 else wav_data.shape[1]

    # Determine bit depth (soundfile loads 24-bit as int32)
    bit_depth = 24 if wav_data.dtype == np.int32 else 16 if wav_data.dtype == np.int16 else None

    if bit_depth is None:
        return False, f"{wav_file} has an unsupported bit depth: {wav_data.dtype}. Only 24-bit is allowed."

    # Ensure it's 24-bit, 48 kHz, mono or stereo
    if bit_depth == 24 and num_channels in [1, 2]:
        return True, None  # Valid format
    elif bit_depth == 16:
        return False, f"{wav_file} must be 24-bit. Found 16-bit."

    return False, f"{wav_file} has an invalid format."

def detect_unwanted_silence(audio_file, silence_threshold=-69, min_silence_len=10, fade_in_duration=60):
    """
    Detect unwanted silence in an audio file, focusing on the beginning of the file.
    Flags silence if the audio starts below the threshold for the specified duration.
    If there's a fade-in at the beginning, it should pass without flagging it as unwanted silence.
    """
    if not is_wav_file(audio_file):
        return False, f"{audio_file} is not a valid WAV file."

    try:
        # Load the audio file
        audio = AudioSegment.from_file(audio_file)
        
        # Extract the first segment of the audio for analysis
        start_segment = audio[:min_silence_len + fade_in_duration]
        
        # Detect silent portions within the start segment
        silent_ranges = detect_silence(start_segment, min_silence_len=min_silence_len, silence_thresh=silence_threshold)

        if silent_ranges:
            # Check if silence exists from the very beginning
            first_silence_start, first_silence_end = silent_ranges[0]
            if first_silence_start == 0:
                return True, None  # Unwanted silence detected

        # Detect fade-in by checking gradual increase in dBFS
        dBFS_values = [start_segment[i:i+10].dBFS for i in range(0, len(start_segment), 10)]
        is_fade_in = all(dBFS_values[i] < dBFS_values[i+1] for i in range(len(dBFS_values) - 1))

        if is_fade_in:
            return False, None  # Valid fade-in detected, no unwanted silence

        return False, None  # No unwanted silence detected

    except Exception as e:
        return False, f"Error detecting silence in {audio_file}: {str(e)}"
    
def test_wav_file_format(wav_file):
    """Tests if the WAV file format is valid."""
    is_valid, error_message = check_wav_format(wav_file)
    if not is_valid:
        return f"FAIL: {error_message}"
    return None

def detect_silence(wav_file):
    """Detects unwanted silence in the audio file."""
    silence_detected, error_message = detect_unwanted_silence(wav_file)
    
    # if error_message:
    #     return f"FAIL: {error_message}"

    if silence_detected:  # If True, indicates silence was detected
        return f"FAIL: {wav_file} has detected silence at the start of the file."
    
    return None

def detect_clipping(wav_file):
    """Detects clipping in a WAV file by checking for continuous samples at digital max/min."""
    try:
        # Ensure file is a WAV file
        if not wav_file.lower().endswith(".wav"):
            return f"FAIL: {wav_file} is not a WAV file, skipping."

        # Read WAV file using soundfile (fixes 24-bit issue)
        audio_data, sample_rate = sf.read(wav_file, dtype='int32')

        # Ensure data is in the correct format
        audio_data = np.asarray(audio_data)

        # Detect number of channels
        num_channels = 1 if audio_data.ndim == 1 else audio_data.shape[1]

        # Check for clipping
        if num_channels == 1:  # Mono
            if check_clipping(audio_data):
                return f"FAIL: {wav_file} has clipping detected."
        else:  # Stereo
            for ch in range(num_channels):
                if check_clipping(audio_data[:, ch]):
                    # return f"FAIL: {wav_file} has clipping detected in channel {ch + 1}."
                    return f"FAIL: {wav_file} has clipping detected."

        return None  # No clipping detected

    except ValueError as e:
        return f"FAIL: Error processing {wav_file} for clipping: {str(e)}"
    except Exception as e:
        return f"FAIL: Unexpected error processing {wav_file}: {str(e)}"

def check_clipping(audio_channel, threshold_db=0.1):
    """Check if a single audio channel has clipping by detecting samples exceeding 0 dBFS."""
    
    # If integer format, normalize to floating-point (-1.0 to 1.0 range)
    if np.issubdtype(audio_channel.dtype, np.integer):
        max_amplitude = np.iinfo(audio_channel.dtype).max
        audio_channel = audio_channel.astype(np.float32) / max_amplitude  # Normalize to -1.0 to 1.0
    
    # Convert dB threshold to linear scale
    threshold_linear = 10 ** (threshold_db / 20.0)  # dB to linear scale

    # Check if any sample exceeds the threshold
    return np.any(np.abs(audio_channel) > threshold_linear)

def detect_clicks(wav_file, threshold=300000, window_size=20):
    """Detects clicks in a WAV file by identifying sudden amplitude changes over a small window."""
    try:
        # Ensure file is a WAV file
        if not wav_file.lower().endswith(".wav"):
            return f"FAIL: {wav_file} is not a WAV file, skipping."

        # Read WAV file using soundfile (fixes 24-bit issue)
        audio_data, sample_rate = sf.read(wav_file, dtype='int32')  # Read as 32-bit int

        # Ensure data is in the correct format
        audio_data = np.asarray(audio_data)

        # Detect number of channels
        num_channels = 1 if audio_data.ndim == 1 else audio_data.shape[1]

        # Check for clicks
        if num_channels == 1:  # Mono
            if check_for_clicks(audio_data, threshold, window_size):
                return f"FAIL: {wav_file} has clicking detected."
        else:  # Stereo
            for ch in range(num_channels):
                if check_for_clicks(audio_data[:, ch], threshold, window_size):
                    # return f"FAIL: {wav_file} has clicking detected in channel {ch + 1}."
                    return f"FAIL: {wav_file} has clicking detected."

        return None  # No clicks detected

    except ValueError as e:
        return f"FAIL: Error processing {wav_file} for clicking: {str(e)}"
    except Exception as e:
        return f"FAIL: Unexpected error processing {wav_file}: {str(e)}"

def check_for_clicks(audio_channel, threshold, window_size):
    """Helper function to check for clicking in a single audio channel by detecting sudden amplitude changes."""
    # Calculate the absolute difference between consecutive samples
    diff = np.abs(np.diff(audio_channel))
    
    # Filter out small differences that may just be noise or background variation
    diff_filtered = diff[diff > threshold]

    # If we find more than a few sudden spikes, we flag it as a click
    if not len(diff_filtered) > 0:
        # We also ensure that the change is quick enough by checking the gap between spikes
        clicks_detected = len(diff_filtered) > window_size
        if clicks_detected:
            return True

    return False

def find_audio_files(directory):
    """Recursively find all WAV audio files in the specified directory, ignoring certain patterns and extensions."""
    
    # Literal extensions to ignore
    ignore_extensions = {'.sfz', '.eldrum', '.elmulti', '.wav.asd', '.tvpst', '.log', '.sst'}
    
    # Regex patterns to ignore
    ignore_patterns = [
        re.compile(r'^OPTIONS-\d+$'),   # OPTIONS-000017 style
        re.compile(r'^MANIFEST-\d+$'),  # MANIFEST-123 style
        re.compile(r'^LOG\.old-\d+$'),  # LOG.old-1 style
        re.compile(r'^LOG'),            # LOG
        re.compile(r'^LOCK$'),          # LOCK
        re.compile(r'^CURRENT$'),       # CURRENT
        re.compile(r'^IDENTITY$'),      # IDENTITY
        re.compile(r'^\.DS_Store$'),    # macOS hidden file
    ]
    
    audio_files = []
    
    for root, _, files in os.walk(directory):
        for file in files:
            full_path = os.path.join(root, file)
            lower_file = file.lower()

            # Skip by literal extension
            if any(lower_file.endswith(ext) for ext in ignore_extensions):
                continue

            # Skip by regex pattern
            if any(pat.match(file) for pat in ignore_patterns):
                continue

            # If it passes all checks, add it
            audio_files.append(full_path)
    
    return audio_files

def main():
    parser = argparse.ArgumentParser(description='Check audio files for format, silence, clipping or clicks.')
    parser.add_argument('directory', help='Directory containing audio files to check')
    parser.add_argument('--marker', choices=['format', 'silence', 'clip', 'click', 'full'], required=True, help='The type of check to perform')
    parser.add_argument('--show-failures', action='store_true', help='Show failures')
    args = parser.parse_args()

    audio_files = find_audio_files(args.directory)

    print(f"Running tests in directory: {args.directory}")

    total_files = 0
    failed_files = 0     
    passed_files = 0

    # Tracking failures by marker
    format_failures = 0
    silence_failures = 0
    clip_failures = 0
    click_failures = 0

    for audio_file in audio_files:
        total_files += 1
        failure_message = None

        if args.marker == 'format':
            failure_message = test_wav_file_format(audio_file)
            if failure_message:
                format_failures += 1
        elif args.marker == 'silence':
            if is_wav_file(audio_file):
                failure_message = detect_silence(audio_file)
            if failure_message:
                silence_failures += 1
        elif args.marker == 'clip':
            failure_message = detect_clipping(audio_file)
            if failure_message:
                clip_failures += 1
        elif args.marker == 'click':
            failure_message = detect_clicks(audio_file)
            if failure_message:
                click_failures += 1
        elif args.marker == 'full':
            # Run all tests and count specific failures
            failure_message_format = test_wav_file_format(audio_file)
            failure_message_silence = detect_silence(audio_file)
            failure_message_clipping = detect_clipping(audio_file)
            failure_message_clicks = detect_clicks(audio_file)

            failure_message = failure_message_format or failure_message_silence or failure_message_clipping or failure_message_clicks

            if failure_message_format:
                format_failures += 1
            if failure_message_silence:
                silence_failures += 1
            if failure_message_clipping:
                clip_failures += 1
            if failure_message_clicks:
                click_failures += 1

        if failure_message and args.show_failures:
            print(failure_message)
            failed_files += 1
        elif not failure_message:
            passed_files += 1  # Increment passed_files only if there are no failures

    # Display summary at the end of the tests
    print(f"\nSummary of tests:")
    print(f"Total files scanned: {total_files}")
    print(f"Files failed: {failed_files}")
    print(f"Files passed: {passed_files}")
    
    # Specific failure summary for each marker when using 'full'
    if args.marker == 'full':
        print("\nDetailed failure summary:")
        print(f"Format failures: {format_failures}")
        print(f"Silence (silence) failures: {silence_failures}")
        print(f"Clip (clip) failures: {clip_failures}")
        print(f"Click (click) failures: {click_failures}")

if __name__ == "__main__":
    main()
