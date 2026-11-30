#!/usr/bin/env bash
# All DK Podcasts — finder YouTube-udgaven (vodcasten) af nye afsnit (HTPC cron). Se vodcast.py.
# yt-dlp i .venv holdes opdateret af run_drtv.sh (én gang i døgnet).
cd /home/allan/podcast/scraper || exit 1
exec 9>/tmp/vodcast.lock
flock -n 9 || exit 0  # forrige kørsel er ikke færdig
.venv/bin/python vodcast.py
