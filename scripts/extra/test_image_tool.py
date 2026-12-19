# -*- coding: utf-8 -*-
import os, sys, json, asyncio, inspect, time

os.environ.setdefault("HOME", "/data/data/com.termux/files/home")
os.environ.setdefault("HERMES_HOME", "/data/data/com.termux/files/home/.hermes")
sys.path.insert(0, "/data/data/com.termux/files/usr/lib/hermes-agent/app")
import tools.schemas  # noqa: F401  (tool discovery)
from tools.image_generation_tool import check_image_generation_requirements

print("tool_available:", check_image_generation_requirements())

prompt = sys.argv[1] if len(sys.argv) > 1 else "a cozy wooden cabin in a snowy pine forest at sunset, photorealistic, highly detailed"
aspect = sys.argv[2] if len(sys.argv) > 2 else "landscape"
t0 = time.time()
try:
    from hermes_cli.plugins import discover_plugins
    discover_plugins()
    from agent.image_gen_registry import get_provider, get_active_provider
    for nm in ("local-sd",):
        p = get_provider(nm)
        print("provider:", nm, "->", type(p).__name__ if p else None, "avail:", (p.is_available() if p else None))
    ap = get_active_provider()
    print("active_provider:", getattr(ap, "name", None), getattr(ap, "display_name", None))
    from tools.registry import registry
    r = registry.dispatch("image_generate", {"prompt": prompt, "aspect_ratio": aspect}, task_id="imgtest")
    if inspect.isawaitable(r):
        r = asyncio.run(r)
    print("elapsed %.1fs" % (time.time() - t0))
    print("RESULT:", str(r)[:2500])
except Exception:
    import traceback
    traceback.print_exc()
