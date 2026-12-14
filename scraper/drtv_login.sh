#!/bin/bash
# Åbner DR TV i Chrome på HTPC's skærm, så HTPC kan logges ind på DR (over RustDesk).
# Startes af drtv_hent.py, når loginet mangler eller er udløbet, og kan startes i hånden:
#   systemd-run --user --collect --unit=drtv-login ~/podcast/scraper/drtv_login.sh
#   (eller «Log ind på DR TV» under Aktiviteter på HTPC)
# Når loginet er gemt, lukker vinduet, og de manglende afsnit hentes med det samme.
cd "$(dirname "$0")" || exit 1
exec >> drtv_login.log 2>&1
echo "== $(date '+%F %T') drtv_login.sh"
# Skærmen: samme miljø som skrivebordssessionen (cron og ssh har det ikke).
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export $(systemctl --user show-environment \
  | grep -E '^(DISPLAY|WAYLAND_DISPLAY|XAUTHORITY|DBUS_SESSION_BUS_ADDRESS)=' | xargs)
if node drtv_login.mjs; then
  # Samme lås som run_drtv.sh: to, der fornyer DR-loginet samtidig, kan ugyldiggøre det.
  flock -w 60 /tmp/drtv_hent.lock .venv/bin/python drtv_hent.py --tjek-login \
    && ./run_drtv.sh >> drtv.log 2>&1
fi
