#!/usr/bin/env bash
# Upload the files that are not in git from your computer to the server:
#   public/audio/*.flac            -> <web folder>/audio/
#   public/static/vendor, public/models (repertory grid, if present; python3 scripts/fetch_assets.py)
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

ls public/audio/*.flac >/dev/null || { echo "no clips in public/audio (see public/audio/README.md)"; exit 1; }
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
ssh "$LOGIN" "mkdir -p '$WEB/audio'"
scp public/audio/*.flac "$LOGIN:$WEB/audio/"
# the web server must be able to read the files (scp keeps the local permissions, often rw-------)
ssh "$LOGIN" "chmod 755 '$WEB/audio'; chmod 644 '$WEB'/audio/*.flac '$WEB'/audio/*.wav 2>/dev/null; true"
if [ -d public/static/vendor ] && [ -d public/models ]; then
  ssh "$LOGIN" "mkdir -p '$WEB/static'"
  scp -r public/static/vendor "$LOGIN:$WEB/static/"
  scp -r public/models "$LOGIN:$WEB/"
  ssh "$LOGIN" "chmod -R a+rX '$WEB/static/vendor' '$WEB/models'"
fi
echo "uploaded. Check on the server: php $CLONE/private/setup.php --public-dir $WEB"
