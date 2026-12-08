#!/bin/bash
# Разовые задачи на сервере (запускаются из update.sh, каждая — один раз; отметка в $PIFAGOR_DATA/oneshot.done).
# Лог: $PIFAGOR_DATA/oneshot.log
DONE="$PIFAGOR_DATA/oneshot.done"; LOG="$PIFAGOR_DATA/oneshot.log"
touch "$DONE"
run_once() {   # run_once <имя> <команда...>
  local name="$1"; shift
  grep -qx "$name" "$DONE" && return 0
  echo "$(date '+%F %T') === $name" >> "$LOG"
  if "$@" >> "$LOG" 2>&1; then echo "$name" >> "$DONE"; echo "$(date '+%F %T') OK $name" >> "$LOG"
  else echo "$(date '+%F %T') FAIL $name (повтор через 3 минуты)" >> "$LOG"; touch "$PIFAGOR_DATA/oneshot.retry"; fi
}
[ -n "$(find "$PIFAGOR_DATA/oneshot.retry" -mmin -3 2>/dev/null)" ] && exit 0

# 1) сайт ҰБТ · Информатика на ubt.infosabaq.kz (код: github.com/nurmash98/ent-informatika)
ubt_setup() {
  if [ ! -d "$HOME/srv/ent-informatika/.git" ]; then
    git clone -q https://github.com/nurmash98/ent-informatika.git "$HOME/srv/ent-informatika" || return 1
  fi
  bash "$HOME/srv/ent-informatika/deploy/macos/setup.sh"
}
run_once ubt-setup-v1 ubt_setup
