# Marimba Music Converter

Convert a regular music file (`.wav` or `.mp3`) into a marimba-themed arrangement using pure Python (PyDroid-friendly).

This project analyzes an input track, extracts pitch/rhythm events, and resynthesizes them with a marimba-like timbre plus an original rhythmic counter layer.

## Features

- Audio input from file (`WAV` directly, `MP3` with `ffmpeg`)
- Automatic source pickup from `input/` folder
- Melody event extraction from source audio
- Marimba-style synthesis (decaying harmonics + mallet attack)
- WAV output ready to play/share
- No third-party Python libraries required

## Project Structure

```text
Music_app2/
├── marimba_app.py      # Main converter script
├── input/              # Put source audio here
└── README.md
```

## Requirements

- Python 3
- For MP3 input: `ffmpeg` available in your environment
  - If `ffmpeg` is not installed, use `.wav` input

## Quick Start

1. Place your source audio file in the `input/` folder:
   - Example: `input/song.wav` or `input/song.mp3`
2. Run:

```bash
python marimba_app.py
```

The script automatically picks the first supported file in `input/`.

## Usage

Convert from a specific file:

```bash
python marimba_app.py --source input/my_song.wav
```

Set output path:

```bash
python marimba_app.py --source input/my_song.wav --output output/my_song_marimba.wav
```

Use a fixed random seed (for repeatable results):

```bash
python marimba_app.py --source input/my_song.wav --seed 42
```

## Output Location

Default output behavior:

- On Android/PyDroid (if folder exists): `/storage/emulated/0/Music/marimba_output.wav`
- Otherwise: `./marimba_output.wav`

## How It Works

1. Decodes source audio to mono PCM
2. Resamples to `44.1kHz`
3. Detects note-like pitch events using energy + autocorrelation
4. Maps detected pitches into marimba range
5. Synthesizes marimba tones and mixes an original counter voice
6. Normalizes and writes a WAV file

## Notes and Limitations

- Best results come from tracks with clear melody and moderate polyphony.
- Very dense/full-mix songs may produce more abstract marimba output.
- MP3 conversion depends on `ffmpeg`.
- This tool creates an original marimba-themed transformation, not a direct instrument-isolation or stem extraction model.

## Example

```bash
python marimba_app.py --source input/source.wav --output marimba_from_audio.wav
```

## License

Add your preferred license here (MIT is a common choice).
