#!/bin/bash
# Run as root to install the Apache virtual host. Rolls back if Apache rejects it.
set -eu
src=$(dirname "$(readlink -f "$0")")/summer.conf
dst=/etc/apache2/sites-available/summer.conf
apache2ctl configtest
[ ! -e "$dst" ] || cp -p "$dst" "$dst.previous"
install -o root -g root -m 644 "$src" "$dst"
a2enmod -q proxy proxy_http
a2ensite -q summer
if ! apache2ctl configtest; then
  a2dissite -q summer
  echo 'Configuration rejected; site disabled, Apache not reloaded' >&2
  exit 1
fi
systemctl reload apache2
apache2ctl -S
