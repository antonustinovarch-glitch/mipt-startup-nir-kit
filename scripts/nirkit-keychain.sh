#!/bin/bash
# Хранение ключей nirkit в связке ключей macOS (Keychain).
# Ключ вводится скрыто: не попадает в историю команд, в .env и в список процессов.
# nirkit сам читает ключи из связки, если переменная не задана в окружении или .env.
#
#   scripts/nirkit-keychain.sh set yandex      # записать YANDEX_API_KEY и YANDEX_FOLDER_ID
#   scripts/nirkit-keychain.sh set gigachat    # записать GIGACHAT_AUTH_KEY
#   scripts/nirkit-keychain.sh set cloudru     # записать CLOUDRU_API_KEY
#   scripts/nirkit-keychain.sh set NAME        # записать одну переменную, например NIRKIT_API_KEY
#   scripts/nirkit-keychain.sh list            # какие переменные записаны (без значений)
#   scripts/nirkit-keychain.sh delete yandex   # удалить
set -euo pipefail

SERVICE="nirkit"
ALL="YANDEX_API_KEY YANDEX_FOLDER_ID GIGACHAT_AUTH_KEY CLOUDRU_API_KEY NIRKIT_API_KEY"

[[ "$(uname)" == "Darwin" ]] || { echo "Только для macOS. На других системах используйте .env" >&2; exit 1; }

names_for() {
  case "$1" in
    yandex)   echo "YANDEX_API_KEY YANDEX_FOLDER_ID" ;;
    gigachat) echo "GIGACHAT_AUTH_KEY" ;;
    cloudru)  echo "CLOUDRU_API_KEY" ;;
    all)      echo "$ALL" ;;
    [A-Z]*)   echo "$1" ;;
    *) echo "Неизвестный провайдер: $1 (yandex, gigachat, cloudru или имя переменной)" >&2; exit 2 ;;
  esac
}

exists() { security find-generic-password -s "$SERVICE" -a "$1" >/dev/null 2>&1; }

cmd_set() {
  for name in $(names_for "${1:?укажите провайдера}"); do
    local value=""
    read -r -s -p "$name: " value; echo
    value="${value//[[:space:]]/}"
    [[ -n "$value" ]] || { echo "  пусто — пропускаю $name"; continue; }
    # Команда передаётся через stdin в интерактивный режим security (-i),
    # поэтому ключ не виден в списке процессов и security не спрашивает пароль повторно.
    security delete-generic-password -s "$SERVICE" -a "$name" >/dev/null 2>&1 || true
    local esc="${value//\\/\\\\}"; esc="${esc//\"/\\\"}"
    printf 'add-generic-password -U -s "%s" -a "%s" -l "nirkit %s" -T /usr/bin/security -w "%s"\n' \
      "$SERVICE" "$name" "$name" "$esc" | security -i >/dev/null 2>&1
    exists "$name" || { echo "  не удалось записать $name" >&2; exit 1; }
    unset esc
    unset value
    echo "  $name записан (длина скрыта)"
  done
}

cmd_list() {
  for name in $ALL; do
    if exists "$name"; then echo "  $name — есть"; else echo "  $name — нет"; fi
  done
}

cmd_delete() {
  for name in $(names_for "${1:?укажите провайдера}"); do
    if security delete-generic-password -s "$SERVICE" -a "$name" >/dev/null 2>&1; then
      echo "  $name удалён"
    else
      echo "  $name не найден"
    fi
  done
}

case "${1:-}" in
  set)    cmd_set "${2:-}" ;;
  list)   cmd_list ;;
  delete) cmd_delete "${2:-}" ;;
  *) sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; exit 2 ;;
esac
