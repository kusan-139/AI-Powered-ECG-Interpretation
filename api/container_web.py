"""Private Docker entry point. Accept a mounted secret or one-time stdin delivery to tmpfs."""
import json
import os
from pathlib import Path
import sys
from time import monotonic, sleep

SECRET = Path("/run/secrets/web.json")
VOLATILE = Path("/run/ecg/web.json")
ALLOWED = {"ECG_SUPABASE_DB_URL","ECG_RECEIPT_SECRET","ECG_OWNER_TOTP_SECRET","ECG_DB_SCHEMA",
           "ECG_SMTP_HOST","ECG_SMTP_PORT","ECG_SMTP_USER","ECG_SMTP_PASSWORD","ECG_SMTP_FROM"}


def parse(raw):
    try:
        config = json.loads(raw)
        if (len(raw)>16384 or not isinstance(config,dict) or set(config)-ALLOWED
            or not all(isinstance(v,str) and v and "\x00" not in v for v in config.values())
            or not config["ECG_SUPABASE_DB_URL"].startswith(("postgresql://","postgres://"))
            or len(config["ECG_RECEIPT_SECRET"])<32 or len(config["ECG_OWNER_TOTP_SECRET"])<16
            or config["ECG_DB_SCHEMA"] not in ("ecg_staging","ecg_accounts")):
            raise ValueError()
        return config
    except (ValueError,KeyError,TypeError):
        raise SystemExit("Missing or invalid private web settings.") from None


def main():
    if sys.argv[1:]==["--provision"]:
        raw=sys.stdin.buffer.read(16385)
        parse(raw)
        if SECRET.exists() or VOLATILE.exists() or not os.path.ismount(VOLATILE.parent):
            raise SystemExit("No empty runtime mount available.")
        tmp=VOLATILE.with_suffix(".tmp")
        with tmp.open("xb") as stream:
            os.fchmod(stream.fileno(),0o600)
            stream.write(raw)
        tmp.rename(VOLATILE)
        return
    source=SECRET if SECRET.exists() else VOLATILE
    deadline=monotonic()+90
    while not source.is_file() and monotonic()<deadline:
        sleep(0.25)
    if not source.is_file():
        raise SystemExit("Private settings were not supplied within 90 seconds.")
    os.environ.update(parse(source.read_bytes()))
    if source==VOLATILE:
        source.unlink()
    from api.serve import main as serve
    serve(container=True)


if __name__=="__main__":
    main()
