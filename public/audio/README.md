# Audio files

The recordings are not in git. Put the `.flac` or `.wav` files here, directly in this folder. Every file is a study clip.
The volume-setting page plays the first 15 s (`[stimuli] volume_seconds`) of a random one.

1. `python scripts/make_clips_csv.py` writes `private/data/clips.csv` (seed for the database; later manage clips in admin.php).
2. `bash scripts/upload_server_files.sh <ssh-login>` uploads the audio.

For local tests, `python scripts/make_placeholder_audio.py` creates placeholder clips.
