#!/bin/bash
# 코스피 추천 봇 launchd 등록
#   ./install_schedule.sh          등록 (평일 16:10 봇 실행 + 로그인 시 실행, 평일 17:20 대시보드 갱신)
#   ./install_schedule.sh --remove 해제
# 파이썬 경로를 바꾸려면: PYTHON=/path/to/python3 ./install_schedule.sh
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
PY="${PYTHON:-$(command -v python3)}"
LA="$HOME/Library/LaunchAgents"
MAIN="com.user.krstockteam"
DASH="com.user.krstockteam.dashboard"
mkdir -p "$LA" "$DIR/logs"

unload() {
  for L in "$MAIN" "$DASH"; do
    launchctl bootout "gui/$(id -u)/$L" 2>/dev/null || true
    rm -f "$LA/$L.plist"
  done
}

if [[ "${1:-}" == "--remove" ]]; then
  unload; echo "해제했어요."; exit 0
fi

weekdays() {  # $1=hour $2=minute
  for d in 1 2 3 4 5; do
    echo "    <dict><key>Weekday</key><integer>$d</integer><key>Hour</key><integer>$1</integer><key>Minute</key><integer>$2</integer></dict>"
  done
}

write_plist() {  # $1=label $2=args $3=hour $4=minute $5=runatload
  cat > "$LA/$1.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$1</string>
  <key>ProgramArguments</key><array>
    <string>$PY</string><string>$DIR/bot.py</string>$2
  </array>
  <key>WorkingDirectory</key><string>$DIR</string>
  <key>StartCalendarInterval</key><array>
$(weekdays "$3" "$4")
  </array>
  <key>RunAtLoad</key><$5/>
  <key>StandardOutPath</key><string>$DIR/logs/$1.log</string>
  <key>StandardErrorPath</key><string>$DIR/logs/$1.err</string>
  <key>EnvironmentVariables</key><dict><key>PYTHONUNBUFFERED</key><string>1</string><key>TZ</key><string>Asia/Seoul</string></dict>
</dict></plist>
EOF
}

unload
write_plist "$MAIN" "" 16 10 true
write_plist "$DASH" "<string>--dashboard-only</string>" 17 20 false
for L in "$MAIN" "$DASH"; do launchctl bootstrap "gui/$(id -u)" "$LA/$L.plist"; done
echo "등록했어요. 파이썬: $PY"
echo "  - $MAIN : 평일 16:10 + 로그인 시"
echo "  - $DASH : 평일 17:20 (회의록 반영)"
