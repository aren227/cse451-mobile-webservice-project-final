#!/usr/bin/env bash
# 데이터셋 mp4 → MediaMTX(Docker) RTSP 반복 재생.
#
#   tools/stream_feeds.sh start dataset/S1      # 또는: tools/stream_feeds.sh S1 / tools/stream_feeds.sh dataset/S1
#   tools/stream_feeds.sh start dataset/S1 --cams cam01,cam03   # 일부 카메라만 (최대 피드 수 측정용)
#   tools/stream_feeds.sh check                 # ffprobe로 각 RTSP URL 확인
#   tools/stream_feeds.sh status
#   tools/stream_feeds.sh stop                  # ffmpeg 전부 종료 + 컨테이너 정지
#
# 환경변수: RTSP_PORT(8554) MEDIAMTX_IMAGE(bluenviron/mediamtx:latest)
#          STREAM_STATE_DIR(${TMPDIR}/cse451-stream-feeds) FFMPEG FFPROBE
set -euo pipefail

RTSP_PORT="${RTSP_PORT:-8554}"
IMAGE="${MEDIAMTX_IMAGE:-bluenviron/mediamtx:latest}"
CONTAINER="${MEDIAMTX_CONTAINER:-cse451-mediamtx}"
STATE_DIR="${STREAM_STATE_DIR:-${TMPDIR:-/tmp}/cse451-stream-feeds}"
STATE_DIR="${STATE_DIR%/}"
FFMPEG="${FFMPEG:-$(command -v ffmpeg || echo /opt/homebrew/bin/ffmpeg)}"
FFPROBE="${FFPROBE:-$(command -v ffprobe || echo /opt/homebrew/bin/ffprobe)}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"

die() { echo "error: $*" >&2; exit 1; }

resolve_dataset() {
  local d="$1"
  if [[ -f "$d/manifest.json" ]]; then echo "$(cd "$d" && pwd)"; return; fi
  if [[ -f "$REPO/dataset/$d/manifest.json" ]]; then echo "$REPO/dataset/$d"; return; fi
  die "manifest.json not found for '$d'"
}

# manifest → "camera_id<TAB>video_path" 줄
list_cameras() {
  python3 - "$1" "${2:-}" <<'PY'
import json, sys, os
ds, only = sys.argv[1], sys.argv[2]
m = json.load(open(os.path.join(ds, "manifest.json"), encoding="utf-8"))
keep = set(only.split(",")) if only else None
for c in m["cameras"]:
    if keep is None or c["id"] in keep:
        print(f"{c['id']}\t{os.path.join(ds, c.get('video', c['id'] + '.mp4'))}")
PY
}

wait_port() {
  for _ in $(seq 1 50); do
    if nc -z 127.0.0.1 "$RTSP_PORT" 2>/dev/null; then return 0; fi
    sleep 0.2
  done
  return 1
}

