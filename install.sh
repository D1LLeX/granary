#!/usr/bin/env bash
# Granary installer. Installs Docker if it's missing, then starts Granary.
#   curl -fsSL https://raw.githubusercontent.com/D1LLeX/granary/main/install.sh | sudo bash
# Run it again at any time to update, or use the button in Settings. Your inventory and settings are kept.
# Options, given after "sudo": GRANARY_PORT=8420  GRANARY_PASSWORD=...  GRANARY_BACKUP_DIR=/path
set -euo pipefail

REPO="D1LLeX/granary"
BRANCH="${GRANARY_BRANCH:-main}"
DIR="/opt/granary"
IMAGE="${GRANARY_IMAGE:-ghcr.io/d1llex/granary:latest}"

say()  { printf '\033[1;33m==>\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31mError:\033[0m %s\n' "$*" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }

pkg_install() {
  if have apt-get; then apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq "$@" >/dev/null
  elif have dnf; then dnf install -y -q "$@"
  else return 1; fi
}

check_system() {
  [ "$(id -u)" -eq 0 ] || die "Run this with sudo."
  [ "$(uname -s)" = Linux ] || die "This installer is for Linux."
  case "$(uname -m)" in
    x86_64|aarch64|arm64) ;;
    *) die "Granary needs a 64-bit system. On a Raspberry Pi, use the 64-bit Raspberry Pi OS." ;;
  esac
  have curl || { say "Installing curl"; pkg_install curl ca-certificates || die "Please install curl, then run this again."; }
}

install_docker() {
  if have docker; then
    say "Docker is already installed"
  else
    say "Installing Docker from get.docker.com (this can take a few minutes)"
    local script; script="$(mktemp)"
    curl -fsSL https://get.docker.com -o "$script" || die "Couldn't download the Docker installer."
    sh "$script" || die "Docker didn't install. See https://docs.docker.com/engine/install/"
    rm -f "$script"
  fi
  if ! docker info >/dev/null 2>&1; then
    say "Starting Docker"
    if have systemctl; then systemctl enable --now docker || true; fi
    for _ in $(seq 15); do docker info >/dev/null 2>&1 && break; sleep 1; done
    docker info >/dev/null 2>&1 || die "Docker is installed but isn't running. Try: sudo systemctl status docker"
  fi
  if ! docker compose version >/dev/null 2>&1; then
    say "Installing Docker Compose"
    pkg_install docker-compose-plugin || pkg_install docker-compose-v2 || true
    docker compose version >/dev/null 2>&1 || die "Docker Compose v2 is missing. See https://docs.docker.com/compose/install/linux/"
  fi
}

