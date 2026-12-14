#!/usr/bin/env python3
"""Set/replace keys in the project's .env in place. Usage: setenv.py KEY=VAL KEY2=VAL2 ...

Refuses to write a retired model name (deepseek-v4-pro) as a CLOUD_CODER_MODEL value:
since its retirement the API silently reroutes those requests to Flash while billing and
behaving as Flash, so a cell written with that name would be silently mislabeled.
"""
import re, sys

_FORBIDDEN = ("deepseek-v4-pro", "deepseek-v4_pro")
for _a in sys.argv[1:]:
    _k, _, _v = _a.partition("=")
    if _v.strip() in _FORBIDDEN:
        sys.stderr.write(
            f"REFUSED: {_k}={_v}\n"
            "   deepseek-v4-pro has been retired and now returns Flash under the pro\n"
            "   name — the cell would be born mislabeled. Use deepseek-v4-flash instead.\n"
            "   (For a deliberate historical reproduction, edit .env by hand and document the era.)\n")
        sys.exit(7)

env = open(".env").read()
for arg in sys.argv[1:]:
    k, _, v = arg.partition("=")
    if re.search(rf"(?m)^{re.escape(k)}=", env):
        env = re.sub(rf"(?m)^{re.escape(k)}=.*", f"{k}={v}", env)
    else:
        env = env.rstrip("\n") + f"\n{k}={v}\n"
open(".env", "w").write(env)
print(f"  set: {' '.join(a.split('=')[0] for a in sys.argv[1:])}")
