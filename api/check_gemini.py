"""One opt-in synthetic provider check for an eligible professional server."""
import argparse
import sys

from api.help import configuration, generate, match


def check():
    issue = configuration()
    if issue:
        raise SystemExit(issue)
    _, words, options = match("Which CSV files can I upload?", "researcher")
    try:
        answer = generate(words, options)
    except Exception as exc:
        code = getattr(exc,"code",None)
        category = {400:"invalid request or unsupported model",401:"authentication",
                    403:"access or API restrictions",404:"model unavailable",429:"quota or rate limit",
                    503:"provider unavailable"}.get(code,"provider or network")
        if isinstance(exc,TimeoutError):
            category = "timeout"
        elif code==400 and "minimum allowed deadline" in str(getattr(exc,"message","")).lower():
            category = "SDK deadline too short. Check the provider timeout setting"
        print(f"Gemini check failed ({category}). No account setting was changed.",file=sys.stderr)
        return 1
    if answer != ["uploads"]:
        print("Gemini did not return the expected approved source.",file=sys.stderr)
        return 1
    print("Gemini returned the approved upload passage. No account setting was changed.")
    return 0


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe",action="store_true",required=True,
                        help="Make one potentially billable Gemini request using fixed project keywords.")
    parser.parse_args()
    sys.exit(check())
