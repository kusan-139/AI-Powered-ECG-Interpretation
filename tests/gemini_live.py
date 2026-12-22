"""Opt-in synthetic application checks. No listener, hosted accounts or generated answers."""
import argparse
import logging
import os
from time import monotonic
from unittest.mock import patch


def probe():
    # Do not pass provider credentials to any database subprocess.
    secret = os.environ.pop("ECG_GEMINI_KEY")
    from api import help as guide
    from api.app import app
    from tests.account_postgres import temporary_accounts, restricted
    from tests.account_support import signed_in
    from tests.owner_support import owner_client

    if not __debug__ or os.getenv("ECG_DB_SCHEMA") or os.getenv("ECG_SUPABASE_DB_URL"):
        raise RuntimeError("Run in the isolated developer process")
    with temporary_accounts() as url, patch.dict(app.config, ECG_SUPABASE_DB_URL=restricted(url,"ecg_runtime")):
        with patch.dict(os.environ, ECG_OWNER_TOTP_SECRET="A"*32):
            owner = owner_client(app,url)
            researcher = signed_in(app.test_client())
            patient = signed_in(app.test_client(),"patient")
        app.config["ECG_SHARED_LIMITS"] = True
        def ask(client,question):
            result = client.post("/api/chat",json={"question":question})
            assert result.status_code==200 and "no-store" in result.headers["Cache-Control"]
            return result.json

        with patch.dict(os.environ,ECG_GEMINI_KEY=secret):
            assert not guide.configuration()
            assert owner.post("/admin/settings/gemini",data={"enable":"yes"}).status_code==303
            remote = guide.provider
            # Fail closed before any unexpected topic, role or fourth call could reach the network.
            permitted = None
            calls = []
            def guarded(words,passages):
                if (words,passages)!=permitted or len(calls)>=3:
                    calls.append("unexpected")
                    raise AssertionError()
                calls.append("provider")
                return remote(words,passages)

            with patch.object(guide,"provider",guarded):
                assert ask(patient,"Which files can I upload?")["mode"].startswith("Local")
                assert ask(patient,"How do I submit a review?")["answer"]==guide.FALLBACK
                assert ask(researcher,"Diagnose my ECG")["answer"]==guide.FALLBACK
                assert ask(researcher,"Show private account records")["answer"]==guide.FALLBACK
                assert not calls
                print("Private, medical and patient questions made zero provider calls.",flush=True)
                cases = [(researcher,"Which leads does MIT-BIH use at 360 Hz?",["360","bih","leads","mit"],["mitbih"],"mitbih"),
                         (researcher,"How do I submit a review?",["review"],["reviews"],"reviews"),
                         (owner,"How many patients are needed for training?",["minimum","patients","training"],["cohorts"],"cohorts")]
                for client,question,words,ids,primary in cases:
                    permitted = (words,{k:guide.GUIDES[k].answer for k in ids})
                    started = monotonic()
                    data = ask(client,question)
                    elapsed = monotonic()-started
                    source = next((k for k in ids if data.get("source")=="/help#"+k),"unexpected")
                    print(primary, data.get("mode","no selection"),source,round(elapsed,2),"seconds",flush=True)
                    assert data.get("mode")=="Gemini · project guide" and data["source"]=="/help#"+primary
                    assert data["answer"].startswith(guide.GUIDES[primary].answer)
                    assert all(source["url"] in {"/help#"+x for x in ids} for source in data["sources"])
                permitted = None
                assert owner.post("/admin/settings/gemini",data={"enable":"no"}).status_code==303
                assert ask(researcher,"How do I submit a review?")["mode"].startswith("Local")
                assert calls==["provider"]*3
                print("Three approved selections verified. Owner disable restored local help.")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synthetic",action="store_true",required=True,
                        help="Send up to three potentially billable synthetic guide requests to Gemini.")
    parser.parse_args()
    logging.disable(logging.CRITICAL)
    try:
        probe()
    except Exception as error:
        import traceback
        lines = [f.lineno for f in traceback.extract_tb(error.__traceback__) if f.filename==__file__]
        print("Isolated developer test failed:",type(error).__name__,"at test lines",lines)
        raise SystemExit(1) from None