cmd_start() {
  [[ $# -ge 1 ]] || die "usage: $0 start <dataset> [--cams cam01,cam02]"
  local ds; ds="$(resolve_dataset "$1")"; shift
  local cams=""
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --cams) cams="$2"; shift 2 ;;
      *) die "unknown option $1" ;;
    esac
  done
  if [[ -f "$STATE_DIR/pids" ]] && [[ -s "$STATE_DIR/pids" ]]; then
    die "already running (state: $STATE_DIR). run '$0 stop' first"
  fi
  mkdir -p "$STATE_DIR"
  : > "$STATE_DIR/pids"
  : > "$STATE_DIR/urls"
  echo "$ds" > "$STATE_DIR/dataset"

  docker info >/dev/null 2>&1 || die "docker daemon not running"
  if docker ps -a --format '{{.Names}}' | grep -qx "$CONTAINER"; then
    docker rm -f "$CONTAINER" >/dev/null
  fi
  echo "[mediamtx] starting $IMAGE on :$RTSP_PORT"
  docker run -d --rm --name "$CONTAINER" -p "$RTSP_PORT:8554" "$IMAGE" >/dev/null
  wait_port || { docker logs "$CONTAINER" >&2 || true; die "mediamtx did not open port $RTSP_PORT"; }
  sleep 0.5

  local n=0
  while IFS=$'\t' read -r cid video; do
    [[ -f "$video" ]] || die "video missing: $video"
    local url="rtsp://localhost:$RTSP_PORT/$cid"
    nohup "$FFMPEG" -hide_banner -loglevel warning -re -stream_loop -1 -i "$video" \
      -c copy -f rtsp -rtsp_transport tcp "$url" > "$STATE_DIR/$cid.log" 2>&1 &
    echo "$! $cid" >> "$STATE_DIR/pids"
    echo "$url" >> "$STATE_DIR/urls"
    n=$((n + 1))
  done < <(list_cameras "$ds" "$cams")
  [[ $n -gt 0 ]] || die "no cameras selected"

  sleep 1.5
  local dead=0
  while read -r pid cid; do
    if ! kill -0 "$pid" 2>/dev/null; then
      echo "[ffmpeg] $cid died, log:" >&2; tail -5 "$STATE_DIR/$cid.log" >&2; dead=1
    fi
  done < "$STATE_DIR/pids"
  [[ $dead -eq 0 ]] || { cmd_stop; die "some feeds failed"; }

  echo "[feeds] $n camera(s) from $ds  (logs: $STATE_DIR)"
  cat "$STATE_DIR/urls"
}

cmd_check() {
  [[ -f "$STATE_DIR/urls" ]] || die "not running"
  local fail=0
  local err="$STATE_DIR/check.err"
  while read -r url; do
    local out dec
    # 스트림 정보 + 실제로 15프레임 디코딩되는지
    out="$("$FFPROBE" -v error -rtsp_transport tcp -timeout 5000000 -select_streams v:0 \
        -show_entries stream=codec_name,width,height,r_frame_rate -of csv=p=0 "$url" 2>"$err" || true)"
    if [[ -n "$out" ]] && "$FFMPEG" -v error -rtsp_transport tcp -timeout 5000000 -i "$url" \
        -frames:v 15 -f null - 2>>"$err" </dev/null; then
      echo "OK   $url  $out (15 frames decoded)"
    else
      echo "FAIL $url  $out $(tail -2 "$err" | tr '\n' ' ')"; fail=1
    fi
  done < "$STATE_DIR/urls"
  return $fail
}

cmd_status() {
  if docker ps --format '{{.Names}}' | grep -qx "$CONTAINER"; then
    echo "[mediamtx] running ($CONTAINER)"
  else
    echo "[mediamtx] not running"
  fi
  if [[ -f "$STATE_DIR/pids" ]]; then
    while read -r pid cid; do
      if kill -0 "$pid" 2>/dev/null; then echo "[ffmpeg] $cid pid=$pid running"; else echo "[ffmpeg] $cid pid=$pid dead"; fi
    done < "$STATE_DIR/pids"
  fi
}

cmd_stop() {
  if [[ -f "$STATE_DIR/pids" ]]; then
    while read -r pid cid; do
      kill "$pid" 2>/dev/null && echo "[ffmpeg] stopped $cid (pid $pid)" || true
    done < "$STATE_DIR/pids"
    sleep 0.5
    while read -r pid cid; do
      kill -9 "$pid" 2>/dev/null || true
    done < "$STATE_DIR/pids"
    rm -f "$STATE_DIR/pids" "$STATE_DIR/urls"
  fi
  if docker ps -a --format '{{.Names}}' | grep -qx "$CONTAINER"; then
    docker stop "$CONTAINER" >/dev/null 2>&1 || docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
    echo "[mediamtx] stopped"
  fi
}

case "${1:-}" in
  start) shift; cmd_start "$@" ;;
  stop) cmd_stop ;;
  status) cmd_status ;;
  check) cmd_check ;;
  ""|-h|--help) sed -n '2,12p' "$0" ;;
  *) cmd_start "$@" ;;   # 하위 호환: tools/stream_feeds.sh S1
esac
