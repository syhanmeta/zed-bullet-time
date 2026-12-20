"""Only consider Unreal 5.8 roots when selecting a default editor."""
import json
import os
from pathlib import Path


def roots():
    default = Path.home()/"Epic Games/UE_5.8"
    candidates = [default,Path(os.getenv("ProgramFiles","C:/Program Files"))/"Epic Games/UE_5.8",
                  Path("D:/Epic Games/UE_5.8")]
    if os.environ.get("UE_ROOT"):
        candidates.insert(0,Path(os.environ["UE_ROOT"]))
    for root in dict.fromkeys(candidates):
        version = root/"Engine/Build/Build.version"
        if version.is_file():
            try:
                data = json.loads(version.read_text(encoding="utf-8-sig"))
                if (data["MajorVersion"],data["MinorVersion"])!=(5,8):
                    continue
            except (OSError,ValueError,KeyError,TypeError):
                continue
        elif root.name.lower()!="ue_5.8":
            continue
        yield root
