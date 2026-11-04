#!/usr/bin/env bash
# Upload the files that are not in git from your computer to the server:
#   public/audio/*.flac, *.wav     -> <web folder>/audio/
#   public/audio/headphone/*.wav   -> <web folder>/audio/headphone/
#   private/headphone_manifest.csv -> <clone>/private/
#
#     bash scripts/upload_server_files.sh SSH_LOGIN [WEB_FOLDER] [CLONE_FOLDER]
#
# SSH_LOGIN is what you use with ssh, e.g. hosting123456@hosting123456.example.netcup.net
# Defaults: WEB_FOLDER=/marcellolussana.net/httpdocs/paq  CLONE_FOLDER=/PAQ
# (paths as seen when logged in via SSH on netcup, where the webspace is "/").
set -euo pipefail
LOGIN="${1:?usage: bash scripts/upload_server_files.sh SSH_LOGIN [WEB_FOLDER] [CLONE_FOLDER]}"
WEB="${2:-/marcellolussana.net/httpdocs/paq}"
CLONE="${3:-/PAQ}"
cd "$(dirname "$0")/.."

N="$(find public/audio -maxdepth 1 -type f \( -name '*.flac' -o -name '*.wav' \) | wc -l)"
[ "$N" -gt 0 ] || { echo "no clips in public/audio (see public/audio/README.md)"; exit 1; }
# Some file transfer and sync tools put a tag (ID3) in front of the FLAC data. Firefox then
# refuses to play the file. Remove anything before the "fLaC" marker.
python3 - <<'PY'
import glob
for f in glob.glob("public/audio/*.flac"):
    d = open(f, "rb").read()
    i = d.find(b"fLaC")
    if i > 0:
        open(f, "wb").write(d[i:])
        print(f"removed a {i}-byte tag in front of the FLAC data: {f}")
PY
ssh "$LOGIN" "mkdir -p '$WEB/audio/headphone'"
for f in public/audio/*.flac public/audio/*.wav; do
    if [ -f "$f" ]; then scp "$f" "$LOGIN:$WEB/audio/"; fi
done
if [ -f private/headphone_manifest.csv ]; then
    scp public/audio/headphone/*.wav "$LOGIN:$WEB/audio/headphone/"
    scp private/headphone_manifest.csv "$LOGIN:$CLONE/private/"
else
    echo "note: private/headphone_manifest.csv missing; run scripts/make_headphone_stimuli.py first"
fi
# the web server must be able to read the files (scp keeps the local permissions, often rw-------)
ssh "$LOGIN" "chmod 755 '$WEB/audio' '$WEB/audio/headphone'; chmod 644 '$WEB'/audio/*.flac '$WEB'/audio/*.wav 2>/dev/null; chmod 644 '$WEB'/audio/headphone/*.wav 2>/dev/null; true"
echo "uploaded. Check on the server: php $CLONE/private/setup.php --public-dir $WEB"
