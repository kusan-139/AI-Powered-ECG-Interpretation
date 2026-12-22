"""Convert the Linux pip resolver report into the exact CPU wheel manifest."""
import json
from pathlib import Path
from urllib.parse import urlsplit

root=Path(__file__).resolve().parents[1]
report=json.loads((root/".runtime/docker/reports/resolved.json").read_bytes())
if report["environment"]["platform_system"] != "Linux" or report["environment"]["python_version"]!="3.13":
    raise ValueError("Run the resolver inside the Python 3.13 Linux base image")
lines=[]
for item in report["install"]:
    info,meta=item["download_info"],item["metadata"]
    url=urlsplit(info["url"])
    if url.scheme!="https" or url.hostname not in ("files.pythonhosted.org","download-r2.pytorch.org") or not url.path.endswith(".whl"):
        raise ValueError("Unexpected package origin")
    spec=meta["name"]+"=="+meta["version"]
    if meta["name"].lower()=="torch":
        spec="torch @ "+info["url"].split("#")[0]
    lines.append(spec+" --hash=sha256:"+info["archive_info"]["hashes"]["sha256"])
(root/"docker/requirements.lock").write_text("\n".join(sorted(lines,key=str.lower))+"\n",encoding="ascii",newline="\n")
print("Pinned",len(lines),"wheels")
