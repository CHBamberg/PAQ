# Audio files

The recordings are not in git. Put the `.flac` or `.wav` files here (directly in this folder), including the clip for the
volume-setting page. The headphone-check sounds go to `audio/headphone/` (made by `scripts/make_headphone_stimuli.py`).

1. `python scripts/make_clips_csv.py --volume <volume-clip-file>` writes `private/data/clips.csv` and sets `n_clips` and `volume_clip`.
2. `bash scripts/upload_server_files.sh <ssh-login>` uploads the audio and the headphone answer key.

For local tests, `python scripts/make_placeholder_audio.py` creates placeholder clips.
