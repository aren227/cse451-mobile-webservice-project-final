#!/usr/bin/env bash
# RTSP 재생 정지 (= tools/stream_feeds.sh stop)
exec "$(dirname "$0")/stream_feeds.sh" stop
