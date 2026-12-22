"""Scan release source inputs locally. Report filenames and line numbers only."""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = {
    "private-key":r"-----BEGIN (?:OPENSSH |EC |RSA |ENCRYPTED )?PRIVATE KEY-----",
    "key":r"\b(?:AIza[A-Za-z0-9_-]{35}|sb_secret_[a-zA-Z0-9_-]{16,}|gh[pousr]_[a-zA-Z0-9]{30,}|AKIA[A-Z0-9]{16})\b",
    "jwt":r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{20,}",
    "db-login":r"""postgres(?:ql)?://[^/\s:@'"]+:[^\s{}@'"]+@""",
    "configured-secret":r"""(?im)^\s*(?:ECG_(?:RECEIPT_SECRET|GEMINI_KEY|SMTP_PASSWORD|PROXY_SECRET|OWNER_TOTP_SECRET|TRAINING_SECRET|PASSWORD)|SUPABASE_(?:DB_PASSWORD|SERVICE_ROLE_KEY|SECRET_KEY))\s*=\s*['"]?[a-zA-Z0-9+/_=-]{16,}\s*['"]?$""",
}
PATTERNS={k:re.compile(v) for k,v in PATTERNS.items()}


def scan():
    files = [p for p in ROOT.iterdir() if p.suffix.lower() in (".ps1",".txt",".md",".py")]
    files.extend([ROOT/"Dockerfile",ROOT/"compose.yaml",ROOT/".dockerignore"])
    for base in ("api","frontend","src","tests","scripts","docs","docker","supabase/migrations"):
        files.extend(p for p in (ROOT/base).rglob("*") if p.is_file() and "__pycache__" not in p.parts)
    failures=0
    for p in sorted(files):
        path=p.relative_to(ROOT)
        if p.is_symlink() or p.name==".env" or p.suffix in (".key",".dpapi",".pfx",".sqlite3",".pem"):
            print("private file or link",path)
            failures+=1
            continue
        if p.suffix.lower() in (".mp4",".webm",".png",".jpg",".jpeg",".woff2",".ico",".gif",".webp"):
            continue
        for i,line in enumerate(p.read_text(encoding="utf-8-sig",errors="replace").splitlines(),1):
            for name,pattern in PATTERNS.items():
                if pattern.search(line):
                    print(name,path,i)
                    failures+=1
    print(len(files),"source and asset entries checked,",failures,"findings")
    return failures


if __name__=="__main__":
    raise SystemExit(int(scan()>0))
