#!/usr/bin/env bash
# Pre-download source files into cache/ so `fiboa convert` finds them.
#
# vecorel-cli's downloader gives up after ~300 s, which multi-GB sources and
# slow servers exceed, and it keeps the truncated file. This fetches each
# file resumably with stall detection and retries, writing to <name>.part
# and moving it into place only when complete.
#
#   tools/prefetch.sh staging/logs/prefetch.tsv     # lines: <cache name>\t<url>
#
# Cache names are what vecorel-cli derives: the URL's basename, or the name a
# converter gives in its sources/variants dict (tools/converter_meta.py shows
# the URLs; the name rule is vecorel_cli.vecorel.util.name_from_uri).
#
# Needs fiboa-cli 0.31.0 or later (vecorel-cli 0.4.5), which reads a file from
# cache/<folder>/<name>, the folder being folder_hash_from_uri of the URL.
# A file left in cache/<name> by an older version is not found and not moved:
# its name does not say which URL it came from.
set -u
cd "$(dirname "$0")/.."
mkdir -p cache
[ -f "${1:-}" ] || { echo "FAILED: input list ${1:-<missing>} does not exist"; exit 1; }

sha256() { if command -v sha256sum >/dev/null; then sha256sum; else shasum -a 256; fi; }

# vecorel_cli.vecorel.util.folder_hash_from_uri: the URL without its query,
# fragment and file name, as the first 16 hex characters of its SHA-256
folder_of() {
  local source="${1%%[?#]*}"
  printf %s "${source%/*}" | sha256 | cut -c1-16
}

while IFS=$'\t' read -r name url; do
  [ -z "${name:-}" ] && continue
  case "$name" in \#*) continue;; esac
  folder="cache/$(folder_of "$url")"
  file="$folder/$name"
  mkdir -p "$folder"
  if [ -s "$file" ] && [ ! -f "$file.part" ]; then echo "have    $file"; continue; fi
  echo "$(date +%T) fetch   $name"
  ok=0
  for attempt in $(seq 1 40); do
    if curl -fsS -L -C - --http1.1 --speed-limit 10000 --speed-time 120 --connect-timeout 30 \
         -o "$file.part" "$url"; then ok=1; break; fi
    rc=$?
    if [ "$rc" = 33 ]; then  # server does not support byte ranges: start over
      echo "$(date +%T) restart $name (no range support)"; rm -f "$file.part"
    fi
    echo "$(date +%T) retry   $name (attempt $attempt, rc $rc, $(wc -c < "$file.part" 2>/dev/null || echo 0) bytes)"
    sleep 15
  done
  if [ "$ok" = 1 ]; then mv -f "$file.part" "$file"; echo "$(date +%T) done    $file $(wc -c < "$file") bytes"
  else echo "$(date +%T) FAILED  $name"; fi
done < "${1:?usage: prefetch.sh <tsv>}"
echo PREFETCH_DONE
