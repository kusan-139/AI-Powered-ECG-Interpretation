"""Measure the Windows HTTPS path with an isolated Docker stack and temporary accounts."""
import asyncio
import base64
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import secrets
import statistics
import subprocess
from tempfile import TemporaryDirectory
import time

import requests

from docker.windows_loopback import Loopback
from tests.docker_benchmark import cases
from tests.capacity_report import latency

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / ".runtime/docker/reports"
PORT = 18443
BASE = f"https://localhost:{PORT}"


class Meter(Loopback):
    connections = 0

    async def accept(self, reader, writer):
        self.connections += 1
        await super().accept(reader, writer)


def measure(bridge, password, pin):
    expected = json.loads((ROOT/"runs/ptbxl/workflow-v1/lock-with-optional.json").read_bytes())
    expected["mitbih"] = json.loads((ROOT/"runs/mitbih/benchmark-v1/fitted/lock.json").read_bytes())["artifacts"]["42"]["checkpoint.pth"]
    with ExitStack() as scope:
        users = []
        for index in range(4):
            client = scope.enter_context(requests.Session())
            client.trust_env = False
            client.verify = str(pin)
            client.headers.update({"Host":"localhost:8443", "Origin":"https://localhost:8443"})
            assert client.get(BASE+"/signin",timeout=10,allow_redirects=False).status_code == 200
            response = client.post(BASE+"/signin",timeout=12,allow_redirects=False,
                                   data=dict(username=f"timing-{index}",password=password,
                                             csrf=client.cookies["ecg_form_token"]))
            assert response.status_code == 303, response.status_code
            client.headers["X-CSRF-Token"] = client.cookies["ecg_form_token"]
            users.append(client)
        inputs = cases(users[0],BASE,windows_root=ROOT)
        assert {k:v[3] for k,v in inputs.items()} == expected and len(inputs) == 8
        results = {}
        for i,(name,(path,files,form,digest)) in enumerate(inputs.items()):
            client = users[i%4]
            rows = dict(first=[], fresh=[], reused=[])
            for mode in ["first"] + ["fresh","reused"]*4:
                time.sleep(.16)
                if mode != "reused":
                    client.close()  # empty connection pools, keep the signed session cookie
                previous = bridge.connections
                start = time.perf_counter()
                reply = client.post(BASE+path,files=files,data=form,timeout=35,allow_redirects=False)
                duration = round((time.perf_counter()-start)*1000,2)
                assert bridge.connections-previous == int(mode != "reused"), "Unexpected connection reuse or IPv4 fallback"
                assert reply.status_code == 200, (name,reply.status_code)
                result = reply.json()
                assert result["model"]["checkpoint_sha256"] == digest and result["scores"]
                assert result["input"]["sample_count"] == (200 if name=="mitbih" else int(form["sample_rate_hz"])*10)
                rows[mode].append(duration)
            results[name] = dict(checkpoint=digest, input_sha256=hashlib.sha256(files["waveform"][1]).hexdigest(),
                                 ms=rows, median_ms={k:round(statistics.median(v),2) for k,v in rows.items()})
            print(name, results[name]["median_ms"],flush=True)
    totals = {k:latency([v for row in results.values() for v in row["ms"][k]]) for k in rows}
    return dict(version=1, synthetic_accounts=True, staging_database=False, port=PORT, transport="Windows IPv6 to Docker HTTPS",
                image=(REPORTS/"verified-image.txt").read_text().strip(), requests=72, results=results, overall=totals)


async def main():
    if not __debug__ or ROOT.drive.lower() != "d:" or Path.cwd() != ROOT:
        raise RuntimeError("Run the private latency launcher on D")
    password = secrets.token_hex(24)
    bridge = Meter(PORT)
    with TemporaryDirectory(dir=ROOT/".runtime/tmp",prefix="timing-") as tmp:
        pin = Path(tmp)/"localhost.crt"
        proc = await asyncio.create_subprocess_exec("wsl.exe","-d","ECG-Docker-D","--cd",str(ROOT),
                     "--exec","sh","docker/latency.sh",stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            proc.stdin.write((password+"\n").encode())
            while line := await asyncio.wait_for(proc.stdout.readline(),180):
                if line.startswith(b"PIN "):
                    pin.write_bytes(base64.b64decode(line[4:].strip(),validate=True))
                if line.strip() == b"READY":
                    break
            if not line or not pin.exists():
                raise RuntimeError("Fixture startup failed")
            async with await bridge.listen(PORT):
                data = await asyncio.to_thread(measure,bridge,password,pin)
        finally:
            if proc.returncode is None:
                proc.stdin.write(b"DONE\n")
            output,_ = await asyncio.wait_for(proc.communicate(),120)
        if proc.returncode or output.strip()!=b"CLEAN":
            raise RuntimeError("Temporary stack cleanup or health check failed")
    data["utc"] = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    dest=REPORTS/("predictions-"+data["utc"]+".json")
    with dest.open("x",encoding="ascii") as stream:
        json.dump(data,stream,indent=2)
    print(dest.name,hashlib.sha256(dest.read_bytes()).hexdigest(),data["overall"])


if __name__ == "__main__":
    asyncio.run(main())