port_busy() { (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }

# .env is only written once, except for options given on this run.
set_env() {
  local rest; rest="$(grep -v "^$1=" "$DIR/.env" || true)"
  # Single quotes stop Compose from expanding $ in passwords.
  printf '%s\n%s='"'%s'"'\n' "$rest" "$1" "${2//\'/\\\'}" | sed '/^$/d' > "$DIR/.env.new"
  mv "$DIR/.env.new" "$DIR/.env"
}

configure() {
  umask 077
  mkdir -p "$DIR"
  local fresh=; [ -f "$DIR/.env" ] || fresh=1
  touch "$DIR/.env"
  if [ -n "$fresh" ]; then
    local tz; tz="$(timedatectl show -p Timezone --value 2>/dev/null || cat /etc/timezone 2>/dev/null || true)"
    set_env TZ "${tz:-UTC}"
    set_env GRANARY_PORT 8420
  fi
  if [ -n "${GRANARY_PORT:-}" ]; then
    [[ "$GRANARY_PORT" =~ ^[0-9]{1,5}$ ]] || die "GRANARY_PORT must be a number."
    set_env GRANARY_PORT "$GRANARY_PORT"
  fi
  if [ -n "${GRANARY_PASSWORD:-}" ]; then set_env GRANARY_PASSWORD "$GRANARY_PASSWORD"; fi
  if [ -n "${GRANARY_BACKUP_DIR:-}" ]; then
    [[ "$GRANARY_BACKUP_DIR" = /* ]] || die "GRANARY_BACKUP_DIR must be a full path, starting with /."
    set_env GRANARY_BACKUP_DIR "$GRANARY_BACKUP_DIR"
  fi
  set_env GRANARY_IMAGE "$IMAGE"
  BACKUPS="$(sed -n "s/^GRANARY_BACKUP_DIR='\(.*\)'$/\1/p" "$DIR/.env")"
  BACKUPS="${BACKUPS:-$DIR/backups}"
  # 10001 is the unprivileged user Granary runs as. An existing folder's owner is left alone.
  [ -d "$BACKUPS" ] || install -d -o 10001 -g 10001 -m 700 "$BACKUPS"
  # Granary may write to "ask" but not to "state", so it can't trick the root updater into writing elsewhere.
  install -d -m 755 "$DIR/update" "$DIR/update/state"
  install -d -o 10001 -g 10001 -m 700 "$DIR/update/ask"
  PORT="$(sed -n "s/^GRANARY_PORT='\(.*\)'$/\1/p" "$DIR/.env")"
  if [ -z "$(docker ps -q -f name='^granary$')" ] && port_busy "$PORT"; then
    die "Port $PORT is in use by something else. Pick another, for example:
  curl -fsSL https://raw.githubusercontent.com/$REPO/$BRANCH/install.sh | sudo GRANARY_PORT=8421 bash"
  fi
  curl -fsSL "https://raw.githubusercontent.com/$REPO/$BRANCH/compose.yml" -o "$DIR/compose.yml.new" \
    || die "Couldn't download Granary's settings file from GitHub."
  mv "$DIR/compose.yml.new" "$DIR/compose.yml"
}

# Lets the "Update now" button work: a file from Granary starts this same installer.
install_updater() {
  if [ ! -d /run/systemd/system ]; then
    rm -f "$DIR/update/state/status"
    say "No systemd here, so update by running this command again instead of with the button in Settings"
    return
  fi
  # A new file each time, because this may be running from the old one.
  cat > "$DIR/update.sh.new" <<'EOF'
#!/usr/bin/env bash
# Started by granary-update.path when someone presses "Update now". Written by install.sh.
set -uo pipefail
UPDATE=/opt/granary/update
state() { echo "$1" > "$UPDATE/state/status.new" && chmod 644 "$UPDATE/state/status.new" && mv "$UPDATE/state/status.new" "$UPDATE/state/status"; }
main() {
  state running
  rm -rf "$UPDATE/ask/request"
  local script; script="$(mktemp)"
  if curl -fsSL "https://raw.githubusercontent.com/D1LLeX/granary/$GRANARY_BRANCH/install.sh" -o "$script" && bash "$script"; then
    state ok
  else
    state failed
  fi
  rm -f "$script"
}
main; exit
EOF
  mv "$DIR/update.sh.new" "$DIR/update.sh"
  cat > /etc/systemd/system/granary-update.service <<EOF
[Unit]
Description=Update Granary
After=docker.service network-online.target
[Service]
Type=oneshot
Environment=HOME=/root GRANARY_BRANCH=$BRANCH
ExecStart=/usr/bin/env bash $DIR/update.sh
TimeoutStartSec=30min
EOF
  cat > /etc/systemd/system/granary-update.path <<EOF
[Unit]
Description=Watch for update requests from Granary
[Path]
PathExists=$DIR/update/ask/request
[Install]
WantedBy=multi-user.target
EOF
  chmod 644 /etc/systemd/system/granary-update.service /etc/systemd/system/granary-update.path
  systemctl daemon-reload
  systemctl enable -q granary-update.path
  systemctl restart granary-update.path
  if [ "$(cat "$DIR/update/state/status" 2>/dev/null)" != running ]; then
    echo ready > "$DIR/update/state/status"
    chmod 644 "$DIR/update/state/status"
  fi
}

start() {
  say "Downloading Granary"
  if ! docker pull -q "$IMAGE" >/dev/null 2>&1; then
    say "No ready-made image available, so building it here (slower, but works the same)"
    docker build -q -t "$IMAGE" "https://github.com/$REPO.git#$BRANCH" >/dev/null || die "The build failed."
  fi
  say "Starting Granary"
  docker compose --project-directory "$DIR" up -d --wait --wait-timeout 120 \
    || die "Granary didn't start. See: sudo docker logs granary"
  docker exec granary sh -c 'touch /backups/.test && rm /backups/.test' 2>/dev/null \
    || say "Warning: Granary can't write backups to $BACKUPS. Let user ID 10001 write there."
}

main() {
  check_system
  install_docker
  configure
  start
  install_updater
  local ip; ip="$(hostname -I 2>/dev/null | awk '{print $1}')"
  echo
  say "Granary is running. Open one of these in a browser:"
  echo "      http://localhost:$PORT      (on this computer)"
  [ -z "$ip" ] || echo "      http://$ip:$PORT      (on other devices at home)"
}

main "$@"  # last line, so a cut-off download does nothing
